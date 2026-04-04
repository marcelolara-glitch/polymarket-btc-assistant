"""
Teste de Resolução Retroativa
==============================
Cria um banco de dados temporário com ordens simuladas baseadas nos
IDs reais de mercados BTC 15m fechados, e valida o script de resolução.
"""

import sys
import os
import time
import sqlite3
import tempfile
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("test_resolution")

# IDs de mercados BTC 15m reais já fechados (coletados da API)
# id=1839403 | endDate=2026-04-04T03:30:00Z | outcomePrices=["0", "1"] → DOWN ganhou
# id=1839332 | endDate=2026-04-04T03:15:00Z | outcomePrices=["1", "0"] → UP ganhou
# id=1839161 | endDate=2026-04-04T03:00:00Z | outcomePrices=["1", "0"] → UP ganhou
# id=1839112 | endDate=2026-04-04T02:45:00Z | outcomePrices=["0", "1"] → DOWN ganhou
TEST_ORDERS = [
    {
        "market_id": "1839403",
        "market_question": "Bitcoin Up or Down - April 3, 11:15PM-11:30PM ET",
        "market_end_ts": 1743734200,  # 2026-04-04T03:30:00Z (já fechado)
        "side": "DOWN",              # Apostou DOWN — DOWN ganhou → deve ser WIN
        "signal": "SHORT",
        "odd": 0.47,
        "odd_with_slip": 0.4724,
        "bet_amount": 20.0,
        "potential_win": 22.34,
        "phase": "MID",
        "confidence": 0.65,
        "edge": 0.12,
        "regime": "TREND_DOWN",
        "rsi": 42.5,
        "macd_direction": "down",
        "heiken_color": "red",
        "spot_price": 66875.0,
        "opened_ts": int(time.time()) - 7200,
    },
    {
        "market_id": "1839332",
        "market_question": "Bitcoin Up or Down - April 3, 11:00PM-11:15PM ET",
        "market_end_ts": 1743733300,  # 2026-04-04T03:15:00Z (já fechado)
        "side": "DOWN",              # Apostou DOWN — UP ganhou → deve ser LOSS
        "signal": "SHORT",
        "odd": 0.49,
        "odd_with_slip": 0.4925,
        "bet_amount": 20.0,
        "potential_win": 20.61,
        "phase": "MID",
        "confidence": 0.62,
        "edge": 0.08,
        "regime": "CHOP",
        "rsi": 48.0,
        "macd_direction": "down",
        "heiken_color": "red",
        "spot_price": 66827.0,
        "opened_ts": int(time.time()) - 8100,
    },
    {
        "market_id": "1839161",
        "market_question": "Bitcoin Up or Down - April 3, 10:45PM-11:00PM ET",
        "market_end_ts": 1743732400,  # 2026-04-04T03:00:00Z (já fechado)
        "side": "DOWN",              # Apostou DOWN — UP ganhou → deve ser LOSS
        "signal": "SHORT",
        "odd": 0.37,
        "odd_with_slip": 0.3719,
        "bet_amount": 20.0,
        "potential_win": 33.80,
        "phase": "EARLY",
        "confidence": 0.70,
        "edge": 0.15,
        "regime": "TREND_DOWN",
        "rsi": 38.0,
        "macd_direction": "down",
        "heiken_color": "red",
        "spot_price": 66848.0,
        "opened_ts": int(time.time()) - 9000,
    },
    {
        "market_id": "1839112",
        "market_question": "Bitcoin Up or Down - April 3, 10:30PM-10:45PM ET",
        "market_end_ts": 1743731500,  # 2026-04-04T02:45:00Z (já fechado)
        "side": "DOWN",              # Apostou DOWN — DOWN ganhou → deve ser WIN
        "signal": "SHORT",
        "odd": 0.53,
        "odd_with_slip": 0.5327,
        "bet_amount": 20.0,
        "potential_win": 17.54,
        "phase": "MID",
        "confidence": 0.68,
        "edge": 0.10,
        "regime": "TREND_DOWN",
        "rsi": 44.0,
        "macd_direction": "down",
        "heiken_color": "red",
        "spot_price": 66885.0,
        "opened_ts": int(time.time()) - 9900,
    },
]


