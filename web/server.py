"""
Polymarket BTC 15m Assistant - Servidor Web (FastAPI)
=====================================================
Roda a lógica de análise em background e transmite os dados
em tempo real para o dashboard HTML via Server-Sent Events (SSE).
"""

import asyncio
import json
import time
import sys
import os
from datetime import datetime, timezone
from typing import Optional

# Garante que o diretório raiz do projeto está no path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from src.config import CONFIG
from src.utils.logger import get_logger
from src.data.binance import fetch_klines, fetch_last_price
from src.data.binance_ws import start_binance_trade_stream
from src.data.chainlink import fetch_chainlink_btc_usd
from src.data.polymarket_live_ws import start_polymarket_chainlink_stream
from src.data.polymarket import (
    fetch_live_events_by_series_id,
    flatten_event_markets,
    pick_latest_live_market,
    fetch_market_by_slug,
    fetch_clob_price,
    fetch_order_book,
    summarize_order_book,
)
from src.indicators.vwap import compute_session_vwap, compute_vwap_series
from src.indicators.rsi import compute_rsi, slope_last
from src.indicators.macd import compute_macd
from src.indicators.heiken_ashi import compute_heiken_ashi, count_consecutive
from src.engines.regime import detect_regime
from src.engines.probability import score_direction, apply_time_awareness
from src.engines.edge import compute_edge, decide
from src.utils.helpers import get_candle_window_timing, get_btc_session

# Paper Trading
from paper_trading.engine import (
    init_db as pt_init_db,
    try_open_order,
    resolve_open_orders,
    save_snapshot,
    get_summary as pt_get_summary,
    get_recent_orders,
    get_open_orders,
)
from paper_trading.resolve_open_orders import resolve_retroactively as pt_resolve_retroactively

app = FastAPI(title="Polymarket BTC 15m Assistant")
logger = get_logger(__name__)

# ─── Estado global compartilhado ────────────────────────────────────────────
_state: dict = {}
_binance_stream = None
_polymarket_ws_stream = None
_running = False


def fetch_polymarket_snapshot() -> dict:
    """Busca o snapshot completo do mercado Polymarket ativo."""
    poly_cfg = CONFIG["polymarket"]
    t0 = time.time()
    try:
        if poly_cfg["market_slug"]:
            market = fetch_market_by_slug(poly_cfg["market_slug"])
        else:
            events = fetch_live_events_by_series_id(poly_cfg["series_id"], limit=25)
            markets = flatten_event_markets(events)
            market = pick_latest_live_market(markets)
    except Exception as e:
        logger.error("[Polymarket] Erro ao buscar snapshot: %s", e)
        return {"ok": False, "reason": f"api_error: {e}"}

    if not market:
        logger.warning("[Polymarket] Nenhum mercado ativo encontrado")
        return {"ok": False, "reason": "market_not_found"}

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
        logger.warning("[Polymarket] Token IDs ausentes para UP/DOWN")
        return {"ok": False, "reason": "missing_token_ids"}

    up_buy = gamma_yes
    down_buy = gamma_no
    up_book_summary = {}
    down_book_summary = {}

    try:
        # Busca os order books uma única vez (reutilizado para best_ask e sumário)
        up_book = fetch_order_book(up_token_id)
        down_book = fetch_order_book(down_token_id)
        up_book_summary = summarize_order_book(up_book)
        down_book_summary = summarize_order_book(down_book)

        # Best ask = menor preço nos asks = o que a Polymarket exibe no botão "Buy"
        clob_up = up_book_summary.get("best_ask")
        clob_down = down_book_summary.get("best_ask")

        # Valida: valores extremos (>0.98 ou <0.02) indicam mercado quase resolvido.
        # Nesse caso usa gamma_yes/gamma_no como fallback para evitar exibir "99¢".
        def _valid_price(clob_price, gamma_price):
            if clob_price is not None and 0.02 <= clob_price <= 0.98:
                return clob_price
            if gamma_price is not None and 0.02 <= gamma_price <= 0.98:
                return gamma_price
            return clob_price or gamma_price

        up_buy = _valid_price(clob_up, gamma_yes)
        down_buy = _valid_price(clob_down, gamma_no)

        logger.debug(
            "[Polymarket] Snapshot OK: best_ask UP=%.4f DOWN=%.4f | gamma UP=%.4f DOWN=%.4f | %.2fs",
            clob_up or 0, clob_down or 0, gamma_yes or 0, gamma_no or 0, time.time() - t0
        )
    except Exception as e:
        logger.warning("[Polymarket] Erro ao buscar CLOB prices/orderbook: %s", e)

    return {
        "ok": True,
        "market": market,
        "tokens": {"up_token_id": up_token_id, "down_token_id": down_token_id},
        "prices": {"up": up_buy, "down": down_buy},
        "prices_gamma": {"up": gamma_yes, "down": gamma_no},
        "orderbook": {"up": up_book_summary, "down": down_book_summary},
    }


