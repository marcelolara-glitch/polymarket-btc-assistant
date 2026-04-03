"""
Backtest — Motor de Simulação
==============================
Lê os dados históricos do banco SQLite (gerado pelo extract_data.py)
e simula o comportamento do modelo para cada mercado de 15 minutos,
calculando a taxa de acerto e métricas de performance.

Uso:
    python3 backtest/run_backtest.py
    python3 backtest/run_backtest.py --min-edge 0.05   # só conta entradas com edge >= 5%
    python3 backtest/run_backtest.py --phase mid        # só fase MID (10-5min)
"""

import sqlite3
import argparse
import sys
import os
import json
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.indicators.vwap import compute_vwap_series
from src.indicators.rsi import compute_rsi, slope_last
from src.indicators.macd import compute_macd
from src.indicators.heiken_ashi import compute_heiken_ashi, count_consecutive
from src.engines.regime import detect_regime
from src.engines.probability import score_direction, apply_time_awareness
from src.config import CONFIG

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "backtest.db")
RESULTS_PATH = os.path.join(os.path.dirname(__file__), "data", "backtest_results.json")

PHASE_WINDOWS = {
    "early": (15, 10),   # 15 a 10 min restantes
    "mid":   (10, 5),    # 10 a 5 min restantes
    "late":  (5, 0),     # 5 a 0 min restantes
}


def get_candles_before(conn: sqlite3.Connection, end_ts_ms: int, minutes: int) -> list[dict]:
    """
    Retorna os candles de 1 minuto anteriores ao timestamp fornecido.
    end_ts_ms: timestamp de referência em milissegundos
    minutes: quantos candles (minutos) buscar
    """
    since_ms = end_ts_ms - (minutes * 60 * 1000)
    rows = conn.execute("""
        SELECT ts, open, high, low, close, volume
        FROM btc_candles_1m
        WHERE ts >= ? AND ts < ?
        ORDER BY ts ASC
    """, (since_ms, end_ts_ms)).fetchall()

    return [
        {"open_time": r[0], "open": r[1], "high": r[2],
         "low": r[3], "close": r[4], "volume": r[5]}
        for r in rows
    ]


def simulate_at_minute(candles: list[dict], time_left_min: float) -> dict:
    """
    Simula o cálculo do modelo com os candles disponíveis naquele momento.
    Retorna o sinal previsto e a probabilidade.
    """
    if len(candles) < 20:
        return {"signal": None, "p_long": None, "p_short": None, "regime": None}

    closes = [c["close"] for c in candles]

    vwap_series = compute_vwap_series(candles)
    vwap_now = vwap_series[-1] if vwap_series else None

    lookback = CONFIG["vwap_slope_lookback_minutes"]
    vwap_slope = None
    if vwap_now and len(vwap_series) >= lookback:
        vwap_slope = (vwap_now - vwap_series[-lookback]) / lookback

    vwap_dist = ((closes[-1] - vwap_now) / vwap_now) if vwap_now else None

    rsi_now = compute_rsi(closes, CONFIG["rsi_period"])
    rsi_series = []
    for i in range(len(closes)):
        r = compute_rsi(closes[:i + 1], CONFIG["rsi_period"])
        if r is not None:
            rsi_series.append(r)
    rsi_slope = slope_last(rsi_series, 3)

    macd = compute_macd(closes, CONFIG["macd_fast"], CONFIG["macd_slow"], CONFIG["macd_signal"])

    ha = compute_heiken_ashi(candles)
    consec = count_consecutive(ha)

    # Conta cruzamentos VWAP
    vwap_cross_count = 0
    lookback_cross = min(20, len(closes))
    for i in range(len(closes) - lookback_cross + 1, len(closes)):
        if i > 0 and i < len(vwap_series):
            prev = closes[i - 1] - vwap_series[i - 1]
            cur = closes[i] - vwap_series[i]
            if (prev > 0 and cur < 0) or (prev < 0 and cur > 0):
                vwap_cross_count += 1

    volume_recent = sum(c["volume"] for c in candles[-20:])
    volume_avg = sum(c["volume"] for c in candles[-120:]) / 6 if len(candles) >= 120 else None

    failed_vwap_reclaim = False
    if vwap_now and len(vwap_series) >= 3:
        failed_vwap_reclaim = (
            closes[-1] < vwap_now and closes[-2] > vwap_series[-2]
        )

    regime_info = detect_regime(
        price=closes[-1],
        vwap=vwap_now,
        vwap_slope=vwap_slope,
        vwap_cross_count=vwap_cross_count,
        volume_recent=volume_recent,
        volume_avg=volume_avg,
    )

    scored = score_direction({
        "price": closes[-1],
        "vwap": vwap_now,
        "vwap_slope": vwap_slope,
        "rsi": rsi_now,
        "rsi_slope": rsi_slope,
        "macd": macd,
        "heiken_color": consec.get("color"),
        "heiken_count": consec.get("count", 0),
        "failed_vwap_reclaim": failed_vwap_reclaim,
    })

    time_aware = apply_time_awareness(scored["raw_up"], time_left_min, CONFIG["candle_window_minutes"])

    p_long = time_aware.get("adjusted_up") or 0.5
    p_short = time_aware.get("adjusted_down") or 0.5

    signal = "LONG" if p_long > p_short else "SHORT"

    return {
        "signal": signal,
        "p_long": round(p_long, 4),
        "p_short": round(p_short, 4),
        "regime": regime_info.get("regime", "-"),
        "rsi": round(rsi_now, 1) if rsi_now else None,
        "vwap_slope": vwap_slope,
    }


