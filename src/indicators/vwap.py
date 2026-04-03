"""
Indicador VWAP (Volume Weighted Average Price).
Portado do original JavaScript para Python.
"""

from typing import Optional


def compute_session_vwap(candles: list[dict]) -> Optional[float]:
    """
    Calcula o VWAP de sessão para todos os candles fornecidos.
    Usa o preço típico: (high + low + close) / 3.

    Args:
        candles: Lista de candles com campos 'high', 'low', 'close' e 'volume'.

    Returns:
        Valor do VWAP, ou None se não houver volume.
    """
    if not candles:
        return None

    cumulative_tp_vol = 0.0
    cumulative_vol = 0.0

    for c in candles:
        typical_price = (c["high"] + c["low"] + c["close"]) / 3
        vol = c["volume"]
        cumulative_tp_vol += typical_price * vol
        cumulative_vol += vol

    if cumulative_vol == 0:
        return None

    return cumulative_tp_vol / cumulative_vol


def compute_vwap_series(candles: list[dict]) -> list[float]:
    """
    Gera uma série completa de valores VWAP, calculando o VWAP acumulado
    para cada ponto da série de candles.

    Args:
        candles: Lista de candles com campos 'high', 'low', 'close' e 'volume'.

    Returns:
        Lista de valores VWAP, um para cada candle.
    """
    series = []
    cumulative_tp_vol = 0.0
    cumulative_vol = 0.0

    for c in candles:
        typical_price = (c["high"] + c["low"] + c["close"]) / 3
        vol = c["volume"]
        cumulative_tp_vol += typical_price * vol
        cumulative_vol += vol

        if cumulative_vol > 0:
            series.append(cumulative_tp_vol / cumulative_vol)
        else:
            series.append(c["close"])

    return series
