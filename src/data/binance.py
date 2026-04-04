"""
Módulo de integração com dados de mercado BTC.
Fonte primária: OKX (acessível globalmente, sem restrição geográfica).
Fallback: Binance (pode estar bloqueada em algumas regiões).

A interface pública (fetch_klines, fetch_last_price) permanece idêntica
para garantir compatibilidade total com o restante do código.
"""

import time
import requests
from typing import Optional
from src.config import CONFIG
from src.utils.logger import get_logger

logger = get_logger(__name__)

SYMBOL = CONFIG["symbol"]  # "BTCUSDT"

# Mapeamento de intervalo Binance → OKX
_OKX_INTERVAL_MAP = {
    "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m",
    "30m": "30m", "1h": "1H", "2h": "2H", "4h": "4H",
    "6h": "6H", "12h": "12H", "1d": "1D", "1w": "1W",
}

OKX_BASE_URL = "https://www.okx.com"
OKX_INST_ID = "BTC-USDT"


def _to_number(x) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _fetch_klines_okx(interval: str = "1m", limit: int = 240) -> list[dict]:
    bar = _OKX_INTERVAL_MAP.get(interval, "1m")
    url = f"{OKX_BASE_URL}/api/v5/market/candles"
    params = {"instId": OKX_INST_ID, "bar": bar, "limit": str(min(limit, 300))}

    t0 = time.time()
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    elapsed = time.time() - t0

    data = list(reversed(resp.json().get("data", [])))
    candles = [{
        "open_time":  int(k[0]),
        "open":       float(k[1]),
        "high":       float(k[2]),
        "low":        float(k[3]),
        "close":      float(k[4]),
        "volume":     float(k[5]),
        "close_time": int(k[0]) + 59999,
    } for k in data]

    logger.debug("[OKX] klines %s x%d retornados em %.2fs | último close: %.2f",
                 interval, len(candles), elapsed,
                 candles[-1]["close"] if candles else 0)
    return candles


def _fetch_klines_okx_paginated(interval: str = "1m", limit: int = 240) -> list[dict]:
    if limit <= 300:
        return _fetch_klines_okx(interval, limit)

    bar = _OKX_INTERVAL_MAP.get(interval, "1m")
    url = f"{OKX_BASE_URL}/api/v5/market/candles"
    all_candles = []
    after = None
    pages = 0

    logger.debug("[OKX] Iniciando paginação: %s x%d candles", interval, limit)

    while len(all_candles) < limit:
        batch_size = min(300, limit - len(all_candles))
        params = {"instId": OKX_INST_ID, "bar": bar, "limit": str(batch_size)}
        if after:
            params["after"] = str(after)

        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json().get("data", [])
        if not data:
            break

        for k in data:
            all_candles.append({
                "open_time":  int(k[0]),
                "open":       float(k[1]),
                "high":       float(k[2]),
                "low":        float(k[3]),
                "close":      float(k[4]),
                "volume":     float(k[5]),
                "close_time": int(k[0]) + 59999,
            })
        after = data[-1][0]
        pages += 1

    all_candles.sort(key=lambda c: c["open_time"])
    result = all_candles[-limit:]
    logger.debug("[OKX] Paginação concluída: %d páginas, %d candles retornados", pages, len(result))
    return result


def _fetch_last_price_okx() -> Optional[float]:
    url = f"{OKX_BASE_URL}/api/v5/market/ticker"
    t0 = time.time()
    resp = requests.get(url, params={"instId": OKX_INST_ID}, timeout=10)
    resp.raise_for_status()
    elapsed = time.time() - t0

    data = resp.json().get("data", [])
    price = _to_number(data[0].get("last")) if data else None
    logger.debug("[OKX] Ticker BTC-USDT: $%.2f (%.2fs)", price or 0, elapsed)
    return price


def fetch_klines(interval: str = "1m", limit: int = 240) -> list[dict]:
    """
    Busca os candles (klines) do par BTCUSDT.
    Tenta OKX primeiro; faz fallback para Binance se necessário.
    """
    try:
        return _fetch_klines_okx_paginated(interval, limit)
    except Exception as e:
        logger.warning("[OKX] Falha ao buscar klines %s: %s — tentando Binance", interval, e)

    # Fallback: Binance
    try:
        binance_base = CONFIG.get("binance_base_url", "https://api.binance.com")
        url = f"{binance_base}/api/v3/klines"
        params = {"symbol": SYMBOL, "interval": interval, "limit": limit}
        t0 = time.time()
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        elapsed = time.time() - t0
        raw = resp.json()
        candles = [{
            "open_time":  int(k[0]),
            "open":       float(k[1]),
            "high":       float(k[2]),
            "low":        float(k[3]),
            "close":      float(k[4]),
            "volume":     float(k[5]),
            "close_time": int(k[6]),
        } for k in raw]
        logger.info("[Binance] Fallback klines %s x%d em %.2fs", interval, len(candles), elapsed)
        return candles
    except Exception as e:
        logger.error("[Binance] Fallback também falhou para klines %s: %s", interval, e)
        raise


def fetch_last_price() -> Optional[float]:
    """
    Busca o último preço negociado do BTC em USD.
    Tenta OKX primeiro; faz fallback para Binance.
    """
    try:
        price = _fetch_last_price_okx()
        if price:
            return price
    except Exception as e:
        logger.warning("[OKX] Falha ao buscar ticker: %s — tentando Binance", e)

    # Fallback: Binance
    try:
        binance_base = CONFIG.get("binance_base_url", "https://api.binance.com")
        url = f"{binance_base}/api/v3/ticker/price"
        resp = requests.get(url, params={"symbol": SYMBOL}, timeout=10)
        resp.raise_for_status()
        price = _to_number(resp.json().get("price"))
        logger.info("[Binance] Fallback ticker: $%.2f", price or 0)
        return price
    except Exception as e:
        logger.error("[Binance] Fallback ticker também falhou: %s", e)
        return None
