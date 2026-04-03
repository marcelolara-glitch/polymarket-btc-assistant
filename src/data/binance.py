"""
Módulo de integração com a API REST da Binance.
Responsável por buscar candles (klines) e o último preço do BTC.
Portado do original JavaScript para Python.
"""

import requests
from typing import Optional
from src.config import CONFIG


BINANCE_BASE_URL = CONFIG["binance_base_url"]
SYMBOL = CONFIG["symbol"]


def _to_number(x) -> Optional[float]:
    """Converte um valor para float, retornando None se inválido."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fetch_klines(interval: str = "1m", limit: int = 240) -> list[dict]:
    """
    Busca os candles (klines) do par BTCUSDT na Binance.

    Args:
        interval: Intervalo do candle (ex: '1m', '5m', '15m').
        limit: Número máximo de candles a retornar (máx: 1000).

    Returns:
        Lista de dicionários com os campos:
        'open_time', 'open', 'high', 'low', 'close', 'volume', 'close_time'.
    """
    url = f"{BINANCE_BASE_URL}/api/v3/klines"
    params = {"symbol": SYMBOL, "interval": interval, "limit": limit}
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    raw = resp.json()

    candles = []
    for k in raw:
        candles.append({
            "open_time": int(k[0]),
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
            "volume": float(k[5]),
            "close_time": int(k[6]),
        })
    return candles


def fetch_last_price() -> Optional[float]:
    """
    Busca o último preço negociado do BTCUSDT na Binance.

    Returns:
        Preço atual do BTC em USD, ou None se indisponível.
    """
    url = f"{BINANCE_BASE_URL}/api/v3/ticker/price"
    resp = requests.get(url, params={"symbol": SYMBOL}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    return _to_number(data.get("price"))
