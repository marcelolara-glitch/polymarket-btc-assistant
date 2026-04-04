"""
Sistema centralizado de logging para o Polymarket BTC 15m Assistant.

Arquitetura de dois níveis:
  - INFO  → eventos normais de sistema (conexões, ciclos, ordens)
  - DEBUG → cálculos detalhados (indicadores, probabilidade, edge, decisão)

Uso:
    from src.utils.logger import get_logger
    logger = get_logger(__name__)
    logger.info("Mensagem informativa")
    logger.debug("Valor calculado: %s", valor)
"""

import logging
import os
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

# ─── Configuração de Caminhos ────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)

LOG_FILE = LOGS_DIR / "app.log"
DECISION_LOG_FILE = LOGS_DIR / "decisions.log"

# ─── Nível Global (pode ser sobrescrito por variável de ambiente) ─────────────
_LOG_LEVEL_STR = os.environ.get("LOG_LEVEL", "DEBUG").upper()
_LOG_LEVEL = getattr(logging, _LOG_LEVEL_STR, logging.DEBUG)

# ─── Formatadores ────────────────────────────────────────────────────────────
_FMT_FULL = logging.Formatter(
    fmt="[%(asctime)s UTC] [%(levelname)-7s] [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
_FMT_CONSOLE = logging.Formatter(
    fmt="%(asctime)s [%(levelname)-7s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

# ─── Handlers ────────────────────────────────────────────────────────────────
def _make_file_handler(path: Path, level: int = logging.DEBUG) -> TimedRotatingFileHandler:
    """Cria handler com rotação diária e retenção de 7 dias."""
    handler = TimedRotatingFileHandler(
        filename=str(path),
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8",
        utc=True,
    )
    handler.setLevel(level)
    handler.setFormatter(_FMT_FULL)
    return handler


def _make_console_handler(level: int = logging.INFO) -> logging.StreamHandler:
    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(_FMT_CONSOLE)
    return handler


# ─── Buffer em memória para o dashboard web ──────────────────────────────────
class MemoryBufferHandler(logging.Handler):
    """Mantém as últimas N linhas de log em memória para o endpoint /api/logs."""

    def __init__(self, capacity: int = 500):
        super().__init__()
        self.capacity = capacity
        self._records: list[dict] = []
        self.setFormatter(_FMT_FULL)

    def emit(self, record: logging.LogRecord) -> None:
        from datetime import datetime, timezone
        entry = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "level": record.levelname,
            "module": record.name,
            "msg": record.getMessage(),
        }
        self._records.append(entry)
        if len(self._records) > self.capacity:
            self._records.pop(0)

    def get_recent(self, n: int = 100) -> list[dict]:
        return self._records[-n:]


# ─── Instância global do buffer (acessível pelo servidor web) ─────────────────
memory_handler = MemoryBufferHandler(capacity=500)
memory_handler.setLevel(logging.DEBUG)


# ─── Inicialização do Root Logger ────────────────────────────────────────────
def _setup_root_logger() -> None:
    root = logging.getLogger("polymarket")
    if root.handlers:
        return  # já configurado

    root.setLevel(_LOG_LEVEL)

    # Arquivo principal: INFO+ (app.log)
    root.addHandler(_make_file_handler(LOG_FILE, level=logging.INFO))

    # Arquivo de decisões: DEBUG+ (decisions.log) — cálculos detalhados
    root.addHandler(_make_file_handler(DECISION_LOG_FILE, level=logging.DEBUG))

    # Console: INFO+ (visível no terminal do servidor)
    root.addHandler(_make_console_handler(level=logging.INFO))

    # Buffer em memória: DEBUG+ (para o dashboard web)
    root.addHandler(memory_handler)

    root.propagate = False


_setup_root_logger()


# ─── API Pública ──────────────────────────────────────────────────────────────
def get_memory_buffer(n: int = 500) -> list[dict]:
    """Retorna as últimas N entradas do buffer de memória para o endpoint /api/logs."""
    return memory_handler.get_recent(n)


def get_logger(name: str) -> logging.Logger:
    """
    Retorna um logger filho do namespace 'polymarket'.
    
    Uso padrão:
        logger = get_logger(__name__)
    
    Isso garante que todos os logs do projeto sejam roteados
    pelos handlers centralizados acima.
    """
    # Normaliza o nome para o namespace do projeto
    if not name.startswith("polymarket"):
        # Extrai apenas o módulo relativo (ex: src.engines.edge → polymarket.src.engines.edge)
        name = f"polymarket.{name.lstrip('.')}"
    return logging.getLogger(name)