def fetch_price_to_beat(market: Optional[dict] = None, event_start_ts: Optional[int] = None) -> Optional[float]:
    """
    Busca o Price to Beat do mercado BTC 15m da Polymarket.

    A Polymarket usa o preço Chainlink BTC/USD no momento exato do eventStartTime
    como referência para resolver o mercado. A ordem de prioridade é:

    1. Campo `startPrice` do mercado Gamma (quando disponível — mais preciso)
    2. Candle OKX 1m exato no timestamp do eventStartTime (aproximação)
    3. Candle OKX mais próximo como último recurso

    Args:
        market: Dict do mercado retornado pela Gamma API (opcional).
        event_start_ts: Timestamp Unix do início do período (opcional, usado se market=None).
    """
    # Prioridade 1: campo startPrice do mercado Gamma
    if market:
        for field in ("startPrice", "start_price", "referencePrice", "reference_price"):
            val = market.get(field)
            if val is not None:
                price = None
                try:
                    price = float(val)
                except (TypeError, ValueError):
                    pass
                if price and price > 1000:  # sanity check: BTC > $1000
                    logger.debug("[PriceToBeat] Usando campo '%s' do Gamma: $%.2f", field, price)
                    return price

        # Tenta extrair do campo description ou resolutionSource se contiver o preço
        if not event_start_ts and market.get("eventStartTime"):
            try:
                from datetime import datetime, timezone
                st = datetime.fromisoformat(market["eventStartTime"].replace("Z", "+00:00"))
                event_start_ts = int(st.timestamp())
            except Exception:
                pass

    if not event_start_ts:
        return None

    # Prioridade 2 e 3: candle OKX 1m no timestamp do eventStartTime
    try:
        ts_ms = event_start_ts * 1000
        # OKX retorna candles em ordem decrescente; buscamos os 3 candles ao redor do timestamp
        url = f'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT&bar=1m&after={ts_ms + 90000}&limit=3'
        r = requests.get(url, timeout=5)
        if r.ok:
            candles = r.json().get('data', [])
            # Busca o candle exato
            for c in candles:
                candle_ts = int(c[0]) // 1000
                if candle_ts == event_start_ts:
                    price = float(c[1])  # preço de abertura do candle
                    logger.debug("[PriceToBeat] Candle OKX exato em %d: $%.2f", event_start_ts, price)
                    return price
            # Fallback: candle mais próximo (dentro de 60s)
            for c in candles:
                candle_ts = int(c[0]) // 1000
                if abs(candle_ts - event_start_ts) <= 60:
                    price = float(c[1])
                    logger.debug("[PriceToBeat] Candle OKX aproximado (delta=%ds): $%.2f",
                                 abs(candle_ts - event_start_ts), price)
                    return price
    except Exception as e:
        logger.debug("[PriceToBeat] Erro ao buscar candle OKX: %s", e)

    return None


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


