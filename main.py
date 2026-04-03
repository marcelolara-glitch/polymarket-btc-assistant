"""
Polymarket BTC 15m Assistant - Versão Python
============================================
Assistente de trading em tempo real para os mercados "Bitcoin Up or Down" de 15 minutos
na plataforma Polymarket.

Combina:
  - Seleção automática do mercado ativo + preços UP/DOWN + liquidez
  - Preço BTC/USD em tempo real via WebSocket da Polymarket (feed Chainlink)
  - Fallback para Chainlink on-chain na Polygon via HTTP RPC
  - Preço spot da Binance como referência
  - Análise técnica: Heiken Ashi, RSI, MACD, VWAP, Delta 1/3m
  - Previsão direcional LONG/SHORT com ajuste temporal

Uso:
  python main.py

Variáveis de ambiente opcionais (ver README.md para detalhes):
  POLYMARKET_AUTO_SELECT_LATEST, POLYMARKET_SLUG, POLYGON_RPC_URL, etc.
"""

import os
import sys
import time
import json
from datetime import datetime, timezone
from typing import Optional

from src.config import CONFIG
from src.data.binance import fetch_klines, fetch_last_price
from src.data.binance_ws import start_binance_trade_stream
from src.data.chainlink import fetch_chainlink_btc_usd
from src.data.polymarket_live_ws import start_polymarket_chainlink_stream
from src.data.polymarket import (
    fetch_market_by_slug,
    fetch_live_events_by_series_id,
    flatten_event_markets,
    pick_latest_live_market,
    fetch_clob_price,
    fetch_order_book,
    summarize_order_book,
)
from src.indicators.vwap import compute_session_vwap, compute_vwap_series
from src.indicators.rsi import compute_rsi, sma, slope_last
from src.indicators.macd import compute_macd
from src.indicators.heiken_ashi import compute_heiken_ashi, count_consecutive
from src.engines.regime import detect_regime
from src.engines.probability import score_direction, apply_time_awareness
from src.engines.edge import compute_edge, decide
from src.utils.helpers import (
    format_number, format_pct, format_prob_pct,
    get_candle_window_timing, get_btc_session, append_csv_row
)

# ─── Configurações de cores ANSI para o terminal ────────────────────────────
ANSI = {
    "reset":     "\x1b[0m",
    "red":       "\x1b[31m",
    "green":     "\x1b[32m",
    "yellow":    "\x1b[33m",
    "light_red": "\x1b[91m",
    "gray":      "\x1b[90m",
    "white":     "\x1b[97m",
    "dim":       "\x1b[2m",
}

# Cache do mercado atual para evitar chamadas excessivas à API
_market_cache = {"market": None, "fetched_at_ms": 0}


def color(text: str, c: str) -> str:
    return f"{ANSI.get(c, '')}{text}{ANSI['reset']}"


def fmt_time_left(mins: Optional[float]) -> str:
    if mins is None:
        return "--:--"
    total_s = max(0, int(mins * 60))
    m, s = divmod(total_s, 60)
    return f"{m:02d}:{s:02d}"


def narrative_from_sign(x: Optional[float]) -> str:
    if x is None or not isinstance(x, (int, float)):
        return "NEUTRAL"
    if x > 0:
        return "LONG"
    if x < 0:
        return "SHORT"
    return "NEUTRAL"


def narrative_from_slope(slope: Optional[float]) -> str:
    return narrative_from_sign(slope)


def color_by_narrative(text: str, narrative: str) -> str:
    if narrative == "LONG":
        return color(text, "green")
    if narrative == "SHORT":
        return color(text, "red")
    return color(text, "gray")


def format_signed_delta(delta: Optional[float], base: Optional[float]) -> str:
    if delta is None or base is None or base == 0:
        return color("-", "gray")
    sign = "+" if delta > 0 else "-" if delta < 0 else ""
    pct = (abs(delta) / abs(base)) * 100
    return f"{sign}${abs(delta):.2f}, {sign}{pct:.2f}%"


