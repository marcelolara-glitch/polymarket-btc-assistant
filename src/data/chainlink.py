"""
Módulo de fallback para preço BTC/USD via Chainlink on-chain na rede Polygon.
Utilizado quando o WebSocket da Polymarket não está disponível.
Portado do original JavaScript para Python.
"""

import json
import time
import requests
from datetime import datetime, timezone
from typing import Optional
from src.config import CONFIG
from src.utils.logger import get_logger

logger = get_logger(__name__)


# Endereço do agregador Chainlink BTC/USD na Polygon
AGGREGATOR = CONFIG["chainlink"]["btc_usd_aggregator"]

# Lista de RPCs Polygon disponíveis (com fallback)
# Os RPCs são definidos no config.py com fallback para os confirmados funcionais
_rpc_urls = (
    CONFIG["chainlink"]["polygon_rpc_urls"]
    or [CONFIG["chainlink"]["polygon_rpc_url"]]
    or [
        "https://1rpc.io/matic",
        "https://polygon-bor-rpc.publicnode.com",
        "https://polygon.drpc.org",
        "https://rpc.ankr.com/polygon",
    ]
)

# Cache de estado interno
_preferred_rpc: Optional[str] = None
_cached_decimals: Optional[int] = None
_last_fetch_ts: float = 0
MIN_FETCH_INTERVAL_S = 2.0  # Throttle mínimo entre chamadas

# Seletores de função ABI (keccak256 dos primeiros 4 bytes)
LATEST_ROUND_DATA_SELECTOR = "0xfeaf968c"  # latestRoundData()
DECIMALS_SELECTOR = "0x313ce567"           # decimals()


def _eth_call(rpc_url: str, to: str, data: str, timeout: float = 3.0) -> Optional[str]:
    """
    Executa uma chamada eth_call via JSON-RPC no nó Polygon.

    Args:
        rpc_url: URL do nó RPC.
        to: Endereço do contrato.
        data: Dados da chamada (seletor + parâmetros codificados).
        timeout: Timeout em segundos.

    Returns:
        Resultado da chamada em hexadecimal, ou None em caso de erro.
    """
    payload = {
        "jsonrpc": "2.0",
        "method": "eth_call",
        "params": [{"to": to, "data": data}, "latest"],
        "id": 1,
    }
    try:
        resp = requests.post(rpc_url, json=payload, timeout=timeout)
        resp.raise_for_status()
        result = resp.json()
        return result.get("result")
    except Exception as e:
        logger.debug("[Chainlink] eth_call falhou em %s: %s", rpc_url, e)
        return None


def _fetch_decimals(rpc_url: str) -> Optional[int]:
    """Busca o número de casas decimais do agregador Chainlink."""
    result = _eth_call(rpc_url, AGGREGATOR, DECIMALS_SELECTOR)
    if not result or result == "0x":
        return None
    try:
        return int(result, 16)
    except Exception:
        return None


def _fetch_latest_round_data(rpc_url: str, decimals: int) -> Optional[dict]:
    """
    Busca o dado mais recente do agregador Chainlink (latestRoundData).

    Retorna o preço e o timestamp da última atualização.
    """
    result = _eth_call(rpc_url, AGGREGATOR, LATEST_ROUND_DATA_SELECTOR)
    if not result or result == "0x":
        return None

    try:
        # latestRoundData retorna: (roundId, answer, startedAt, updatedAt, answeredInRound)
        # Cada valor ocupa 32 bytes (64 caracteres hex)
        raw = result[2:]  # Remove o prefixo '0x'
        if len(raw) < 5 * 64:
            return None

        # answer é o segundo valor (índice 1)
        answer_hex = raw[64:128]
        answer_int = int(answer_hex, 16)

        # Trata números negativos (int256 com complemento de dois)
        if answer_int >= 2**255:
            answer_int -= 2**256

        price = answer_int / (10 ** decimals)

        # updatedAt é o quarto valor (índice 3)
        updated_at_hex = raw[192:256]
        updated_at_ts = int(updated_at_hex, 16)
        updated_at = datetime.fromtimestamp(updated_at_ts, tz=timezone.utc)

        return {"price": price, "updated_at": updated_at}
    except Exception:
        return None


def fetch_chainlink_btc_usd() -> Optional[dict]:
    """
    Busca o preço BTC/USD do agregador Chainlink na rede Polygon.
    Implementa throttle, cache de RPC preferido e rotação de endpoints.

    Returns:
        Dicionário com 'price' (float), 'updated_at' (datetime) e 'source' (str),
        ou None se todos os RPCs falharem.
    """
    global _preferred_rpc, _cached_decimals, _last_fetch_ts

    # Throttle: evita chamadas muito frequentes
    now = time.time()
    if now - _last_fetch_ts < MIN_FETCH_INTERVAL_S:
        return None
    _last_fetch_ts = now

    # Monta a lista de RPCs, priorizando o preferido
    rpc_list = list(_rpc_urls)
    if _preferred_rpc and _preferred_rpc in rpc_list:
        rpc_list.remove(_preferred_rpc)
        rpc_list.insert(0, _preferred_rpc)

    for rpc_url in rpc_list:
        # Busca decimais se ainda não estiver em cache
        if _cached_decimals is None:
            decimals = _fetch_decimals(rpc_url)
            if decimals is None:
                logger.debug("[Chainlink] Falha ao buscar decimals em %s", rpc_url)
                continue
            _cached_decimals = decimals
            logger.debug("[Chainlink] Decimals=%d via %s", decimals, rpc_url)

        t0 = time.time()
        result = _fetch_latest_round_data(rpc_url, _cached_decimals)
        if result is not None:
            _preferred_rpc = rpc_url
            age_s = (datetime.now(timezone.utc) - result["updated_at"]).total_seconds()
            logger.debug("[Chainlink] BTC/USD=$%.2f | atualizado há %.0fs | RPC=%s (%.2fs)",
                         result["price"], age_s, rpc_url.split("/")[2], time.time() - t0)
            return {
                "price": result["price"],
                "updated_at": result["updated_at"],
                "source": "chainlink_http",
            }
        logger.debug("[Chainlink] RPC %s não retornou dados", rpc_url)

    logger.warning("[Chainlink] Todos os RPCs falharam (%d tentativas)", len(rpc_list))
    return None