def run_analysis_cycle() -> dict:
    """Executa um ciclo completo de análise e retorna o estado como dicionário JSON-serializável."""
    global _binance_stream, _polymarket_ws_stream
    _cycle_start = time.time()

    timing = get_candle_window_timing(CONFIG["candle_window_minutes"])

    ws_tick = _binance_stream.get_last() if _binance_stream else None
    # Valida frescor do WebSocket Binance: descarta se mais antigo que 30 segundos
    ws_price = None
    if ws_tick:
        ws_age_s = (datetime.now(timezone.utc) - ws_tick["updated_at"]).total_seconds() if ws_tick.get("updated_at") else 999
        if ws_age_s <= 30:
            ws_price = ws_tick["price"]
        else:
            logger.debug("[BinanceWS] Preço descartado por ser antigo demais (%.0fs)", ws_age_s)

    poly_ws_tick = _polymarket_ws_stream.get_last() if _polymarket_ws_stream else None
    # Valida frescor do WebSocket Polymarket Chainlink: descarta se mais antigo que 60 segundos
    poly_ws_price = None
    if poly_ws_tick:
        poly_ws_age_s = (datetime.now(timezone.utc) - poly_ws_tick["updated_at"]).total_seconds() if poly_ws_tick.get("updated_at") else 999
        if poly_ws_age_s <= 60:
            poly_ws_price = poly_ws_tick["price"]
        else:
            logger.debug("[PolymarketWS] Preço Chainlink descartado por ser antigo demais (%.0fs)", poly_ws_age_s)

    # ─── Paralelizar todas as chamadas HTTP pesadas com ThreadPoolExecutor ───
    from concurrent.futures import ThreadPoolExecutor, as_completed
    results = {}
    errors = {}

    def _fetch_klines_1m():
        return fetch_klines(interval="1m", limit=240)
    def _fetch_klines_5m():
        return fetch_klines(interval="5m", limit=200)
    def _fetch_last_price():
        return fetch_last_price()
    def _fetch_chainlink():
        if poly_ws_price:
            return {"price": poly_ws_price, "source": "polymarket_ws"}
        return fetch_chainlink_btc_usd()
    def _fetch_poly():
        return fetch_polymarket_snapshot()

    tasks = {
        "klines_1m": _fetch_klines_1m,
        "klines_5m": _fetch_klines_5m,
        "last_price": _fetch_last_price,
        "chainlink": _fetch_chainlink,
        "poly": _fetch_poly,
    }

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fn): name for name, fn in tasks.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except Exception as e:
                errors[name] = str(e)

    if errors:
        logger.warning("[Ciclo] Erros nas chamadas paralelas: %s", errors)
    if "klines_1m" in errors or "last_price" in errors:
        logger.error("[Ciclo] Falha crítica — klines ou last_price indisponíveis: %s", errors)
        return {"error": f"Erro ao buscar klines: {errors.get('klines_1m') or errors.get('last_price')}", "timestamp": datetime.now(timezone.utc).isoformat()}

    klines_1m = results.get("klines_1m", [])
    klines_5m = results.get("klines_5m", [])
    last_price = results.get("last_price")
    chainlink = results.get("chainlink")
    poly = results.get("poly", {"ok": False, "reason": "fetch_error"})

    settlement_left_min = None
    if poly.get("ok") and poly.get("market", {}).get("endDate"):
        try:
            end_dt = datetime.fromisoformat(poly["market"]["endDate"].replace("Z", "+00:00"))
            settlement_left_min = (end_dt.timestamp() - time.time()) / 60
        except Exception:
            pass

    time_left_min = settlement_left_min if settlement_left_min is not None else timing["remaining_minutes"]

    candles = klines_1m
    closes = [c["close"] for c in candles]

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
        failed_vwap_reclaim = (closes[-1] < vwap_now_series and closes[-2] > vwap_series[-2])

    regime_info = detect_regime(
        price=last_price,
        vwap=vwap_now_series,
        vwap_slope=vwap_slope,
        vwap_cross_count=vwap_cross_count,
        volume_recent=volume_recent,
        volume_avg=volume_avg,
    )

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

    time_aware = apply_time_awareness(scored["raw_up"], time_left_min, CONFIG["candle_window_minutes"])

    market_up = poly["prices"]["up"] if poly.get("ok") else None
    market_down = poly["prices"]["down"] if poly.get("ok") else None
    edge = compute_edge(time_aware["adjusted_up"], time_aware["adjusted_down"], market_up, market_down)

    rec = decide(
        remaining_minutes=time_left_min,
        edge_up=edge["edge_up"],
        edge_down=edge["edge_down"],
        model_up=time_aware["adjusted_up"],
        model_down=time_aware["adjusted_down"],
    )

    spot_price = ws_price or last_price
    spot_source = "binance_ws" if ws_price else "okx_rest"
    current_price = chainlink["price"] if chainlink else None
    chainlink_source = chainlink.get("source", "unknown") if chainlink else None

    # Determina o sinal principal
    p_long = time_aware.get("adjusted_up")
    p_short = time_aware.get("adjusted_down")
    if p_long and p_short and p_long > p_short:
        signal = "LONG"
    elif p_short and p_long and p_short > p_long:
        signal = "SHORT"
    else:
        signal = "NEUTRAL"

    # Formata tempo restante
    total_s = max(0, int((time_left_min or 0) * 60))
    m, s = divmod(total_s, 60)
    time_left_str = f"{m:02d}:{s:02d}"

    # Determina narrativa do MACD
    if macd is None:
        macd_label = "-"
    elif macd.get("hist", 0) < 0:
        macd_label = "Bearish (expandindo)" if macd.get("hist_delta") and macd["hist_delta"] < 0 else "Bearish"
    else:
        macd_label = "Bullish (expandindo)" if macd.get("hist_delta") and macd["hist_delta"] > 0 else "Bullish"

    ha_color = consec.get("color", "gray")
    ha_count = consec.get("count", 0)
    ha_label = f"{'LONG' if ha_color == 'green' else 'SHORT' if ha_color == 'red' else 'NEUTRO'} ({ha_count} candles)"

    rsi_arrow = "↑" if rsi_slope and rsi_slope > 0 else "↓" if rsi_slope and rsi_slope < 0 else "→"
    rsi_label = f"{round(rsi_now, 1) if rsi_now else '-'} {rsi_arrow}"

    vwap_slope_label = "UP ↑" if vwap_slope and vwap_slope > 0 else "DOWN ↓" if vwap_slope and vwap_slope < 0 else "FLAT →"
    vwap_dist_pct = f"{round(vwap_dist * 100, 2):+.2f}%" if vwap_dist is not None else "-"

    regime = regime_info.get("regime", "-")

    action = rec.get("action", "NO_TRADE")
    side = rec.get("side", "")
    phase = rec.get("phase", "-")
    strength = rec.get("strength", "")
    reason = rec.get("reason", "")

    if action == "ENTER":
        action_label = f"ENTRAR ({phase}) - {strength}"
        signal_label = f"COMPRAR {side}"
    else:
        action_label = f"SEM TRADE ({phase}) - {reason}"
        signal_label = "AGUARDAR"

    market_name = ""
    market_slug = ""
    market_start_ts = None
    market_end_ts = None
    market_url = ""
    market_liquidity = None
    market_volume = None
    market_resolution_source = ""

    if poly.get("ok") and poly.get("market"):
        mkt = poly["market"]
        market_name = mkt.get("question", "") or mkt.get("slug", "")
        market_slug = mkt.get("slug", "")
        market_url = f"https://polymarket.com/event/{market_slug}" if market_slug else ""
        market_resolution_source = mkt.get("resolutionSource", "")
        market_liquidity = round(float(mkt.get("liquidityNum") or mkt.get("liquidity") or 0), 2)
        market_volume = round(float(mkt.get("volume24hr") or mkt.get("volumeNum") or 0), 2)
        # Timestamps de início e fim
        try:
            if mkt.get("eventStartTime"):
                from datetime import datetime, timezone
                st = datetime.fromisoformat(mkt["eventStartTime"].replace("Z", "+00:00"))
                market_start_ts = int(st.timestamp())
            if mkt.get("endDate"):
                et = datetime.fromisoformat(mkt["endDate"].replace("Z", "+00:00"))
                market_end_ts = int(et.timestamp())
        except Exception:
            pass

    # Price to Beat: preço BTC no início do período (referência Chainlink da Polymarket)
    # Passa o objeto market completo para tentar usar startPrice do Gamma primeiro
    _mkt_obj = poly.get("market") if poly.get("ok") else None
    price_to_beat = fetch_price_to_beat(market=_mkt_obj, event_start_ts=market_start_ts)

    _cycle_elapsed = time.time() - _cycle_start
    logger.info(
        "[Ciclo] ✓ BTC=$%.2f | %s → %s | Edge UP=%+.1f%% DOWN=%+.1f%% | Fase=%s | %.2fs",
        spot_price or 0,
        signal,
        action_label,
        (edge.get("edge_up") or 0) * 100,
        (edge.get("edge_down") or 0) * 100,
        phase,
        _cycle_elapsed,
    )

    return {
        "timestamp": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "session": get_btc_session(),
        "market_name": market_name,
        "spot_price": round(spot_price, 2) if spot_price else None,
        "spot_source": spot_source,
        "chainlink_price": round(current_price, 2) if current_price else None,
        "chainlink_source": chainlink_source,
        "time_left": time_left_str,
        "time_left_min": round(time_left_min, 2) if time_left_min else None,
        "poly_up": round(market_up * 100, 1) if market_up else None,
        "poly_down": round(market_down * 100, 1) if market_down else None,
        "heiken_ashi": ha_label,
        "heiken_color": ha_color,
        "rsi": rsi_label,
        "rsi_value": round(rsi_now, 1) if rsi_now else None,
        "rsi_direction": "up" if rsi_slope and rsi_slope > 0 else "down" if rsi_slope and rsi_slope < 0 else "neutral",
        "macd": macd_label,
        "macd_direction": "up" if macd and macd.get("hist", 0) > 0 else "down",
        "vwap": round(vwap_now_series, 0) if vwap_now_series else None,
        "vwap_dist": vwap_dist_pct,
        "vwap_slope": vwap_slope_label,
        "vwap_direction": "up" if vwap_slope and vwap_slope > 0 else "down" if vwap_slope and vwap_slope < 0 else "neutral",
        "regime": regime,
        "regime_direction": "up" if "UP" in regime else "down" if "DOWN" in regime else "neutral",
        "signal": signal,
        "p_long": round(p_long * 100, 1) if p_long else None,
        "p_short": round(p_short * 100, 1) if p_short else None,
        "action": action,
        "action_label": action_label,
        "signal_label": signal_label,
        "side": side,
        "edge_up": round(edge["edge_up"] * 100, 2) if edge.get("edge_up") else None,
        "edge_down": round(edge["edge_down"] * 100, 2) if edge.get("edge_down") else None,
        # Dados completos do mercado ativo
        "market_slug": market_slug,
        "market_url": market_url,
        "market_start_ts": market_start_ts,
        "market_end_ts": market_end_ts,
        "market_liquidity": market_liquidity,
        "market_volume": market_volume,
        "market_resolution_source": market_resolution_source,
        # Price to Beat: preço BTC de referência no início do período
        "price_to_beat": round(price_to_beat, 2) if price_to_beat else None,
        # Campos internos para o Paper Trading (estrutura aninhada esperada pelo engine)
        "_rec": {
            "action": action,
            "side": side,
            "phase": phase,
            "strength": strength,
            "reason": reason,
        },
        "_poly": {
            "ok": poly.get("ok", False),
            "market": poly.get("market", {}),
            "prices": poly.get("prices", {}),
            "orderbook": poly.get("orderbook", {}),
        },
        "_spot_price": round(spot_price, 2) if spot_price else None,
    }