def count_vwap_crosses(closes: list, vwap_series: list, lookback: int) -> Optional[int]:
    if len(closes) < lookback or len(vwap_series) < lookback:
        return None
    crosses = 0
    for i in range(len(closes) - lookback + 1, len(closes)):
        prev = closes[i - 1] - vwap_series[i - 1]
        cur = closes[i] - vwap_series[i]
        if prev == 0:
            continue
        if (prev > 0 and cur < 0) or (prev < 0 and cur > 0):
            crosses += 1
    return crosses


async def resolve_current_btc15m_market() -> Optional[dict]:
    """Resolve o mercado BTC 15m ativo no momento."""
    poly_cfg = CONFIG["polymarket"]
    poll_interval_s = CONFIG["poll_interval_s"]

    if poly_cfg["market_slug"]:
        return fetch_market_by_slug(poly_cfg["market_slug"])

    if not poly_cfg["auto_select_latest"]:
        return None

    now_ms = int(time.time() * 1000)
    if _market_cache["market"] and (now_ms - _market_cache["fetched_at_ms"]) < (poll_interval_s * 1000):
        return _market_cache["market"]

    events = fetch_live_events_by_series_id(poly_cfg["series_id"], limit=25)
    markets = flatten_event_markets(events)
    picked = pick_latest_live_market(markets)

    _market_cache["market"] = picked
    _market_cache["fetched_at_ms"] = now_ms
    return picked


def fetch_polymarket_snapshot() -> dict:
    """Busca o snapshot completo do mercado Polymarket ativo."""
    poly_cfg = CONFIG["polymarket"]

    try:
        if poly_cfg["market_slug"]:
            market = fetch_market_by_slug(poly_cfg["market_slug"])
        else:
            events = fetch_live_events_by_series_id(poly_cfg["series_id"], limit=25)
            markets = flatten_event_markets(events)
            market = pick_latest_live_market(markets)
    except Exception as e:
        return {"ok": False, "reason": f"api_error: {e}"}

    if not market:
        return {"ok": False, "reason": "market_not_found"}

    # Extrai outcomes e token IDs
    outcomes = market.get("outcomes", [])
    if isinstance(outcomes, str):
        try:
            outcomes = json.loads(outcomes)
        except Exception:
            outcomes = []

    outcome_prices = market.get("outcomePrices", [])
    if isinstance(outcome_prices, str):
        try:
            outcome_prices = json.loads(outcome_prices)
        except Exception:
            outcome_prices = []

    clob_token_ids = market.get("clobTokenIds", [])
    if isinstance(clob_token_ids, str):
        try:
            clob_token_ids = json.loads(clob_token_ids)
        except Exception:
            clob_token_ids = []

    up_label = poly_cfg["up_outcome_label"].lower()
    down_label = poly_cfg["down_outcome_label"].lower()

    up_token_id = None
    down_token_id = None
    gamma_yes = None
    gamma_no = None

    for i, outcome in enumerate(outcomes):
        label = str(outcome).lower()
        token_id = str(clob_token_ids[i]) if i < len(clob_token_ids) else None
        price = float(outcome_prices[i]) if i < len(outcome_prices) else None

        if label == up_label:
            up_token_id = token_id
            gamma_yes = price
        if label == down_label:
            down_token_id = token_id
            gamma_no = price

    if not up_token_id or not down_token_id:
        return {"ok": False, "reason": "missing_token_ids", "market": market}

    # Busca preços e livros de ordens do CLOB
    up_buy = gamma_yes
    down_buy = gamma_no
    up_book_summary = {"best_bid": None, "best_ask": None, "spread": None, "bid_liquidity": None, "ask_liquidity": None}
    down_book_summary = {"best_bid": None, "best_ask": None, "spread": None, "bid_liquidity": None, "ask_liquidity": None}

    try:
        up_buy = fetch_clob_price(up_token_id, "buy") or gamma_yes
        down_buy = fetch_clob_price(down_token_id, "buy") or gamma_no
        up_book = fetch_order_book(up_token_id)
        down_book = fetch_order_book(down_token_id)
        up_book_summary = summarize_order_book(up_book)
        down_book_summary = summarize_order_book(down_book)
    except Exception:
        pass

    return {
        "ok": True,
        "market": market,
        "tokens": {"up_token_id": up_token_id, "down_token_id": down_token_id},
        "prices": {"up": up_buy, "down": down_buy},
        "orderbook": {"up": up_book_summary, "down": down_book_summary},
    }


