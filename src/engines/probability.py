"""
Motor de scoring direcional (LONG/SHORT) e ajuste temporal.
Calcula a probabilidade de subida/descida do BTC com base nos indicadores técnicos.
Portado do original JavaScript para Python.
"""

from typing import Optional


def _clamp(value: float, min_val: float, max_val: float) -> float:
    """Limita um valor entre min_val e max_val."""
    return max(min_val, min(max_val, value))


def score_direction(inputs: dict) -> dict:
    """
    Calcula o score direcional (LONG/SHORT) com base nos indicadores técnicos.

    Cada indicador contribui com pontos para 'up' (LONG) ou 'down' (SHORT).
    O resultado é normalizado como uma probabilidade entre 0 e 1.

    Args:
        inputs: Dicionário com os seguintes campos:
            - price (float): Preço atual do BTC
            - vwap (float): VWAP atual
            - vwap_slope (float): Inclinação do VWAP
            - rsi (float): Valor atual do RSI
            - rsi_slope (float): Inclinação do RSI
            - macd (dict): Resultado do MACD com 'hist', 'hist_delta', 'macd'
            - heiken_color (str): Cor do último candle Heiken Ashi ('green' ou 'red')
            - heiken_count (int): Número de candles consecutivos da mesma cor
            - failed_vwap_reclaim (bool): True se houve falha de recuperação do VWAP

    Returns:
        Dicionário com 'up_score', 'down_score' e 'raw_up' (probabilidade bruta de subida).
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

    # Preço vs VWAP: acima do VWAP é bullish, abaixo é bearish
    if price is not None and vwap is not None:
        if price > vwap:
            up += 2
        if price < vwap:
            down += 2

    # Inclinação do VWAP: subindo é bullish, descendo é bearish
    if vwap_slope is not None:
        if vwap_slope > 0:
            up += 2
        if vwap_slope < 0:
            down += 2

    # RSI com inclinação: RSI alto e subindo é bullish, RSI baixo e caindo é bearish
    if rsi is not None and rsi_slope is not None:
        if rsi > 55 and rsi_slope > 0:
            up += 2
        if rsi < 45 and rsi_slope < 0:
            down += 2

    # MACD: histograma expandindo positivo é bullish, negativo é bearish
    if macd is not None:
        hist = macd.get("hist")
        hist_delta = macd.get("hist_delta")
        macd_val = macd.get("macd")

        if hist is not None and hist_delta is not None:
            expanding_green = hist > 0 and hist_delta > 0
            expanding_red = hist < 0 and hist_delta < 0
            if expanding_green:
                up += 2
            if expanding_red:
                down += 2

        if macd_val is not None:
            if macd_val > 0:
                up += 1
            if macd_val < 0:
                down += 1

    # Heiken Ashi: sequência de candles verdes é bullish, vermelhos é bearish
    if heiken_color:
        if heiken_color == "green" and heiken_count >= 2:
            up += 1
        if heiken_color == "red" and heiken_count >= 2:
            down += 1

    # Falha de recuperação do VWAP: forte sinal bearish
    if failed_vwap_reclaim:
        down += 3

    raw_up = up / (up + down)
    return {"up_score": up, "down_score": down, "raw_up": raw_up}


def apply_time_awareness(raw_up: float, remaining_minutes: Optional[float], window_minutes: int) -> dict:
    """
    Ajusta a probabilidade de subida com base no tempo restante do mercado.
    Quanto menos tempo resta, mais o modelo converge para 50/50 (incerteza máxima).

    Args:
        raw_up: Probabilidade bruta de subida (entre 0 e 1).
        remaining_minutes: Minutos restantes até o fechamento do mercado.
        window_minutes: Duração total da janela do mercado em minutos.

    Returns:
        Dicionário com 'time_decay', 'adjusted_up' e 'adjusted_down'.
    """
    if remaining_minutes is None or window_minutes == 0:
        time_decay = 1.0
    else:
        time_decay = _clamp(remaining_minutes / window_minutes, 0.0, 1.0)

    adjusted_up = _clamp(0.5 + (raw_up - 0.5) * time_decay, 0.0, 1.0)
    adjusted_down = 1.0 - adjusted_up

    return {
        "time_decay": time_decay,
        "adjusted_up": adjusted_up,
        "adjusted_down": adjusted_down,
    }