async def analysis_loop():
    """Loop assíncrono que atualiza o estado global a cada ciclo."""
    global _state, _running
    _running = True
    _snapshot_counter = 0
    logger.info("[Loop] Iniciando loop de análise (intervalo=%ds)", CONFIG.get("poll_interval_s", 12))
    while _running:
        try:
            _state = await asyncio.get_event_loop().run_in_executor(None, run_analysis_cycle)
            # Paper Trading: tenta abrir ordem e resolve ordens pendentes
            if _state and not _state.get("error"):
                # Monta o estado no formato esperado pelo engine do Paper Trading
                pt_state = {
                    "rec": _state.get("_rec", {}),
                    "poly": _state.get("_poly", {}),
                    "spot_price": _state.get("_spot_price"),
                    "price_to_beat": _state.get("price_to_beat"),
                    "time_left_min": _state.get("time_left_min"),
                }
                await asyncio.get_event_loop().run_in_executor(None, try_open_order, pt_state)
                await asyncio.get_event_loop().run_in_executor(None, resolve_open_orders, pt_state)
                # Salva snapshot de PnL a cada 4 ciclos (~1 minuto)
                _snapshot_counter += 1
                if _snapshot_counter >= 4:
                    await asyncio.get_event_loop().run_in_executor(None, save_snapshot, pt_state)
                    _snapshot_counter = 0
        except Exception as e:
            logger.error("[Loop] Exceção no ciclo de análise: %s", e, exc_info=True)
            _state = {"error": str(e), "timestamp": datetime.now(timezone.utc).strftime("%H:%M:%S UTC")}
        await asyncio.sleep(CONFIG.get("poll_interval_s", 12))