def run_backtest(conn: sqlite3.Connection, phase: str = "mid", min_confidence: float = 0.0) -> dict:
    """
    Executa o backtest completo sobre todos os mercados com resultado disponível.
    """
    phase_max, phase_min = PHASE_WINDOWS.get(phase, (10, 5))

    # Busca mercados com resultado definido
    markets = conn.execute("""
        SELECT id, question, start_ts, end_ts, result
        FROM poly_markets
        WHERE result IS NOT NULL
        ORDER BY end_ts ASC
    """).fetchall()

    total = len(markets)
    print(f"\n[Backtest] {total} mercados com resultado disponível")
    print(f"  Fase de análise: {phase.upper()} ({phase_max}m → {phase_min}m restantes)")
    print(f"  Confiança mínima: {min_confidence*100:.0f}%\n")

    results = []
    correct = 0
    wrong = 0
    skipped_no_candles = 0
    skipped_low_confidence = 0

    regime_stats = {}

    for i, (market_id, question, start_ts, end_ts, result) in enumerate(markets):
        # Calcula o ponto de análise: meio da fase escolhida
        mid_remaining = (phase_max + phase_min) / 2  # ex: 7.5 min para "mid"
        analysis_ts_ms = (end_ts - int(mid_remaining * 60)) * 1000

        # Busca candles disponíveis até aquele momento (últimos 240 minutos)
        candles = get_candles_before(conn, analysis_ts_ms, 240)

        if len(candles) < 30:
            skipped_no_candles += 1
            continue

        sim = simulate_at_minute(candles, mid_remaining)

        if sim["signal"] is None:
            skipped_no_candles += 1
            continue

        # Filtra por confiança mínima
        confidence = sim["p_long"] if sim["signal"] == "LONG" else sim["p_short"]
        if confidence < (0.5 + min_confidence):
            skipped_low_confidence += 1
            continue

        # Verifica acerto
        # LONG = aposta em UP, SHORT = aposta em DOWN
        signal_map = {"LONG": "UP", "SHORT": "DOWN"}
        is_correct = (signal_map.get(sim["signal"]) == result)
        if is_correct:
            correct += 1
        else:
            wrong += 1

        # Estatísticas por regime
        regime = sim.get("regime", "UNKNOWN")
        if regime not in regime_stats:
            regime_stats[regime] = {"correct": 0, "wrong": 0}
        if is_correct:
            regime_stats[regime]["correct"] += 1
        else:
            regime_stats[regime]["wrong"] += 1

        results.append({
            "market_id": market_id,
            "question": question,
            "end_ts": end_ts,
            "result": result,
            "signal": sim["signal"],
            "p_long": sim["p_long"],
            "p_short": sim["p_short"],
            "regime": regime,
            "correct": is_correct,
        })

        # Progresso a cada 100
        if (i + 1) % 100 == 0:
            processed = correct + wrong
            wr = correct / processed * 100 if processed > 0 else 0
            print(f"  ... {i+1}/{total} | Acertos: {correct}/{processed} ({wr:.1f}%)")

    # Calcula métricas finais
    processed = correct + wrong
    win_rate = correct / processed if processed > 0 else 0

    regime_summary = {}
    for reg, stats in regime_stats.items():
        total_reg = stats["correct"] + stats["wrong"]
        regime_summary[reg] = {
            "total": total_reg,
            "correct": stats["correct"],
            "win_rate": round(stats["correct"] / total_reg, 4) if total_reg > 0 else 0,
        }

    summary = {
        "phase": phase,
        "min_confidence": min_confidence,
        "total_markets": total,
        "processed": processed,
        "skipped_no_candles": skipped_no_candles,
        "skipped_low_confidence": skipped_low_confidence,
        "correct": correct,
        "wrong": wrong,
        "win_rate": round(win_rate, 4),
        "win_rate_pct": round(win_rate * 100, 2),
        "regime_breakdown": regime_summary,
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
    }

    return summary, results


