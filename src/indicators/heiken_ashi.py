"""
Indicador Heiken Ashi - transformação de candles para suavizar o ruído de preço.
Portado do original JavaScript para Python.
"""

from typing import Optional


def compute_heiken_ashi(candles: list[dict]) -> list[dict]:
    """
    Transforma uma série de candles OHLCV em candles Heiken Ashi.

    Fórmulas:
        HA_Close = (open + high + low + close) / 4
        HA_Open  = (HA_Open_prev + HA_Close_prev) / 2  (primeiro: (open + close) / 2)
        HA_High  = max(high, HA_Open, HA_Close)
        HA_Low   = min(low, HA_Open, HA_Close)

    Args:
        candles: Lista de candles com campos 'open', 'high', 'low', 'close'.

    Returns:
        Lista de candles Heiken Ashi com campos 'open', 'high', 'low', 'close',
        'is_green' e 'body'.
    """
    if not candles:
        return []

    ha_candles = []
    prev_ha_open = None
    prev_ha_close = None

    for c in candles:
        ha_close = (c["open"] + c["high"] + c["low"] + c["close"]) / 4

        if prev_ha_open is None:
            ha_open = (c["open"] + c["close"]) / 2
        else:
            ha_open = (prev_ha_open + prev_ha_close) / 2

        ha_high = max(c["high"], ha_open, ha_close)
        ha_low = min(c["low"], ha_open, ha_close)

        is_green = ha_close >= ha_open
        body = abs(ha_close - ha_open)

        ha_candles.append({
            "open": ha_open,
            "high": ha_high,
            "low": ha_low,
            "close": ha_close,
            "is_green": is_green,
            "color": "green" if is_green else "red",
            "body": body,
        })

        prev_ha_open = ha_open
        prev_ha_close = ha_close

    return ha_candles


def count_consecutive(ha_candles: list[dict]) -> dict:
    """
    Conta o número de candles consecutivos da mesma cor no final da série.

    Args:
        ha_candles: Lista de candles Heiken Ashi.

    Returns:
        Dicionário com 'color' (str: 'green' ou 'red') e 'count' (int).
    """
    if not ha_candles:
        return {"color": None, "count": 0}

    last_color = ha_candles[-1]["color"]
    count = 0

    for c in reversed(ha_candles):
        if c["color"] == last_color:
            count += 1
        else:
            break

    return {"color": last_color, "count": count}
