"""
Motor de cálculo de edge (vantagem) e tomada de decisão de entrada.
Compara a probabilidade do modelo com os preços de mercado da Polymarket
para identificar oportunidades com vantagem estatística.
"""

from typing import Optional
from src.utils.logger import get_logger

logger = get_logger(__name__)


def _clamp(value: float, min_val: float, max_val: float) -> float:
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
    """
    if market_yes is None or market_no is None:
        logger.debug("[Edge] compute_edge: dados de mercado ausentes (yes=%s no=%s)", market_yes, market_no)
        return {"market_up": None, "market_down": None, "edge_up": None, "edge_down": None}

    total = market_yes + market_no
    if total <= 0:
        logger.debug("[Edge] compute_edge: total de preços inválido (yes=%.4f no=%.4f total=%.4f)",
                     market_yes, market_no, total)
        return {"market_up": None, "market_down": None, "edge_up": None, "edge_down": None}

    market_up = market_yes / total
    market_down = market_no / total

    edge_up = (model_up - market_up) if model_up is not None else None
    edge_down = (model_down - market_down) if model_down is not None else None

    logger.debug(
        "[Edge] Cálculo de Edge:\n"
        "  Polymarket: UP=%.4f (%.1f¢) DOWN=%.4f (%.1f¢) | total=%.4f\n"
        "  Modelo:     UP=%.4f (%.1f%%) DOWN=%.4f (%.1f%%)\n"
        "  Edge:       UP=%+.4f (%+.1f%%) DOWN=%+.4f (%+.1f%%)",
        market_up, market_yes,
        market_down, market_no,
        total,
        model_up or 0, (model_up or 0) * 100,
        model_down or 0, (model_down or 0) * 100,
        edge_up or 0, (edge_up or 0) * 100,
        edge_down or 0, (edge_down or 0) * 100,
    )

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
    """
    # ── Fase do mercado ───────────────────────────────────────────────────────
    if remaining_minutes is None or remaining_minutes > 10:
        phase = "EARLY"
    elif remaining_minutes > 5:
        phase = "MID"
    else:
        phase = "LATE"

    threshold_map = {"EARLY": 0.05, "MID": 0.10, "LATE": 0.20}
    min_prob_map  = {"EARLY": 0.55, "MID": 0.60, "LATE": 0.65}
    threshold = threshold_map[phase]
    min_prob  = min_prob_map[phase]

    logger.debug(
        "[Decisão] ─── TOMADA DE DECISÃO ───\n"
        "  Fase: %s | Tempo restante: %.1f min\n"
        "  Thresholds: edge_min=%.2f prob_min=%.2f\n"
        "  Edge disponível: UP=%+.4f DOWN=%+.4f\n"
        "  Prob modelo:     UP=%.4f DOWN=%.4f",
        phase,
        remaining_minutes if remaining_minutes is not None else -1,
        threshold, min_prob,
        edge_up or 0, edge_down or 0,
        model_up or 0, model_down or 0,
    )

    # ── Dados ausentes ────────────────────────────────────────────────────────
    if edge_up is None or edge_down is None:
        result = {"action": "NO_TRADE", "side": None, "phase": phase, "reason": "missing_market_data"}
        logger.info("[Decisão] NO_TRADE | Razão: dados de mercado ausentes")
        return result

    # ── Melhor lado ───────────────────────────────────────────────────────────
    best_side  = "UP" if edge_up > edge_down else "DOWN"
    best_edge  = edge_up if best_side == "UP" else edge_down
    best_model = model_up if best_side == "UP" else model_down

    # ── Verificação de edge mínimo ────────────────────────────────────────────
    if best_edge < threshold:
        result = {"action": "NO_TRADE", "side": None, "phase": phase, "reason": f"edge_below_{threshold}"}
        logger.info(
            "[Decisão] NO_TRADE | Melhor lado: %s | Edge=%.4f < threshold=%.4f (fase %s)",
            best_side, best_edge, threshold, phase
        )
        return result

    # ── Verificação de probabilidade mínima ───────────────────────────────────
    if best_model is not None and best_model < min_prob:
        result = {"action": "NO_TRADE", "side": None, "phase": phase, "reason": f"prob_below_{min_prob}"}
        logger.info(
            "[Decisão] NO_TRADE | Melhor lado: %s | Prob=%.4f < min_prob=%.4f (fase %s)",
            best_side, best_model, min_prob, phase
        )
        return result

    # ── ENTRAR ────────────────────────────────────────────────────────────────
    if best_edge >= 0.20:
        strength = "STRONG"
    elif best_edge >= 0.10:
        strength = "GOOD"
    else:
        strength = "OPTIONAL"

    result = {
        "action": "ENTER",
        "side": best_side,
        "phase": phase,
        "strength": strength,
        "edge": best_edge,
    }

    logger.info(
        "[Decisão] ✅ ENTER | Lado: %s | Edge=%+.4f (%+.1f%%) | Força: %s | Fase: %s | Prob modelo: %.1f%%",
        best_side, best_edge, best_edge * 100, strength, phase, (best_model or 0) * 100
    )

    return result
