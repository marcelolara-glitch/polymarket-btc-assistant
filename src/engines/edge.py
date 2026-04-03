"""
Motor de cálculo de edge (vantagem) e tomada de decisão de entrada.
Compara a probabilidade do modelo com os preços de mercado da Polymarket
para identificar oportunidades com vantagem estatística.
Portado do original JavaScript para Python.
"""

from typing import Optional


def _clamp(value: float, min_val: float, max_val: float) -> float:
    """Limita um valor entre min_val e max_val."""
    return max(min_val, min(max_val, value))


def compute_edge(
    model_up: Optional[float],
    model_down: Optional[float],
    market_yes: Optional[float],
    market_no: Optional[float]
) -> dict:
    """
    Calcula o edge (vantagem) comparando a probabilidade do modelo
    com os preços implícitos do mercado da Polymarket.

    Um edge positivo em 'up' significa que o modelo acredita que a probabilidade
    de subida é maior do que o mercado está precificando (oportunidade de compra).

    Args:
        model_up: Probabilidade de subida estimada pelo modelo (0 a 1).
        model_down: Probabilidade de descida estimada pelo modelo (0 a 1).
        market_yes: Preço de compra do token UP na Polymarket (em centavos, 0 a 100).
        market_no: Preço de compra do token DOWN na Polymarket (em centavos, 0 a 100).

    Returns:
        Dicionário com 'market_up', 'market_down', 'edge_up' e 'edge_down'.
    """
    if market_yes is None or market_no is None:
        return {
            "market_up": None,
            "market_down": None,
            "edge_up": None,
            "edge_down": None,
        }

    total = market_yes + market_no
    if total <= 0:
        return {
            "market_up": None,
            "market_down": None,
            "edge_up": None,
            "edge_down": None,
        }

    market_up = market_yes / total
    market_down = market_no / total

    edge_up = (model_up - market_up) if model_up is not None else None
    edge_down = (model_down - market_down) if model_down is not None else None

    return {
        "market_up": _clamp(market_up, 0.0, 1.0),
        "market_down": _clamp(market_down, 0.0, 1.0),
        "edge_up": edge_up,
        "edge_down": edge_down,
    }


def decide(
    remaining_minutes: Optional[float],
    edge_up: Optional[float],
    edge_down: Optional[float],
    model_up: Optional[float] = None,
    model_down: Optional[float] = None
) -> dict:
    """
    Toma a decisão de entrar ou não em uma aposta com base no edge e no tempo restante.

    A lógica de decisão considera a fase do mercado:
        - EARLY (>10 min restantes): threshold de edge menor, aceita entradas com menor vantagem.
        - MID (5-10 min restantes): threshold intermediário.
        - LATE (<5 min restantes): threshold alto, exige vantagem significativa para entrar.

    Args:
        remaining_minutes: Minutos restantes até o fechamento do mercado.
        edge_up: Edge calculado para o lado UP.
        edge_down: Edge calculado para o lado DOWN.
        model_up: Probabilidade de subida do modelo.
        model_down: Probabilidade de descida do modelo.

    Returns:
        Dicionário com 'action' ('ENTER' ou 'NO_TRADE'), 'side', 'phase',
        'strength' (se ENTER) e 'reason' (se NO_TRADE).
    """
    # Determina a fase do mercado com base no tempo restante
    if remaining_minutes is None or remaining_minutes > 10:
        phase = "EARLY"
    elif remaining_minutes > 5:
        phase = "MID"
    else:
        phase = "LATE"

    # Thresholds de edge mínimo por fase
    threshold_map = {"EARLY": 0.05, "MID": 0.10, "LATE": 0.20}
    threshold = threshold_map[phase]

    # Probabilidade mínima do modelo por fase
    min_prob_map = {"EARLY": 0.55, "MID": 0.60, "LATE": 0.65}
    min_prob = min_prob_map[phase]

    if edge_up is None or edge_down is None:
        return {"action": "NO_TRADE", "side": None, "phase": phase, "reason": "missing_market_data"}

    # Determina o melhor lado
    best_side = "UP" if edge_up > edge_down else "DOWN"
    best_edge = edge_up if best_side == "UP" else edge_down
    best_model = model_up if best_side == "UP" else model_down

    if best_edge < threshold:
        return {
            "action": "NO_TRADE",
            "side": None,
            "phase": phase,
            "reason": f"edge_below_{threshold}",
        }

    if best_model is not None and best_model < min_prob:
        return {
            "action": "NO_TRADE",
            "side": None,
            "phase": phase,
            "reason": f"prob_below_{min_prob}",
        }

    # Classifica a força do edge
    if best_edge >= 0.20:
        strength = "STRONG"
    elif best_edge >= 0.10:
        strength = "GOOD"
    else:
        strength = "OPTIONAL"

    return {
        "action": "ENTER",
        "side": best_side,
        "phase": phase,
        "strength": strength,
        "edge": best_edge,
    }