@app.on_event("startup")
async def startup_event():
    global _binance_stream, _polymarket_ws_stream
    logger.info("[Startup] Polymarket BTC 15m Assistant iniciando...")
    # Inicializa o banco de Paper Trading
    pt_init_db()
    # Resolve retroativamente apostas abertas cujos mercados já fecharam
    # (garante consistência ao reiniciar o servidor após downtime)
    try:
        await asyncio.get_event_loop().run_in_executor(None, pt_resolve_retroactively)
        logger.info("[Startup] Resolução retroativa de apostas concluída.")
    except Exception as e:
        logger.warning("[Startup] Erro na resolução retroativa: %s", e)
    _binance_stream = start_binance_trade_stream()
    _polymarket_ws_stream = start_polymarket_chainlink_stream()
    await asyncio.sleep(2)
    asyncio.create_task(analysis_loop())
    logger.info("[Startup] Sistema pronto — loop de análise iniciado")


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    """Serve o dashboard HTML principal."""
    html_path = os.path.join(os.path.dirname(__file__), "templates", "dashboard.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/api/state")
async def get_state():
    """Retorna o estado atual como JSON (polling simples)."""
    return _state


@app.get("/api/paper")
async def get_paper_summary():
    """Retorna o resumo completo do Paper Trading (banca, histórico, PnL)."""
    return pt_get_summary()


