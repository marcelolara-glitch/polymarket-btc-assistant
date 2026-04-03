"""
Módulo de integração com a API da Polymarket (Gamma API + CLOB API).
Responsável por buscar mercados ativos, preços e livros de ordens.
Portado do original JavaScript para Python.
"""

import requests
from datetime import datetime, timezone
from typing import Optional
from src.config import CONFIG


GAMMA_BASE_URL = CONFIG["gamma_base_url"]
CLOB_BASE_URL = CONFIG["clob_base_url"]


def _to_number(x) -> Optional[float]:
    """Converte um valor para float, retornando None se inválido."""
    try:
        n = float(x)
        return n if (n == n) else None  # Verifica NaN
    except (TypeError, ValueError):
        return None


def fetch_market_by_slug(slug: str) -> Optional[dict]:
    """
    Busca um mercado específico pelo seu slug na Gamma API.

    Args:
        slug: Identificador único do mercado na Polymarket.

    Returns:
        Dicionário com os dados do mercado, ou None se não encontrado.
    """
    url = f"{GAMMA_BASE_URL}/markets"
    resp = requests.get(url, params={"slug": slug}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list):
        return data[0] if data else None
    return data or None


def fetch_live_events_by_series_id(series_id: str, limit: int = 25) -> list:
    """
    Busca eventos ativos de uma série específica na Gamma API.

    Args:
        series_id: ID da série de mercados (ex: '10192' para BTC 15m).
        limit: Número máximo de eventos a retornar.

    Returns:
        Lista de eventos ativos.
    """
    url = f"{GAMMA_BASE_URL}/events"
    params = {
        "series_id": str(series_id),
        "active": "true",
        "closed": "false",
        "limit": str(limit),
    }
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else []


def flatten_event_markets(events: list) -> list:
    """
    Extrai todos os mercados de uma lista de eventos.

    Args:
        events: Lista de eventos retornados pela Gamma API.

    Returns:
        Lista plana de todos os mercados contidos nos eventos.
    """
    markets = []
    for event in (events or []):
        for market in (event.get("markets") or []):
            markets.append(market)
    return markets


def pick_latest_live_market(markets: list, now_ms: Optional[int] = None) -> Optional[dict]:
    """
    Seleciona o mercado mais recente que está ativo no momento.
    Prefere mercados que já iniciaram e ainda não fecharam.
    Como fallback, retorna o próximo mercado a iniciar.

    Args:
        markets: Lista de mercados.
        now_ms: Timestamp atual em milissegundos (padrão: agora).

    Returns:
        Dicionário do mercado selecionado, ou None se nenhum encontrado.
    """
    if now_ms is None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    def safe_time_ms(x) -> Optional[int]:
        if not x:
            return None
        try:
            t = int(datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp() * 1000)
            return t
        except Exception:
            return None

    enriched = []
    for m in (markets or []):
        end_ms = safe_time_ms(m.get("endDate"))
        start_ms = safe_time_ms(m.get("eventStartTime") or m.get("startTime") or m.get("startDate"))
        if end_ms is not None:
            enriched.append({"m": m, "end_ms": end_ms, "start_ms": start_ms})

    # Mercados ativos agora (já iniciaram e ainda não fecharam)
    live = sorted(
        [x for x in enriched if (x["start_ms"] is None or x["start_ms"] <= now_ms) and now_ms < x["end_ms"]],
        key=lambda x: x["end_ms"]
    )
    if live:
        return live[0]["m"]

    # Próximos mercados (ainda não fecharam)
    upcoming = sorted(
        [x for x in enriched if now_ms < x["end_ms"]],
        key=lambda x: x["end_ms"]
    )
    return upcoming[0]["m"] if upcoming else None


def fetch_clob_price(token_id: str, side: str = "buy") -> Optional[float]:
    """
    Busca o preço de compra ou venda de um token no CLOB da Polymarket.

    Args:
        token_id: ID do token do outcome (UP ou DOWN).
        side: 'buy' ou 'sell'.

    Returns:
        Preço em centavos (0 a 100), ou None se indisponível.
    """
    url = f"{CLOB_BASE_URL}/price"
    resp = requests.get(url, params={"token_id": token_id, "side": side}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    return _to_number(data.get("price"))


def fetch_order_book(token_id: str) -> dict:
    """
    Busca o livro de ordens completo de um token no CLOB da Polymarket.

    Args:
        token_id: ID do token do outcome.

    Returns:
        Dicionário com 'bids' e 'asks'.
    """
    url = f"{CLOB_BASE_URL}/book"
    resp = requests.get(url, params={"token_id": token_id}, timeout=10)
    resp.raise_for_status()
    return resp.json()


def summarize_order_book(book: dict, depth_levels: int = 5) -> dict:
    """
    Resume o livro de ordens, extraindo as melhores ofertas e liquidez superficial.

    Args:
        book: Livro de ordens com 'bids' e 'asks'.
        depth_levels: Número de níveis de profundidade para calcular liquidez.

    Returns:
        Dicionário com 'best_bid', 'best_ask', 'spread', 'bid_liquidity' e 'ask_liquidity'.
    """
    bids = book.get("bids") or []
    asks = book.get("asks") or []

    best_bid = None
    for lvl in bids:
        p = _to_number(lvl.get("price"))
        if p is not None:
            best_bid = max(best_bid, p) if best_bid is not None else p

    best_ask = None
    for lvl in asks:
        p = _to_number(lvl.get("price"))
        if p is not None:
            best_ask = min(best_ask, p) if best_ask is not None else p

    spread = (best_ask - best_bid) if (best_bid is not None and best_ask is not None) else None

    bid_liquidity = sum((_to_number(x.get("size")) or 0) for x in bids[:depth_levels])
    ask_liquidity = sum((_to_number(x.get("size")) or 0) for x in asks[:depth_levels])

    return {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": spread,
        "bid_liquidity": bid_liquidity,
        "ask_liquidity": ask_liquidity,
    }
