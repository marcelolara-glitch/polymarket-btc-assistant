"""
Stream de preços em tempo real via WebSocket da Binance.
Mantém a última cotação do BTC atualizada continuamente em background.
Portado do original JavaScript para Python.
"""

import json
import threading
import time
import websocket
from datetime import datetime, timezone
from typing import Optional, Callable
from src.config import CONFIG


SYMBOL = CONFIG["symbol"].lower()
WS_URL = f"wss://stream.binance.com:9443/ws/{SYMBOL}@trade"


class BinanceTradeStream:
    """
    Gerencia uma conexão WebSocket com o stream de trades da Binance.
    Reconecta automaticamente em caso de falha com backoff exponencial.
    """

    def __init__(self, on_update: Optional[Callable] = None):
        self._last_price: Optional[float] = None
        self._last_updated_at: Optional[datetime] = None
        self._on_update = on_update
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def _on_message(self, ws, message: str):
        try:
            data = json.loads(message)
            price = float(data.get("p", 0))
            if price > 0:
                self._last_price = price
                self._last_updated_at = datetime.now(timezone.utc)
                if self._on_update:
                    self._on_update({"price": price, "updated_at": self._last_updated_at})
        except Exception:
            pass

    def _run_loop(self):
        backoff = 1
        while self._running:
            try:
                ws = websocket.WebSocketApp(
                    WS_URL,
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
        """Retorna o último tick recebido, ou None se ainda não houver dados."""
        if self._last_price is None:
            return None
        return {"price": self._last_price, "updated_at": self._last_updated_at}

    def close(self):
        """Encerra o stream WebSocket."""
        self._running = False


def start_binance_trade_stream(on_update: Optional[Callable] = None) -> BinanceTradeStream:
    """
    Inicia o stream de trades da Binance em background.

    Args:
        on_update: Callback opcional chamado a cada novo tick de preço.

    Returns:
        Instância do BinanceTradeStream com método get_last() para consultar o preço atual.
    """
    return BinanceTradeStream(on_update=on_update)
