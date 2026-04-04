"""
Resolução Retroativa de Apostas Abertas
========================================
Script utilitário para resolver manualmente todas as apostas com status OPEN
cujos mercados já foram fechados na Polymarket.

Uso:
    python3 -m paper_trading.resolve_open_orders [--dry-run]

Flags:
    --dry-run   Apenas exibe o que seria resolvido, sem alterar o banco.
"""

import sys
import os
import time
import json
import sqlite3
import logging
import argparse
from datetime import datetime, timezone
from typing import Optional

# Adiciona o diretório raiz ao path para importações relativas
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("resolve_retroativo")

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "paper_trading.db")
INITIAL_BANKROLL = 1000.0


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_outcome_from_market(m: dict) -> Optional[str]:
    """
    Extrai o resultado ("UP" ou "DOWN") de um dict de mercado da Polymarket.
    Usa outcomePrices como fonte principal (preço 1.0 = vencedor).
    """
    outcome_prices = m.get("outcomePrices", [])
    if isinstance(outcome_prices, str):
        try:
            outcome_prices = json.loads(outcome_prices)
        except Exception:
            outcome_prices = []

    outcomes = m.get("outcomes", [])
    if isinstance(outcomes, str):
        try:
            outcomes = json.loads(outcomes)
        except Exception:
            outcomes = []

    if not m.get("closed", False):
        return None

    # Campos explícitos de resolução (raramente preenchidos nesta série)
    winner = m.get("winner") or m.get("resolvedOutcome") or m.get("winnerOutcome")
    if winner:
        w = str(winner).upper()
        if "UP" in w or "YES" in w:
            return "UP"
        if "DOWN" in w or "NO" in w:
            return "DOWN"

    # Método principal: outcomePrices
    for i, price in enumerate(outcome_prices):
        try:
            if float(price) >= 0.99:
                label = str(outcomes[i]).upper() if i < len(outcomes) else ""
                if "UP" in label or "YES" in label:
                    return "UP"
                if "DOWN" in label or "NO" in label:
                    return "DOWN"
        except Exception:
            pass

    return None


def fetch_result_for_order(order: dict) -> Optional[str]:
    """
    Busca o resultado de um mercado específico usando o market_id da ordem.
    Tenta busca direta por ID numérico primeiro, depois fallback por série.
    """
    from src.data.polymarket import (
        fetch_market_by_id,
        fetch_live_events_by_series_id,
        flatten_event_markets,
    )
    from src.config import CONFIG

    market_id = str(order["market_id"])

    # ── Etapa 1: Busca direta por ID numérico ──────────────────────────────────
    if market_id.isdigit():
        m = fetch_market_by_id(market_id)
        if m:
            result = _parse_outcome_from_market(m)
            if result:
                return result
            if not m.get("closed", False):
                logger.debug("Mercado %s ainda não fechado.", market_id)
                return None

    # ── Etapa 2: Fallback — varre eventos fechados recentes ────────────────────
    # Busca em lotes de 50 eventos, até 200 no total
    for offset_batch in range(4):
        try:
            events = fetch_live_events_by_series_id(
                CONFIG["polymarket"]["series_id"],
                limit=50,
                closed=True,
                ascending=False,
            )
            markets = flatten_event_markets(events)
            for m in markets:
                mid_candidates = [
                    str(m.get("id", "")),
                    str(m.get("conditionId", "")),
                    str(m.get("slug", "")),
                ]
                if market_id in mid_candidates:
                    result = _parse_outcome_from_market(m)
                    if result:
                        return result
            break  # Sem paginação disponível na API, sai após primeiro lote
        except Exception as e:
            logger.warning("Erro no fallback de série: %s", e)
            break

    return None