def print_report(summary: dict):
    """Imprime o relatório de performance no terminal."""
    print("\n" + "=" * 60)
    print("  RELATÓRIO DE BACKTEST")
    print("=" * 60)
    print(f"  Fase analisada:      {summary['phase'].upper()}")
    print(f"  Confiança mínima:    {summary['min_confidence']*100:.0f}%")
    print(f"  Mercados totais:     {summary['total_markets']}")
    print(f"  Mercados analisados: {summary['processed']}")
    print(f"  Sem dados (pulados): {summary['skipped_no_candles']}")
    print(f"  Baixa confiança:     {summary['skipped_low_confidence']}")
    print(f"\n  ACERTOS:  {summary['correct']}")
    print(f"  ERROS:    {summary['wrong']}")
    print(f"\n  WIN RATE: {summary['win_rate_pct']:.2f}%")

    if summary['win_rate_pct'] >= 55:
        print("  AVALIAÇÃO: ✅ MODELO COM VANTAGEM ESTATÍSTICA")
    elif summary['win_rate_pct'] >= 50:
        print("  AVALIAÇÃO: ⚠️  MODELO LEVEMENTE ACIMA DO ACASO")
    else:
        print("  AVALIAÇÃO: ❌ MODELO ABAIXO DO ACASO — REVISAR")

    print("\n  BREAKDOWN POR REGIME:")
    for regime, stats in sorted(summary["regime_breakdown"].items(), key=lambda x: -x[1]["win_rate"]):
        wr = stats["win_rate"] * 100
        bar = "✅" if wr >= 55 else "⚠️ " if wr >= 50 else "❌"
        print(f"    {bar} {regime:<20} {stats['correct']}/{stats['total']} acertos ({wr:.1f}%)")

    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Motor de Backtest — Polymarket BTC 15m")
    parser.add_argument("--phase", choices=["early", "mid", "late"], default="mid",
                        help="Fase do ciclo para análise (padrão: mid)")
    parser.add_argument("--min-edge", type=float, default=0.0,
                        help="Confiança mínima acima de 50%% (ex: 0.05 = 55%%) (padrão: 0)")
    args = parser.parse_args()

    if not os.path.exists(DB_PATH):
        print(f"[ERRO] Banco de dados não encontrado: {DB_PATH}")
        print("Execute primeiro: python3 backtest/extract_data.py")
        return 1

    conn = sqlite3.connect(DB_PATH)

    summary, results = run_backtest(conn, phase=args.phase, min_confidence=args.min_edge)
    print_report(summary)

    # Salva resultados em JSON para análises futuras
    with open(RESULTS_PATH, "w") as f:
        json.dump({"summary": summary, "results": results[-500:]}, f, indent=2)
    print(f"\n  Resultados salvos em: {RESULTS_PATH}")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