@app.get("/api/paper/orders")
async def get_paper_orders():
    """Retorna as ordens recentes do Paper Trading."""
    return {"open": get_open_orders(), "recent": get_recent_orders(20)}


@app.post("/api/paper/resolve")
async def resolve_paper_orders():
    """
    Dispara manualmente a resolução retroativa de todas as apostas abertas.
    Útil após downtime ou para forçar atualização imediata do histórico.
    """
    try:
        await asyncio.get_event_loop().run_in_executor(None, pt_resolve_retroactively)
        summary = pt_get_summary()
        return {
            "ok": True,
            "message": "Resolução retroativa concluída.",
            "summary": summary,
        }
    except Exception as e:
        logger.error("[API] Erro na resolução retroativa manual: %s", e)
        return {"ok": False, "error": str(e)}


@app.get("/api/logs")
async def get_logs(level: str = "INFO", limit: int = 100):
    """Retorna os logs recentes em memória para o dashboard Console."""
    from src.utils.logger import get_memory_buffer
    entries = get_memory_buffer()
    level_order = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3, "CRITICAL": 4}
    min_level = level_order.get(level.upper(), 1)
    filtered = [e for e in entries if level_order.get(e.get("level", "INFO"), 0) >= min_level]
    return {"logs": filtered[-limit:]}


@app.get("/api/stream")
async def stream_state():
    """Transmite o estado em tempo real via Server-Sent Events (SSE)."""
    async def event_generator():
        last_sent = None
        while True:
            current = json.dumps(_state)
            if current != last_sent:
                yield f"data: {current}\n\n"
                last_sent = current
            await asyncio.sleep(1)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )
