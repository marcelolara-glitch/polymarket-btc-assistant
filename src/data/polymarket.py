"""
Módulo de integração com a API da Polymarket (Gamma API + CLOB API).
Responsável por buscar mercados ativos, preços e livros de ordens.
"""

import time
import requests
from datetime import datetime, timezone
from typing import Optional
from src.config import CONFIG
from src.utils.logger import get_logger

logger = get_logger(__name__)

GAMMA_BASE_URL = CONFIG["gamma_base_url"]
CLOB_BASE_URL = CONFIG["clob_base_url"]


def _to_number(x) -> Optional[float]:
    try:
        n = float(x)
        return n if (n == n) else None
    except (TypeError, ValueError):
        return None


def fetch_market_by_slug(slug: str) -> Optional[dict]:
    url = f"{GAMMA_BASE_URL}/markets"
    t0 = time.time()
    resp = requests.get(url, params={"slug": slug}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    result = (data[0] if data else None) if isinstance(data, list) else (data or None)
    logger.debug("[Polymarket] fetch_market_by_slug(%s): %.2fs | encontrado=%s",
                 slug, time.time() - t0, result is not None)
    return result


def fetch_live_events_by_series_id(
    series_id: str,
    limit: int = 25,
    closed: bool = False,
    order: str = "endDate",
    ascending: bool = True,
) -> list:
    """
    Busca eventos de uma série na Gamma API.

    Args:
        series_id: ID da série (ex: "10192" para BTC 15m).
        limit: Número máximo de eventos a retornar.
        closed: Se True, busca eventos fechados/resolvidos. Se False, busca ativos.
        order: Campo de ordenação (padrão: "endDate").
        ascending: Direção da ordenação. False = mais recentes primeiro.
    """
    url = f"{GAMMA_BASE_URL}/events"
    if closed:
        params = {
            "series_id": str(series_id),
            "closed": "true",
            "limit": str(limit),
            "order": order,
            "ascending": "false" if not ascending else "true",
        }
    else:
        params = {
            "series_id": str(series_id),
            "active": "true",
            "closed": "false",
            "limit": str(limit),
        }
    t0 = time.time()
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    result = data if isinstance(data, list) else []
    logger.debug("[Polymarket] fetch_live_events series_id=%s closed=%s: %.2fs | %d eventos",
                 series_id, closed, time.time() - t0, len(result))
    return result


def fetch_market_by_id(market_id: str) -> Optional[dict]:
    """
    Busca um mercado diretamente pelo seu ID numérico na Gamma API.
    Retorna o dict do mercado ou None se não encontrado.
    """
    url = f"{GAMMA_BASE_URL}/markets/{market_id}"
    t0 = time.time()
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        logger.debug("[Polymarket] fetch_market_by_id(%s): %.2fs | encontrado=%s",
                     market_id, time.time() - t0, bool(data))
        return data if isinstance(data, dict) else None
    except Exception as e:
        logger.debug("[Polymarket] fetch_market_by_id(%s) erro: %s", market_id, e)
        return None


def flatten_event_markets(events: list) -> list:
    markets = []
    for event in (events or []):
        for market in (event.get("markets") or []):
            markets.append(market)
    logger.debug("[Polymarket] flatten_event_markets: %d mercados extraídos de %d eventos",
                 len(markets), len(events or []))
    return markets


def pick_latest_live_market(markets: list, now_ms: Optional[int] = None) -> Optional[dict]:
    if now_ms is None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    def safe_time_ms(x) -> Optional[int]:
        if not x:
            return None
        try:
            return int(datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp() * 1000)
        except Exception:
            return None

    enriched = []
    for m in (markets or []):
        end_ms = safe_time_ms(m.get("endDate"))
        start_ms = safe_time_ms(m.get("eventStartTime") or m.get("startTime") or m.get("startDate"))
        if end_ms is not None:
            enriched.append({"m": m, "end_ms": end_ms, "start_ms": start_ms})

    live = sorted(
        [x for x in enriched if (x["start_ms"] is None or x["start_ms"] <= now_ms) and now_ms < x["end_ms"]],
        key=lambda x: x["end_ms"]
    )
    if live:
        selected = live[0]["m"]
        mins_left = (live[0]["end_ms"] - now_ms) / 60000
        logger.debug("[Polymarket] Mercado ativo selecionado: '%s' | %.1f min restantes",
                     selected.get("question", "?")[:60], mins_left)
        return selected

    upcoming = sorted(
        [x for x in enriched if now_ms < x["end_ms"]],
        key=lambda x: x["end_ms"]
    )
    if upcoming:
        selected = upcoming[0]["m"]
        logger.debug("[Polymarket] Nenhum mercado ativo — próximo: '%s'",
                     selected.get("question", "?")[:60])
        return selected

    logger.warning("[Polymarket] Nenhum mercado ativo ou próximo encontrado entre %d candidatos", len(markets))
    return None


def fetch_clob_price(token_id: str, side: str = "buy") -> Optional[float]:
    """
    Busca o best ask do order book CLOB para um token.

    A Polymarket exibe exatamente o BEST ASK nos botões "Buy Up" / "Buy Down".
    Por exemplo: "Buy Up 46¢" = best ask do token UP = 0.46.

    Estratégia (em ordem de prioridade):
    1. Best ask do /book (mais fiel à UI da Polymarket)
    2. /midpoint como fallback se o order book estiver vazio
    3. /price como último recurso
    """
    t0 = time.time()

    # Prioridade 1: best ask do order book
    try:
        url_book = f"{CLOB_BASE_URL}/book"
        resp_book = requests.get(url_book, params={"token_id": token_id}, timeout=8)
        resp_book.raise_for_status()
        book = resp_book.json()
        asks = book.get("asks") or []
        if asks:
            # best ask = menor preço nos asks
            best_ask = min((_to_number(a.get("price")) for a in asks if _to_number(a.get("price")) is not None), default=None)
            if best_ask is not None and 0.01 <= best_ask <= 0.99:
                logger.debug("[Polymarket CLOB] best_ask token=%s...%s: %.4f (%.2fs)",
                             token_id[:8], token_id[-4:], best_ask, time.time() - t0)
                return best_ask
    except Exception as e:
        logger.debug("[Polymarket CLOB] book falhou token=%s...%s: %s", token_id[:8], token_id[-4:], e)

    # Prioridade 2: midpoint
    try:
        url_mid = f"{CLOB_BASE_URL}/midpoint"
        resp_mid = requests.get(url_mid, params={"token_id": token_id}, timeout=8)
        resp_mid.raise_for_status()
        mid = _to_number(resp_mid.json().get("mid"))
        if mid is not None and 0.01 <= mid <= 0.99:
            logger.debug("[Polymarket CLOB] midpoint (fallback) token=%s...%s: %.4f (%.2fs)",
                         token_id[:8], token_id[-4:], mid, time.time() - t0)
            return mid
    except Exception as e:
        logger.debug("[Polymarket CLOB] midpoint falhou token=%s...%s: %s", token_id[:8], token_id[-4:], e)

    # Prioridade 3: /price como último recurso
    try:
        url_price = f"{CLOB_BASE_URL}/price"
        resp = requests.get(url_price, params={"token_id": token_id, "side": side}, timeout=8)
        resp.raise_for_status()
        price = _to_number(resp.json().get("price"))
        logger.debug("[Polymarket CLOB] price (fallback) token=%s...%s side=%s: %.4f (%.2fs)",
                     token_id[:8], token_id[-4:], side, price or 0, time.time() - t0)
        return price
    except Exception as e:
        logger.debug("[Polymarket CLOB] price falhou token=%s...%s: %s", token_id[:8], token_id[-4:], e)
        return None


def fetch_order_book(token_id: str) -> dict:
    url = f"{CLOB_BASE_URL}/book"
    t0 = time.time()
    resp = requests.get(url, params={"token_id": token_id}, timeout=10)
    resp.raise_for_status()
    book = resp.json()
    bids = len(book.get("bids") or [])
    asks = len(book.get("asks") or [])
    logger.debug("[Polymarket CLOB] order_book token=%s...%s: %d bids, %d asks (%.2fs)",
                 token_id[:8], token_id[-4:], bids, asks, time.time() - t0)
    return book


def summarize_order_book(book: dict, depth_levels: int = 5) -> dict:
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

    summary = {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": spread,
        "bid_liquidity": bid_liquidity,
        "ask_liquidity": ask_liquidity,
    }
    logger.debug("[Polymarket CLOB] order_book summary: bid=%.4f ask=%.4f spread=%.4f liq_bid=%.0f liq_ask=%.0f",
                 best_bid or 0, best_ask or 0, spread or 0, bid_liquidity, ask_liquidity)
    return summary
