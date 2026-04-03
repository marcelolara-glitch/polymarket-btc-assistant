"""
Motor de detecção de regime de mercado.
Classifica o mercado como TREND_UP, TREND_DOWN, RANGE ou CHOP
com base no preço, VWAP e volume.
Portado do original JavaScript para Python.
"""

from typing import Optional


def detect_regime(
    price: Optional[float],
    vwap: Optional[float],
    vwap_slope: Optional[float],
    vwap_cross_count: Optional[int],
    volume_recent: Optional[float],
    volume_avg: Optional[float]
) -> dict:
    """
    Detecta o regime atual do mercado com base em múltiplos fatores.

    Regimes possíveis:
        - TREND_UP: Mercado em tendência de alta.
        - TREND_DOWN: Mercado em tendência de baixa.
        - RANGE: Mercado lateral com volume adequado.
        - CHOP: Mercado caótico, sem direção clara.

    Args:
        price: Preço atual do BTC.
        vwap: Valor atual do VWAP.
        vwap_slope: Inclinação do VWAP.
        vwap_cross_count: Número de cruzamentos do preço com o VWAP nos últimos N períodos.
        volume_recent: Volume total nos últimos 20 candles.
        volume_avg: Volume médio de referência (últimos 120 candles / 6).

    Returns:
        Dicionário com 'regime' (str) e 'reason' (str explicando a classificação).
    """
    # Sem dados suficientes
    if price is None or vwap is None:
        return {"regime": "CHOP", "reason": "missing_price_or_vwap"}

    # Volume baixo indica mercado sem convicção
    low_volume = (
        volume_recent is not None
        and volume_avg is not None
        and volume_avg > 0
        and volume_recent < volume_avg * 0.7
    )

    # Muitos cruzamentos do VWAP indicam mercado caótico
    choppy = vwap_cross_count is not None and vwap_cross_count >= 4

    # Preço próximo ao VWAP (dentro de 0.05%)
    near_vwap = abs(price - vwap) / vwap < 0.0005 if vwap != 0 else True

    if low_volume and near_vwap:
        return {"regime": "CHOP", "reason": "low_volume_near_vwap"}

    if choppy:
        return {"regime": "CHOP", "reason": "frequent_vwap_crosses"}

    # Detecta tendência com base na posição do preço e inclinação do VWAP
    if price > vwap and vwap_slope is not None and vwap_slope > 0:
        return {"regime": "TREND_UP", "reason": "price_above_vwap_rising"}

    if price < vwap and vwap_slope is not None and vwap_slope < 0:
        return {"regime": "TREND_DOWN", "reason": "price_below_vwap_falling"}

    # Mercado lateral com alguma estrutura
    return {"regime": "RANGE", "reason": "no_clear_trend"}
