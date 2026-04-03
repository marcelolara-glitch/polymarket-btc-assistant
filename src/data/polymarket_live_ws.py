"""
Stream de preços Chainlink BTC/USD via WebSocket da Polymarket.
Esta é a mesma fonte de preço exibida na interface da Polymarket.
Portado do original JavaScript para Python.
"""

import json
import threading
import time
import websocket
from datetime import datetime, timezone
from typing import Optional, Callable
from src.config import CONFIG


WS_URL = CONFIG["polymarket"]["live_data_ws_url"]
SUBSCRIBE_TOPIC = "crypto_prices_chainlink"


class PolymarketChainlinkStream:
    """
    Gerencia a conexão WebSocket com o feed de preços Chainlink da Polymarket.
    Filtra apenas o preço do BTC e reconecta automaticamente com backoff exponencial.
    """

    def __init__(self, ws_url: str = WS_URL, symbol_includes: str = "btc",
                 on_update: Optional[Callable] = None):
        self._ws_url = ws_url
        self._symbol_includes = symbol_includes.lower()
        self._on_update = on_update
        self._last_price: Optional[float] = None
        self._last_updated_at: Optional[datetime] = None
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def _on_open(self, ws):
        """Envia a mensagem de subscrição ao conectar."""
        subscribe_msg = json.dumps({
            "type": "subscribe",
            "channel": SUBSCRIBE_TOPIC,
        })
        ws.send(subscribe_msg)

    def _on_message(self, ws, message: str):
        """Processa as mensagens recebidas e extrai o preço do BTC."""
        try:
            data = json.loads(message)

            # Tenta diferentes formatos de payload
            payload = data.get("data") or data.get("payload") or data

            # Se for uma lista, itera sobre os itens
            items = payload if isinstance(payload, list) else [payload]

            for item in items:
                if not isinstance(item, dict):
                    continue

                # Verifica se é o símbolo BTC
                symbol = str(item.get("symbol") or item.get("asset") or item.get("pair") or "").lower()
                if self._symbol_includes not in symbol:
                    continue

                # Extrai o preço de diferentes campos possíveis
                price_raw = (
                    item.get("price")
                    or item.get("answer")
                    or item.get("current_price")
                    or item.get("value")
                )
                if price_raw is None:
                    continue

                price = float(price_raw)
                if price <= 0:
                    continue

                # Extrai o timestamp
                ts_raw = item.get("updatedAt") or item.get("updated_at") or item.get("timestamp")
                if ts_raw:
                    try:
                        updated_at = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                    except Exception:
                        updated_at = datetime.now(timezone.utc)
                else:
                    updated_at = datetime.now(timezone.utc)

                self._last_price = price
                self._last_updated_at = updated_at

                if self._on_update:
                    self._on_update({"price": price, "updated_at": updated_at})

        except Exception:
            pass

    def _run_loop(self):
        backoff = 1
        while self._running:
            try:
                ws = websocket.WebSocketApp(
                    self._ws_url,
                    on_open=self._on_open,
                    on_message=self._on_message,
                )
                ws.run_forever()
                backoff = 1
            except Exception:
                pass

            if self._running:
                time.sleep(min(backoff, 30))
                backoff = min(backoff * 2, 30)

    def get_last(self) -> Optional[dict]:
        """Retorna o último preço Chainlink recebido, ou None se ainda não houver dados."""
        if self._last_price is None:
            return None
        return {"price": self._last_price, "updated_at": self._last_updated_at}

    def close(self):
        """Encerra o stream WebSocket."""
        self._running = False


def start_polymarket_chainlink_stream(
    ws_url: str = WS_URL,
    symbol_includes: str = "btc",
    on_update: Optional[Callable] = None
) -> PolymarketChainlinkStream:
    """
    Inicia o stream de preços Chainlink da Polymarket em background.

    Args:
        ws_url: URL do WebSocket da Polymarket (padrão: configuração do .env).
        symbol_includes: Filtro de símbolo (padrão: 'btc').
        on_update: Callback opcional chamado a cada novo preço recebido.

    Returns:
        Instância do PolymarketChainlinkStream com método get_last().
    """
    return PolymarketChainlinkStream(ws_url=ws_url, symbol_includes=symbol_includes, on_update=on_update)