def render_screen(state: dict):
    """Renderiza o painel de informações no terminal."""
    os.system("clear" if os.name != "nt" else "cls")

    width = os.get_terminal_size().columns if hasattr(os, "get_terminal_size") else 80
    sep = color("─" * width, "white")

    poly = state.get("poly", {})
    market = poly.get("market") if poly.get("ok") else None

    market_up = poly.get("prices", {}).get("up") if poly.get("ok") else None
    market_down = poly.get("prices", {}).get("down") if poly.get("ok") else None

    up_str = f"{market_up:.2f}¢" if market_up is not None else "-"
    down_str = f"{market_down:.2f}¢" if market_down is not None else "-"

    rec = state.get("rec", {})
    time_aware = state.get("time_aware", {})
    p_long = time_aware.get("adjusted_up")
    p_short = time_aware.get("adjusted_down")
    predict_narrative = "LONG" if (p_long and p_short and p_long > p_short) else "SHORT" if (p_short and p_long and p_short > p_long) else "NEUTRAL"

    regime_info = state.get("regime_info", {})
    consec = state.get("consec", {})
    macd = state.get("macd")
    rsi_now = state.get("rsi_now")
    rsi_slope = state.get("rsi_slope")
    vwap_now = state.get("vwap_now")
    vwap_dist = state.get("vwap_dist")
    vwap_slope = state.get("vwap_slope")
    last_price = state.get("last_price")
    spot_price = state.get("spot_price")
    current_price = state.get("current_price")
    time_left_min = state.get("time_left_min")
    session = state.get("session", "-")

    # Cabeçalho
    print(sep)
    title = f"  POLYMARKET BTC 15m ASSISTANT  |  {color(session, 'yellow')}  |  {datetime.now(timezone.utc).strftime('%H:%M:%S')} UTC"
    print(title)
    print(sep)

    # Preços
    spot_color = "green" if spot_price and last_price and spot_price > last_price else "red"
    print(f"  Spot (Binance):   {color(format_number(spot_price, 2), spot_color)}")
    print(f"  Chainlink/Poly:   {color(format_number(current_price, 2), 'white')}")
    print(f"  Tempo restante:   {color(fmt_time_left(time_left_min), 'yellow')}")
    print(sep)

    # Polymarket odds
    print(f"  Polymarket:  {color('↑ UP', 'green')} {up_str}  |  {color('↓ DOWN', 'red')} {down_str}")
    print(sep)

    # Análise técnica
    ha_narrative = "LONG" if (consec.get("color") == "green") else "SHORT" if (consec.get("color") == "red") else "NEUTRAL"
    ha_val = f"{consec.get('color', '-')} x{consec.get('count', 0)}"
    print(f"  Heiken Ashi:  {color_by_narrative(ha_val, ha_narrative)}")

    rsi_narrative = narrative_from_slope(rsi_slope)
    rsi_arrow = "↑" if rsi_slope and rsi_slope > 0 else "↓" if rsi_slope and rsi_slope < 0 else "-"
    rsi_val = f"{format_number(rsi_now, 1)} {rsi_arrow}"
    print(f"  RSI:          {color_by_narrative(rsi_val, rsi_narrative)}")

    macd_narrative = narrative_from_sign(macd.get("hist") if macd else None)
    if macd is None:
        macd_label = "-"
    elif macd["hist"] < 0:
        macd_label = "bearish (expandindo)" if macd.get("hist_delta") and macd["hist_delta"] < 0 else "bearish"
    else:
        macd_label = "bullish (expandindo)" if macd.get("hist_delta") and macd["hist_delta"] > 0 else "bullish"
    print(f"  MACD:         {color_by_narrative(macd_label, macd_narrative)}")

    vwap_narrative = narrative_from_sign(vwap_dist)
    vwap_slope_label = "UP" if vwap_slope and vwap_slope > 0 else "DOWN" if vwap_slope and vwap_slope < 0 else "FLAT"
    vwap_val = f"{format_number(vwap_now, 0)} ({format_pct(vwap_dist, 2)}) | slope: {vwap_slope_label}"
    print(f"  VWAP:         {color_by_narrative(vwap_val, vwap_narrative)}")

    print(sep)

    # Regime de mercado
    regime = regime_info.get("regime", "-")
    regime_color = "green" if "UP" in regime else "red" if "DOWN" in regime else "yellow"
    print(f"  Regime:       {color(regime, regime_color)}")

    # Previsão
    predict_val = f"{color('LONG', 'green')} {color(format_prob_pct(p_long, 0), 'green')} / {color('SHORT', 'red')} {color(format_prob_pct(p_short, 0), 'red')}"
    print(f"  Predict:      {predict_val}")

    print(sep)

    # Recomendação
    action = rec.get("action", "NO_TRADE")
    side = rec.get("side")
    phase = rec.get("phase", "-")
    strength = rec.get("strength", "")

    if action == "ENTER":
        side_color = "green" if side == "UP" else "red"
        action_str = color(f"ENTRAR AGORA ({phase}) - {strength}", side_color)
        signal_str = color(f"COMPRAR {side}", side_color)
    else:
        reason = rec.get("reason", "")
        action_str = color(f"SEM TRADE ({phase}) - {reason}", "gray")
        signal_str = color("AGUARDAR", "gray")

    print(f"  Sinal:        {signal_str}")
    print(f"  Ação:         {action_str}")
    print(sep)