def resolve_retroactively(dry_run: bool = False):
    """
    Resolve todas as ordens OPEN cujos mercados já expiraram.
    """
    if not os.path.exists(DB_PATH):
        logger.error("Banco de dados não encontrado em: %s", DB_PATH)
        sys.exit(1)

    conn = _get_conn()
    cur = conn.cursor()

    # Busca todas as ordens abertas
    cur.execute("SELECT * FROM paper_orders WHERE status = 'OPEN' ORDER BY opened_ts ASC")
    open_orders = [dict(r) for r in cur.fetchall()]
    conn.close()

    if not open_orders:
        logger.info("Nenhuma ordem aberta encontrada. Nada a resolver.")
        return

    now = int(time.time())
    logger.info("=" * 60)
    logger.info("Resolução Retroativa de Apostas Abertas")
    logger.info("Total de ordens OPEN: %d", len(open_orders))
    logger.info("Modo: %s", "DRY-RUN (sem alterações)" if dry_run else "PRODUÇÃO (alterações no DB)")
    logger.info("=" * 60)

    resolved_count = 0
    skipped_count  = 0
    error_count    = 0

    for order in open_orders:
        order_id    = order["id"]
        market_id   = order["market_id"]
        market_end  = order["market_end_ts"]
        side        = order["side"]
        bet         = order["bet_amount"]
        odd         = order["odd_with_slip"]
        question    = order.get("market_question", "")
        opened_dt   = datetime.fromtimestamp(order["opened_ts"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        logger.info("")
        logger.info("─── Ordem #%d ───────────────────────────────────────", order_id)
        logger.info("  Mercado : %s", question[:70] if question else market_id)
        logger.info("  Lado    : %s | Aposta: $%.2f @ %.2f¢", side, bet, odd * 100)
        logger.info("  Aberta  : %s", opened_dt)

        # Verifica se o mercado já deveria ter fechado
        if market_end and now < market_end:
            end_dt = datetime.fromtimestamp(market_end, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            logger.info("  Status  : ⏳ Mercado ainda ativo até %s — pulando.", end_dt)
            skipped_count += 1
            continue

        # Busca o resultado
        logger.info("  Buscando resultado na Polymarket (market_id=%s)...", market_id)
        try:
            result = fetch_result_for_order(order)
        except Exception as e:
            logger.warning("  Erro ao buscar resultado: %s", e)
            error_count += 1
            continue

        if result is None:
            logger.info("  Status  : ❓ Resultado não disponível ainda — pulando.")
            skipped_count += 1
            continue

        # Calcula PnL
        if result == side:
            pnl    = round((bet / odd) - bet, 2)
            status = "WIN"
            emoji  = "✅"
        else:
            pnl    = -bet
            status = "LOSS"
            emoji  = "❌"

        logger.info(
            "  Resultado: %s %s | PnL: $%+.2f | Lado apostado: %s | Vencedor: %s",
            emoji, status, pnl, side, result
        )

        if not dry_run:
            conn = _get_conn()
            cur2 = conn.cursor()

            # Atualiza saldo da banca
            cur2.execute("SELECT * FROM paper_bankroll ORDER BY id DESC LIMIT 1")
            row = cur2.fetchone()
            if row:
                new_balance = row["balance"] + pnl
                new_bets    = row["total_bets"] + 1
                new_wins    = row["wins"] + (1 if status == "WIN" else 0)
                new_losses  = row["losses"] + (0 if status == "WIN" else 1)
                cur2.execute(
                    "INSERT INTO paper_bankroll (ts, balance, total_bets, wins, losses) VALUES (?, ?, ?, ?, ?)",
                    (now, new_balance, new_bets, new_wins, new_losses)
                )
                logger.info("  Saldo após: $%.2f", new_balance)
            else:
                new_balance = INITIAL_BANKROLL + pnl

            # Atualiza a ordem
            cur2.execute("""
                UPDATE paper_orders
                SET status = ?, pnl = ?, closed_ts = ?, balance_after = ?
                WHERE id = ?
            """, (status, pnl, now, new_balance, order_id))
            conn.commit()
            conn.close()

        resolved_count += 1

    logger.info("")
    logger.info("=" * 60)
    logger.info("Resumo da Resolução Retroativa")
    logger.info("  Resolvidas : %d", resolved_count)
    logger.info("  Puladas    : %d (mercado ainda ativo ou resultado indisponível)", skipped_count)
    logger.info("  Erros      : %d", error_count)
    if dry_run:
        logger.info("  ⚠️  Modo DRY-RUN: nenhuma alteração foi feita no banco.")
    logger.info("=" * 60)

    if not dry_run and resolved_count > 0:
        # Salva snapshot final
        conn = _get_conn()
        cur = conn.cursor()
        cur.execute("SELECT balance FROM paper_bankroll ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
        balance = row["balance"] if row else INITIAL_BANKROLL
        cur.execute(
            "SELECT COUNT(*) as cnt FROM paper_orders WHERE status = 'OPEN'",
        )
        open_count = cur.fetchone()["cnt"]
        cur.execute(
            "INSERT INTO paper_snapshots (ts, balance, open_orders) VALUES (?, ?, ?)",
            (int(time.time()), balance, open_count)
        )
        conn.commit()
        conn.close()
        logger.info("Snapshot de PnL salvo. Saldo final: $%.2f", balance)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Resolve retroativamente apostas abertas no Paper Trading.")
    parser.add_argument("--dry-run", action="store_true", help="Apenas exibe o que seria resolvido, sem alterar o banco.")
    args = parser.parse_args()
    resolve_retroactively(dry_run=args.dry_run)
