"""
Módulo de integração com dados de mercado BTC.
Fonte primária: OKX (acessível globalmente, sem restrição geográfica).
Fallback: Binance (pode estar bloqueada em algumas regiões).

A interface pública (fetch_klines, fetch_last_price) permanece idêntica
para garantir compatibilidade total com o restante do código.
"""

import requests
from typing import Optional
from src.config import CONFIG

SYMBOL = CONFIG["symbol"]  # "BTCUSDT"

# Mapeamento de intervalo Binance → OKX
_OKX_INTERVAL_MAP = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1H",
    "2h": "2H",
    "4h": "4H",
    "6h": "6H",
    "12h": "12H",
    "1d": "1D",
    "1w": "1W",
}

OKX_BASE_URL = "https://www.okx.com"
OKX_INST_ID = "BTC-USDT"  # Equivalente a BTCUSDT


def _to_number(x) -> Optional[float]:
    """Converte um valor para float, retornando None se inválido."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _fetch_klines_okx(interval: str = "1m", limit: int = 240) -> list[dict]:
    """
    Busca candles OHLCV da OKX.
    Formato de retorno da OKX: [ts, open, high, low, close, vol, volCcy, volCcyQuote, confirm]
    """
    bar = _OKX_INTERVAL_MAP.get(interval, "1m")
    url = f"{OKX_BASE_URL}/api/v5/market/candles"
    params = {"instId": OKX_INST_ID, "bar": bar, "limit": str(min(limit, 300))}
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json().get("data", [])

    # OKX retorna do mais recente para o mais antigo — invertemos para ordem cronológica
    data = list(reversed(data))

    candles = []
    for k in data:
        candles.append({
            "open_time":  int(k[0]),
            "open":       float(k[1]),
            "high":       float(k[2]),
            "low":        float(k[3]),
            "close":      float(k[4]),
            "volume":     float(k[5]),
            "close_time": int(k[0]) + 59999,  # aproximação do close_time
        })
    return candles


def _fetch_klines_okx_paginated(interval: str = "1m", limit: int = 240) -> list[dict]:
    """
    Busca mais de 300 candles da OKX paginando com o parâmetro 'after'.
    """
    if limit <= 300:
        return _fetch_klines_okx(interval, limit)

    bar = _OKX_INTERVAL_MAP.get(interval, "1m")
    url = f"{OKX_BASE_URL}/api/v5/market/candles"
    all_candles = []
    after = None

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

        # Paginação: 'after' recebe o timestamp mais antigo do lote atual
        after = data[-1][0]

    # Ordena cronologicamente (do mais antigo para o mais recente)
    all_candles.sort(key=lambda c: c["open_time"])
    return all_candles[-limit:]


def _fetch_last_price_okx() -> Optional[float]:
    """Busca o último preço do BTC via OKX ticker."""
    url = f"{OKX_BASE_URL}/api/v5/market/ticker"
    resp = requests.get(url, params={"instId": OKX_INST_ID}, timeout=10)
    resp.raise_for_status()
    data = resp.json().get("data", [])
    if data:
        return _to_number(data[0].get("last"))
    return None


def fetch_klines(interval: str = "1m", limit: int = 240) -> list[dict]:
    """
    Busca os candles (klines) do par BTCUSDT.
    Tenta OKX primeiro; faz fallback para Binance se necessário.

    Args:
        interval: Intervalo do candle (ex: '1m', '5m', '15m').
        limit: Número máximo de candles a retornar.

    Returns:
        Lista de dicionários com os campos:
        'open_time', 'open', 'high', 'low', 'close', 'volume', 'close_time'.
    """
    try:
        return _fetch_klines_okx_paginated(interval, limit)
    except Exception:
        pass

    # Fallback: Binance
    binance_base = CONFIG.get("binance_base_url", "https://api.binance.com")
    url = f"{binance_base}/api/v3/klines"
    params = {"symbol": SYMBOL, "interval": interval, "limit": limit}
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    raw = resp.json()

    candles = []
    for k in raw:
        candles.append({
            "open_time":  int(k[0]),
            "open":       float(k[1]),
            "high":       float(k[2]),
            "low":        float(k[3]),
            "close":      float(k[4]),
            "volume":     float(k[5]),
            "close_time": int(k[6]),
        })
    return candles


def fetch_last_price() -> Optional[float]:
    """
    Busca o último preço negociado do BTC em USD.
    Tenta OKX primeiro; faz fallback para Binance.

    Returns:
        Preço atual do BTC em USD, ou None se indisponível.
    """
    try:
        price = _fetch_last_price_okx()
        if price:
            return price
    except Exception:
        pass

    # Fallback: Binance
    binance_base = CONFIG.get("binance_base_url", "https://api.binance.com")
    url = f"{binance_base}/api/v3/ticker/price"
    resp = requests.get(url, params={"symbol": SYMBOL}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    return _to_number(data.get("price"))