def main():
    """Loop principal do assistente."""
    print(color("Iniciando Polymarket BTC 15m Assistant (Python)...", "white"))
    print(color("Conectando aos streams de dados...", "gray"))

    # Inicia os streams de dados em background
    binance_stream = start_binance_trade_stream()
    polymarket_ws_stream = start_polymarket_chainlink_stream()

    # Aguarda os streams inicializarem
    time.sleep(2)

    prev_spot_price = None

    print(color("Streams conectados. Iniciando análise...", "green"))
    time.sleep(1)

    while True:
        try:
            timing = get_candle_window_timing(CONFIG["candle_window_minutes"])

            # Preços em tempo real dos streams WebSocket
            ws_tick = binance_stream.get_last()
            ws_price = ws_tick["price"] if ws_tick else None

            poly_ws_tick = polymarket_ws_stream.get_last()
            poly_ws_price = poly_ws_tick["price"] if poly_ws_tick else None

            # Busca dados em paralelo (HTTP)
            try:
                klines_1m = fetch_klines(interval="1m", limit=240)
                klines_5m = fetch_klines(interval="5m", limit=200)
                last_price = fetch_last_price()
            except Exception as e:
                print(color(f"Erro ao buscar klines: {e}", "red"))
                time.sleep(CONFIG["poll_interval_s"])
                continue

            # Preço Chainlink (prioridade: Polymarket WS > Chainlink HTTP)
            if poly_ws_price:
                chainlink = {"price": poly_ws_price, "updated_at": poly_ws_tick.get("updated_at"), "source": "polymarket_ws"}
            else:
                chainlink = fetch_chainlink_btc_usd()

            # Snapshot da Polymarket
            poly = fetch_polymarket_snapshot()

            # Tempo restante do mercado
            settlement_left_min = None
            if poly.get("ok") and poly.get("market", {}).get("endDate"):
                try:
                    end_dt = datetime.fromisoformat(poly["market"]["endDate"].replace("Z", "+00:00"))
                    settlement_left_min = (end_dt.timestamp() - time.time()) / 60
                except Exception:
                    pass

            time_left_min = settlement_left_min if settlement_left_min is not None else timing["remaining_minutes"]

            # Cálculo dos indicadores técnicos
            candles = klines_1m
            closes = [c["close"] for c in candles]

            vwap_now = compute_session_vwap(candles)
            vwap_series = compute_vwap_series(candles)
            vwap_now_series = vwap_series[-1] if vwap_series else None

            lookback = CONFIG["vwap_slope_lookback_minutes"]
            vwap_slope = None
            if len(vwap_series) >= lookback and vwap_now_series:
                vwap_slope = (vwap_now_series - vwap_series[-lookback]) / lookback

            vwap_dist = ((last_price - vwap_now_series) / vwap_now_series) if (vwap_now_series and last_price) else None

            rsi_now = compute_rsi(closes, CONFIG["rsi_period"])
            rsi_series = []
            for i in range(len(closes)):
                sub = closes[:i + 1]
                r = compute_rsi(sub, CONFIG["rsi_period"])
                if r is not None:
                    rsi_series.append(r)

            rsi_slope = slope_last(rsi_series, 3)

            macd = compute_macd(closes, CONFIG["macd_fast"], CONFIG["macd_slow"], CONFIG["macd_signal"])

            ha = compute_heiken_ashi(candles)
            consec = count_consecutive(ha)

            vwap_cross_count = count_vwap_crosses(closes, vwap_series, 20)
            volume_recent = sum(c["volume"] for c in candles[-20:])
            volume_avg = sum(c["volume"] for c in candles[-120:]) / 6 if len(candles) >= 120 else None

            failed_vwap_reclaim = False
            if vwap_now_series and len(vwap_series) >= 3:
                failed_vwap_reclaim = (
                    closes[-1] < vwap_now_series
                    and closes[-2] > vwap_series[-2]
                )

            # Detecção de regime
            regime_info = detect_regime(
                price=last_price,
                vwap=vwap_now_series,
                vwap_slope=vwap_slope,
                vwap_cross_count=vwap_cross_count,
                volume_recent=volume_recent,
                volume_avg=volume_avg,
            )

            # Scoring direcional
            scored = score_direction({
                "price": last_price,
                "vwap": vwap_now_series,
                "vwap_slope": vwap_slope,
                "rsi": rsi_now,
                "rsi_slope": rsi_slope,
                "macd": macd,
                "heiken_color": consec.get("color"),
                "heiken_count": consec.get("count", 0),
                "failed_vwap_reclaim": failed_vwap_reclaim,
            })

            # Ajuste temporal
            time_aware = apply_time_awareness(scored["raw_up"], time_left_min, CONFIG["candle_window_minutes"])

            # Cálculo de edge
            market_up = poly["prices"]["up"] if poly.get("ok") else None
            market_down = poly["prices"]["down"] if poly.get("ok") else None
            edge = compute_edge(time_aware["adjusted_up"], time_aware["adjusted_down"], market_up, market_down)

            # Decisão de entrada
            rec = decide(
                remaining_minutes=time_left_min,
                edge_up=edge["edge_up"],
                edge_down=edge["edge_down"],
                model_up=time_aware["adjusted_up"],
                model_down=time_aware["adjusted_down"],
            )

            # Renderiza o painel
            spot_price = ws_price or last_price
            current_price = chainlink["price"] if chainlink else None

            render_screen({
                "poly": poly,
                "rec": rec,
                "time_aware": time_aware,
                "regime_info": regime_info,
                "consec": consec,
                "macd": macd,
                "rsi_now": rsi_now,
                "rsi_slope": rsi_slope,
                "vwap_now": vwap_now_series,
                "vwap_dist": vwap_dist,
                "vwap_slope": vwap_slope,
                "last_price": last_price,
                "spot_price": spot_price,
                "current_price": current_price,
                "time_left_min": time_left_min,
                "session": get_btc_session(),
            })

            prev_spot_price = spot_price

        except KeyboardInterrupt:
            print(color("\nAssistente encerrado pelo usuário.", "yellow"))
            binance_stream.close()
            polymarket_ws_stream.close()
            sys.exit(0)
        except Exception as e:
            print(color(f"Erro no loop principal: {e}", "red"))

        time.sleep(CONFIG["poll_interval_s"])


if __name__ == "__main__":
    main()
