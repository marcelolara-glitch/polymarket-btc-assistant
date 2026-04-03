"""
Indicador RSI (Relative Strength Index) e utilitários de séries.
Portado do original JavaScript para Python.
"""

from typing import Optional


def compute_rsi(closes: list[float], period: int = 14) -> Optional[float]:
    """
    Calcula o RSI (Relative Strength Index) para a série de fechamentos fornecida.
    Utiliza média simples de ganhos e perdas (não o suavizamento de Wilder).

    Args:
        closes: Lista de preços de fechamento em ordem cronológica.
        period: Período do RSI (padrão: 14).

    Returns:
        Valor do RSI entre 0 e 100, ou None se dados insuficientes.
    """
    if len(closes) < period + 1:
        return None

    window = closes[-(period + 1):]
    gains = []
    losses = []

    for i in range(1, len(window)):
        delta = window[i] - window[i - 1]
        if delta > 0:
            gains.append(delta)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(delta))

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    if avg_loss == 0:
        return 100.0

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return max(0.0, min(100.0, rsi))


def sma(values: list[float], period: int) -> Optional[float]:
    """
    Calcula a Média Móvel Simples (SMA) dos últimos `period` valores.

    Args:
        values: Lista de valores numéricos.
        period: Número de períodos para a média.

    Returns:
        Valor da SMA, ou None se dados insuficientes.
    """
    if len(values) < period:
        return None
    window = values[-period:]
    return sum(window) / len(window)


def slope_last(values: list[float], points: int = 3) -> Optional[float]:
    """
    Calcula a inclinação (slope) linear entre o primeiro e o último valor
    dos últimos `points` elementos da série.

    Args:
        values: Lista de valores numéricos.
        points: Número de pontos para calcular a inclinação.

    Returns:
        Inclinação por passo, ou None se dados insuficientes.
    """
    if len(values) < points:
        return None
    window = values[-points:]
    if len(window) < 2:
        return None
    return (window[-1] - window[0]) / (len(window) - 1)
