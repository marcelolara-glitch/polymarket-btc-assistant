"""
Motor de scoring direcional (LONG/SHORT) e ajuste temporal.
Calcula a probabilidade de subida/descida do BTC com base nos indicadores técnicos.
"""

from typing import Optional
from src.utils.logger import get_logger

logger = get_logger(__name__)


def _clamp(value: float, min_val: float, max_val: float) -> float:
    return max(min_val, min(max_val, value))


def score_direction(inputs: dict) -> dict:
    """
    Calcula o score direcional (LONG/SHORT) com base nos indicadores técnicos.
    Cada indicador contribui com pontos para 'up' (LONG) ou 'down' (SHORT).
    O resultado é normalizado como uma probabilidade entre 0 e 1.
    """
    price = inputs.get("price")
    vwap = inputs.get("vwap")
    vwap_slope = inputs.get("vwap_slope")
    rsi = inputs.get("rsi")
    rsi_slope = inputs.get("rsi_slope")
    macd = inputs.get("macd")
    heiken_color = inputs.get("heiken_color")
    heiken_count = inputs.get("heiken_count", 0)
    failed_vwap_reclaim = inputs.get("failed_vwap_reclaim", False)

    up = 1.0
    down = 1.0
    contributions = []

    # ── Preço vs VWAP ────────────────────────────────────────────────────────
    if price is not None and vwap is not None:
        diff_pct = ((price - vwap) / vwap) * 100 if vwap != 0 else 0
        if price > vwap:
            up += 2
            contributions.append(f"VWAP: preço ACIMA do VWAP ({diff_pct:+.2f}%) → +2 UP")
        elif price < vwap:
            down += 2
            contributions.append(f"VWAP: preço ABAIXO do VWAP ({diff_pct:+.2f}%) → +2 DOWN")
        else:
            contributions.append("VWAP: preço NO VWAP → neutro")

    # ── Inclinação do VWAP ───────────────────────────────────────────────────
    if vwap_slope is not None:
        if vwap_slope > 0:
            up += 2
            contributions.append(f"VWAP Slope: subindo ({vwap_slope:+.4f}) → +2 UP")
        elif vwap_slope < 0:
            down += 2
            contributions.append(f"VWAP Slope: caindo ({vwap_slope:+.4f}) → +2 DOWN")
        else:
            contributions.append("VWAP Slope: plano → neutro")

    # ── RSI com inclinação ───────────────────────────────────────────────────
    if rsi is not None and rsi_slope is not None:
        if rsi > 55 and rsi_slope > 0:
            up += 2
            contributions.append(f"RSI: {rsi:.1f} (>55) e subindo ({rsi_slope:+.2f}) → +2 UP")
        elif rsi < 45 and rsi_slope < 0:
            down += 2
            contributions.append(f"RSI: {rsi:.1f} (<45) e caindo ({rsi_slope:+.2f}) → +2 DOWN")
        else:
            contributions.append(f"RSI: {rsi:.1f} slope={rsi_slope:+.2f} → neutro (zona 45-55 ou divergente)")

    # ── MACD ─────────────────────────────────────────────────────────────────
    if macd is not None:
        hist = macd.get("hist")
        hist_delta = macd.get("hist_delta")
        macd_val = macd.get("macd")

        if hist is not None and hist_delta is not None:
            expanding_green = hist > 0 and hist_delta > 0
            expanding_red = hist < 0 and hist_delta < 0
            if expanding_green:
                up += 2
                contributions.append(f"MACD Hist: expandindo positivo (hist={hist:.4f} Δ={hist_delta:+.4f}) → +2 UP")
            elif expanding_red:
                down += 2
                contributions.append(f"MACD Hist: expandindo negativo (hist={hist:.4f} Δ={hist_delta:+.4f}) → +2 DOWN")
            else:
                contributions.append(f"MACD Hist: contraindo ou misto (hist={hist:.4f} Δ={hist_delta:+.4f}) → neutro")

        if macd_val is not None:
            if macd_val > 0:
                up += 1
                contributions.append(f"MACD Line: positivo ({macd_val:.4f}) → +1 UP")
            elif macd_val < 0:
                down += 1
                contributions.append(f"MACD Line: negativo ({macd_val:.4f}) → +1 DOWN")

    # ── Heiken Ashi ──────────────────────────────────────────────────────────
    if heiken_color:
        if heiken_color == "green" and heiken_count >= 2:
            up += 1
            contributions.append(f"Heiken Ashi: {heiken_count} candles verdes consecutivos → +1 UP")
        elif heiken_color == "red" and heiken_count >= 2:
            down += 1
            contributions.append(f"Heiken Ashi: {heiken_count} candles vermelhos consecutivos → +1 DOWN")
        else:
            contributions.append(f"Heiken Ashi: {heiken_color} x{heiken_count} (< 2 consecutivos) → neutro")

    # ── Falha de Recuperação do VWAP ─────────────────────────────────────────
    if failed_vwap_reclaim:
        down += 3
        contributions.append("VWAP Reclaim: FALHOU ao recuperar o VWAP → +3 DOWN (sinal forte bearish)")

    raw_up = up / (up + down)

    # ── Log de Decisão ───────────────────────────────────────────────────────
    logger.debug(
        "[Scoring] ─── SCORE DIRECIONAL ───\n"
        "  Inputs: price=%.2f vwap=%.2f rsi=%.1f heiken=%s x%d failed_reclaim=%s\n"
        "  Contribuições:\n    %s\n"
        "  Resultado: UP=%.1f DOWN=%.1f → raw_up=%.3f (%.1f%% UP / %.1f%% DOWN)",
        price or 0, vwap or 0, rsi or 0, heiken_color or "?", heiken_count, failed_vwap_reclaim,
        "\n    ".join(contributions),
        up, down, raw_up, raw_up * 100, (1 - raw_up) * 100
    )

    return {"up_score": up, "down_score": down, "raw_up": raw_up}


def apply_time_awareness(raw_up: float, remaining_minutes: Optional[float], window_minutes: int) -> dict:
    """
    Ajusta a probabilidade de subida com base no tempo restante do mercado.
    Quanto menos tempo resta, mais o modelo converge para 50/50 (incerteza máxima).
    """
    if remaining_minutes is None or window_minutes == 0:
        time_decay = 1.0
    else:
        time_decay = _clamp(remaining_minutes / window_minutes, 0.0, 1.0)

    adjusted_up = _clamp(0.5 + (raw_up - 0.5) * time_decay, 0.0, 1.0)
    adjusted_down = 1.0 - adjusted_up

    logger.debug(
        "[Scoring] Time Awareness: raw_up=%.3f | remaining=%.1fmin window=%dmin "
        "| decay=%.3f → adjusted_up=%.3f (%.1f%% UP / %.1f%% DOWN)",
        raw_up,
        remaining_minutes if remaining_minutes is not None else -1,
        window_minutes,
        time_decay,
        adjusted_up,
        adjusted_up * 100,
        adjusted_down * 100,
    )

    return {
        "time_decay": time_decay,
        "adjusted_up": adjusted_up,
        "adjusted_down": adjusted_down,
    }