def create_test_db(db_path: str):
    """Cria um banco de dados de teste com ordens simuladas."""
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS paper_bankroll (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          INTEGER NOT NULL,
            balance     REAL    NOT NULL,
            total_bets  INTEGER NOT NULL DEFAULT 0,
            wins        INTEGER NOT NULL DEFAULT 0,
            losses      INTEGER NOT NULL DEFAULT 0,
            note        TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS paper_orders (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id       TEXT    NOT NULL,
            market_question TEXT,
            market_end_ts   INTEGER,
            side            TEXT    NOT NULL,
            signal          TEXT    NOT NULL,
            odd             REAL    NOT NULL,
            odd_with_slip   REAL    NOT NULL,
            bet_amount      REAL    NOT NULL,
            potential_win   REAL    NOT NULL,
            phase           TEXT,
            confidence      REAL,
            edge            REAL,
            regime          TEXT,
            rsi             REAL,
            macd_direction  TEXT,
            heiken_color    TEXT,
            spot_price      REAL,
            opened_ts       INTEGER NOT NULL,
            closed_ts       INTEGER,
            status          TEXT    NOT NULL DEFAULT 'OPEN',
            pnl             REAL,
            balance_after   REAL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS paper_snapshots (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          INTEGER NOT NULL,
            balance     REAL    NOT NULL,
            open_orders INTEGER NOT NULL DEFAULT 0
        )
    """)

    # Inicializa banca com $1000
    cur.execute(
        "INSERT INTO paper_bankroll (ts, balance, total_bets, wins, losses, note) VALUES (?, 1000.0, 0, 0, 0, 'test_init')",
        (int(time.time()) - 10000,)
    )

    # Insere ordens de teste
    for o in TEST_ORDERS:
        cur.execute("""
            INSERT INTO paper_orders (
                market_id, market_question, market_end_ts,
                side, signal, odd, odd_with_slip, bet_amount, potential_win,
                phase, confidence, edge, regime,
                rsi, macd_direction, heiken_color, spot_price,
                opened_ts, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
        """, (
            o["market_id"], o["market_question"], o["market_end_ts"],
            o["side"], o["signal"], o["odd"], o["odd_with_slip"],
            o["bet_amount"], o["potential_win"],
            o["phase"], o["confidence"], o["edge"], o["regime"],
            o["rsi"], o["macd_direction"], o["heiken_color"], o["spot_price"],
            o["opened_ts"],
        ))

    conn.commit()
    conn.close()
    logger.info("Banco de teste criado com %d ordens OPEN.", len(TEST_ORDERS))


def run_test():
    """Executa o teste completo de resolução retroativa."""
    import paper_trading.engine as engine

    # Usa o DB padrão do engine para o teste
    db_path = engine.DB_PATH
    logger.info("Usando banco: %s", db_path)

    # Cria banco de teste
    create_test_db(db_path)

    # Executa resolução retroativa
    logger.info("\n=== Executando resolução retroativa ===\n")
    from paper_trading.resolve_open_orders import resolve_retroactively
    resolve_retroactively(dry_run=False)

    # Verifica resultados
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("SELECT * FROM paper_orders ORDER BY id")
    orders = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM paper_bankroll ORDER BY id DESC LIMIT 1")
    bankroll = dict(cur.fetchone())
    conn.close()

    logger.info("\n=== Resultado Final ===")
    logger.info("Saldo final: $%.2f (inicial: $1000.00)", bankroll["balance"])
    logger.info("Total apostas: %d | Wins: %d | Losses: %d",
                bankroll["total_bets"], bankroll["wins"], bankroll["losses"])
    logger.info("")

    all_passed = True
    for o in orders:
        expected_win = (
            (o["market_id"] == "1839403" and o["side"] == "DOWN") or  # DOWN ganhou
            (o["market_id"] == "1839112" and o["side"] == "DOWN")     # DOWN ganhou
        )
        expected_status = "WIN" if expected_win else "LOSS"
        actual_status = o["status"]
        passed = actual_status == expected_status
        if not passed:
            all_passed = False

        icon = "✅" if passed else "❌"
        logger.info(
            "%s Ordem #%d (%s) | Esperado: %s | Obtido: %s | PnL: $%s",
            icon, o["id"], o["market_id"],
            expected_status, actual_status,
            f"{o['pnl']:+.2f}" if o["pnl"] is not None else "N/A"
        )

    logger.info("")
    if all_passed:
        logger.info("✅ TODOS OS TESTES PASSARAM!")
    else:
        logger.info("❌ ALGUNS TESTES FALHARAM — verifique os logs acima.")

    return all_passed


if __name__ == "__main__":
    success = run_test()
    sys.exit(0 if success else 1)
