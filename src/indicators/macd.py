"""
Indicador MACD (Moving Average Convergence Divergence).
Portado do original JavaScript para Python.
"""

from typing import Optional


def _ema(values: list[float], period: int) -> Optional[float]:
    """
    Calcula a EMA (Exponential Moving Average) para toda a série fornecida,
    retornando apenas o valor final.

    Args:
        values: Lista de valores numéricos em ordem cronológica.
        period: Período da EMA.

    Returns:
        Valor final da EMA, ou None se dados insuficientes.
    """
    if len(values) < period:
        return None

    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period  # Inicializa com SMA dos primeiros `period` valores

    for v in values[period:]:
        ema = v * k + ema * (1 - k)

    return ema


def compute_macd(
    closes: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9
) -> Optional[dict]:
    """
    Calcula o MACD, linha de sinal e histograma para a série de fechamentos.

    Args:
        closes: Lista de preços de fechamento em ordem cronológica.
        fast: Período da EMA rápida (padrão: 12).
        slow: Período da EMA lenta (padrão: 26).
        signal: Período da EMA do sinal (padrão: 9).

    Returns:
        Dicionário com 'macd', 'signal', 'hist' e 'hist_delta', ou None se dados insuficientes.
    """
    min_len = slow + signal
    if len(closes) < min_len:
        return None

    # Calcula série de MACD (fast EMA - slow EMA) para cada ponto
    macd_series = []
    for i in range(slow, len(closes) + 1):
        sub = closes[:i]
        fast_ema = _ema(sub, fast)
        slow_ema = _ema(sub, slow)
        if fast_ema is not None and slow_ema is not None:
            macd_series.append(fast_ema - slow_ema)

    if len(macd_series) < signal:
        return None

    # Valor atual do MACD
    macd_val = macd_series[-1]

    # Linha de sinal (EMA do MACD)
    signal_val = _ema(macd_series, signal)
    if signal_val is None:
        return None

    # Histograma atual
    hist = macd_val - signal_val

    # Delta do histograma (comparação com o ponto anterior)
    hist_delta = None
    if len(macd_series) >= signal + 1:
        prev_macd_series = macd_series[:-1]
        prev_signal = _ema(prev_macd_series, signal)
        if prev_signal is not None:
            prev_hist = prev_macd_series[-1] - prev_signal
            hist_delta = hist - prev_hist

    return {
        "macd": macd_val,
        "signal": signal_val,
        "hist": hist,
        "hist_delta": hist_delta,
    }
