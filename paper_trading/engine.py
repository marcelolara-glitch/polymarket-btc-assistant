"""
Paper Trading Engine
====================
Simula apostas virtuais no Polymarket BTC 15m em tempo real.

Fluxo:
  1. Recebe o estado do ciclo de análise (sinal, odds, mercado ativo)
  2. Decide se deve abrir uma ordem virtual (baseado na lógica do engine de decisão)
  3. Registra a ordem no banco SQLite com todos os metadados
  4. Monitora o mercado até a resolução e atualiza o resultado (WIN/LOSS)
  5. Atualiza o saldo da banca virtual

Tabelas SQLite:
  - paper_bankroll   : histórico de saldo da banca virtual
  - paper_orders     : ordens virtuais abertas e fechadas
  - paper_snapshots  : snapshots periódicos de PnL para o gráfico
"""

import sqlite3
import os
import time
import json
import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

# ─── Configurações ────────────────────────────────────────────────────────────
DB_PATH = os.path.join(os.path.dirname(__file__), "data", "paper_trading.db")
INITIAL_BANKROLL = 1000.0       # Banca virtual inicial em USDC
BET_SIZE_PCT     = 0.02         # Aposta por operação: 2% da banca atual
MIN_BET          = 1.0          # Aposta mínima em USDC
MAX_BET          = 50.0         # Aposta máxima em USDC
SLIPPAGE_PCT     = 0.005        # Slippage simulado: 0.5% sobre a odd


def _get_conn() -> sqlite3.Connection:
    """Abre (ou cria) a conexão com o banco SQLite."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Inicializa o schema do banco de dados de paper trading."""
    conn = _get_conn()
    cur = conn.cursor()

    # Tabela de saldo da banca virtual
    cur.execute("""
        CREATE TABLE IF NOT EXISTS paper_bankroll (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          INTEGER NOT NULL,           -- Unix timestamp (segundos)
            balance     REAL    NOT NULL,           -- Saldo atual em USDC
            total_bets  INTEGER NOT NULL DEFAULT 0, -- Total de apostas realizadas
            wins        INTEGER NOT NULL DEFAULT 0, -- Total de acertos
            losses      INTEGER NOT NULL DEFAULT 0, -- Total de erros
            note        TEXT                        -- Nota opcional (ex: "reset", "init")
        )
    """)

    # Tabela de ordens virtuais
    cur.execute("""
        CREATE TABLE IF NOT EXISTS paper_orders (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id       TEXT    NOT NULL,   -- ID do mercado Polymarket
            market_question TEXT,               -- Pergunta do mercado (ex: "Bitcoin Up or Down?")
            market_end_ts   INTEGER,            -- Timestamp de encerramento do mercado
            side            TEXT    NOT NULL,   -- "UP" ou "DOWN"
            signal          TEXT    NOT NULL,   -- "LONG" ou "SHORT"
            odd             REAL    NOT NULL,   -- Odd de entrada (ex: 0.42 = 42¢)
            odd_with_slip   REAL    NOT NULL,   -- Odd após slippage simulado
            bet_amount      REAL    NOT NULL,   -- Valor apostado em USDC
            potential_win   REAL    NOT NULL,   -- Ganho potencial (bet / odd - bet)
            phase           TEXT,               -- Fase de entrada: EARLY, MID, LATE
            confidence      REAL,               -- Confiança do modelo (0-1)
            edge            REAL,               -- Edge calculado (ex: 0.12 = 12%)
            regime          TEXT,               -- Regime de mercado no momento da entrada
            rsi             REAL,               -- RSI no momento da entrada
            macd_direction  TEXT,               -- "up" ou "down"
            heiken_color    TEXT,               -- "green" ou "red"
            spot_price      REAL,               -- Preço BTC spot no momento da entrada
            opened_ts       INTEGER NOT NULL,   -- Timestamp de abertura da ordem
            closed_ts       INTEGER,            -- Timestamp de fechamento (resolução)
            status          TEXT    NOT NULL DEFAULT 'OPEN',  -- OPEN, WIN, LOSS, VOID
            pnl             REAL,               -- PnL realizado (positivo = lucro)
            balance_after   REAL                -- Saldo da banca após resolução
        )
    """)

    # Tabela de snapshots de PnL para o gráfico
    cur.execute("""
        CREATE TABLE IF NOT EXISTS paper_snapshots (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          INTEGER NOT NULL,
            balance     REAL    NOT NULL,
            open_orders INTEGER NOT NULL DEFAULT 0
        )
    """)

    conn.commit()

    # Inicializa a banca se ainda não existir
    cur.execute("SELECT COUNT(*) as cnt FROM paper_bankroll")
    if cur.fetchone()["cnt"] == 0:
        cur.execute(
            "INSERT INTO paper_bankroll (ts, balance, total_bets, wins, losses, note) VALUES (?, ?, 0, 0, 0, 'init')",
            (int(time.time()), INITIAL_BANKROLL)
        )
        conn.commit()
        logger.info(f"[PaperTrading] Banca virtual inicializada com ${INITIAL_BANKROLL:.2f} USDC")

    conn.close()


def get_current_balance() -> float:
    """Retorna o saldo atual da banca virtual."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("SELECT balance FROM paper_bankroll ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    conn.close()
    return row["balance"] if row else INITIAL_BANKROLL


def get_bankroll_stats() -> dict:
    """Retorna as estatísticas completas da banca virtual."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM paper_bankroll ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    conn.close()
    if not row:
        return {"balance": INITIAL_BANKROLL, "total_bets": 0, "wins": 0, "losses": 0}
    return dict(row)


def get_open_orders() -> list:
    """Retorna todas as ordens virtuais abertas."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM paper_orders WHERE status = 'OPEN' ORDER BY opened_ts DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def get_recent_orders(limit: int = 20) -> list:
    """Retorna as ordens mais recentes (abertas e fechadas)."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM paper_orders ORDER BY opened_ts DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def get_pnl_history(limit: int = 100) -> list:
    """Retorna o histórico de snapshots de PnL para o gráfico."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("SELECT ts, balance FROM paper_snapshots ORDER BY ts DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return list(reversed(rows))


def _update_bankroll(conn: sqlite3.Connection, pnl: float, is_win: bool):
    """Atualiza o saldo da banca após resolução de uma ordem."""
    cur = conn.cursor()
    cur.execute("SELECT * FROM paper_bankroll ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    if not row:
        return INITIAL_BANKROLL

    new_balance = row["balance"] + pnl
    new_bets    = row["total_bets"] + 1
    new_wins    = row["wins"] + (1 if is_win else 0)
    new_losses  = row["losses"] + (0 if is_win else 1)

    cur.execute(
        "INSERT INTO paper_bankroll (ts, balance, total_bets, wins, losses) VALUES (?, ?, ?, ?, ?)",
        (int(time.time()), new_balance, new_bets, new_wins, new_losses)
    )
    conn.commit()
    return new_balance


def try_open_order(state: dict) -> Optional[dict]:
    """
    Avalia o estado atual e abre uma ordem virtual se as condições forem atendidas.
    Retorna o dicionário da ordem aberta, ou None se não houver entrada.
    """
    rec = state.get("rec", {})
    action = rec.get("action", "NO_TRADE")

    if action != "ENTER":
        return None

    # Verifica se já existe uma ordem aberta para este mercado
    market = state.get("poly", {}).get("market", {})
    market_id = market.get("id") or market.get("conditionId") or market.get("slug", "")
    if not market_id:
        return None

    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM paper_orders WHERE market_id = ? AND status = 'OPEN'",
        (market_id,)
    )
    if cur.fetchone():
        conn.close()
        return None  # Já existe ordem aberta para este mercado

    # Determina o lado e a odd
    side = rec.get("side", "")  # "UP" ou "DOWN"
    prices = state.get("poly", {}).get("prices", {})
    odd_raw = prices.get("up") if side == "UP" else prices.get("down")

    if not odd_raw or odd_raw <= 0 or odd_raw >= 1:
        conn.close()
        return None

    # Aplica slippage simulado (piora a odd em 0.5%)
    odd_with_slip = odd_raw * (1 + SLIPPAGE_PCT) if side == "DOWN" else odd_raw * (1 - SLIPPAGE_PCT)
    odd_with_slip = max(0.01, min(0.99, odd_with_slip))

    # Calcula o tamanho da aposta
    balance = get_current_balance()
    bet_amount = round(min(MAX_BET, max(MIN_BET, balance * BET_SIZE_PCT)), 2)

    if bet_amount > balance:
        conn.close()
        return None  # Saldo insuficiente

    # Calcula o ganho potencial: (bet / odd) - bet
    potential_win = round((bet_amount / odd_with_slip) - bet_amount, 2)

    # Coleta metadados do estado
    market_end_ts = None
    if market.get("endDate"):
        try:
            end_dt = datetime.fromisoformat(market["endDate"].replace("Z", "+00:00"))
            market_end_ts = int(end_dt.timestamp())
        except Exception:
            pass

    time_aware = state.get("time_aware", {})
    p_long  = time_aware.get("adjusted_up", 0)
    p_short = time_aware.get("adjusted_down", 0)
    confidence = p_long if side == "UP" else p_short

    edge_data = state.get("edge", {})
    edge = edge_data.get("edge_up") if side == "UP" else edge_data.get("edge_down")

    cur.execute("""
        INSERT INTO paper_orders (
            market_id, market_question, market_end_ts,
            side, signal, odd, odd_with_slip, bet_amount, potential_win,
            phase, confidence, edge, regime,
            rsi, macd_direction, heiken_color, spot_price,
            opened_ts, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
    """, (
        market_id,
        market.get("question") or market.get("slug", ""),
        market_end_ts,
        side,
        state.get("signal", ""),
        round(odd_raw, 4),
        round(odd_with_slip, 4),
        bet_amount,
        potential_win,
        rec.get("phase", ""),
        round(confidence, 4) if confidence else None,
        round(edge, 4) if edge else None,
        state.get("regime_info", {}).get("regime", ""),
        state.get("rsi_value"),
        state.get("macd_direction", ""),
        state.get("heiken_color", ""),
        state.get("spot_price"),
        int(time.time()),
    ))
    conn.commit()
    order_id = cur.lastrowid
    cur.execute("SELECT * FROM paper_orders WHERE id = ?", (order_id,))
    order = dict(cur.fetchone())
    conn.close()

    logger.info(
        f"[PaperTrading] 📝 Nova ordem virtual #{order_id}: "
        f"{side} @ {odd_raw:.2f}¢ | Aposta: ${bet_amount:.2f} | "
        f"Ganho potencial: ${potential_win:.2f} | Confiança: {confidence*100:.1f}%"
    )
    return order


def resolve_open_orders(state: dict):
    """
    Verifica se alguma ordem aberta pode ser resolvida com base no mercado atual.
    Chamado a cada ciclo de análise.
    """
    open_orders = get_open_orders()
    if not open_orders:
        return

    now = int(time.time())
    poly = state.get("poly", {})

    for order in open_orders:
        market_end_ts = order.get("market_end_ts")

        # Verifica se o mercado encerrou
        if not market_end_ts or now < market_end_ts:
            continue

        # Tenta buscar o resultado real do mercado
        market_id = order["market_id"]
        result = _fetch_market_result(market_id, poly)

        if result is None:
            # Resultado ainda não disponível — aguarda mais um ciclo
            continue

        # Calcula PnL
        side = order["side"]
        bet  = order["bet_amount"]
        odd  = order["odd_with_slip"]

        if result == side:
            # WIN: recebe (bet / odd)
            pnl    = round((bet / odd) - bet, 2)
            status = "WIN"
            is_win = True
        else:
            # LOSS: perde o valor apostado
            pnl    = -bet
            status = "LOSS"
            is_win = False

        conn = _get_conn()
        new_balance = _update_bankroll(conn, pnl, is_win)

        cur = conn.cursor()
        cur.execute("""
            UPDATE paper_orders
            SET status = ?, pnl = ?, closed_ts = ?, balance_after = ?
            WHERE id = ?
        """, (status, pnl, now, new_balance, order["id"]))
        conn.commit()
        conn.close()

        emoji = "✅" if is_win else "❌"
        logger.info(
            f"[PaperTrading] {emoji} Ordem #{order['id']} resolvida: "
            f"{status} | PnL: ${pnl:+.2f} | Novo saldo: ${new_balance:.2f}"
        )


def _parse_outcome_from_market(m: dict) -> Optional[str]:
    """
    Extrai o resultado ("UP" ou "DOWN") de um dict de mercado da Polymarket.

    A Polymarket BTC 15m resolve via outcomePrices: o outcome com preço "1" (100%)
    é o vencedor. Os campos winner/resolvedOutcome/winnerOutcome são sempre None
    para mercados automaticamente resolvidos desta série.

    Retorna "UP", "DOWN" ou None se não resolvido ainda.
    """
    # Normaliza outcomePrices e outcomes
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

    # Verifica se o mercado está fechado e resolvido
    if not m.get("closed", False):
        return None

    # Verifica campos explícitos de resolução (raramente preenchidos, mas verifica por segurança)
    winner = m.get("winner") or m.get("resolvedOutcome") or m.get("winnerOutcome")
    if winner:
        w = str(winner).upper()
        if "UP" in w or "YES" in w:
            return "UP"
        if "DOWN" in w or "NO" in w:
            return "DOWN"

    # Método principal: outcomePrices — o vencedor tem preço 1.0 (ou >= 0.99)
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


def _fetch_market_result(market_id: str, poly_state: dict) -> Optional[str]:
    """
    Tenta determinar o resultado de um mercado encerrado.

    Estratégia de busca em duas etapas:
      1. Busca direta pelo ID numérico via GET /markets/{id} (rápido e preciso).
      2. Fallback: varre os últimos eventos fechados da série e compara IDs.

    Retorna "UP", "DOWN" ou None se ainda não resolvido.
    """
    try:
        from src.data.polymarket import (
            fetch_market_by_id,
            fetch_live_events_by_series_id,
            flatten_event_markets,
        )
        from src.config import CONFIG

        # ── Etapa 1: Busca direta pelo ID numérico ──────────────────────────────
        # O market_id pode ser numérico ("595738"), conditionId ("0x...") ou slug.
        # A Gamma API aceita ID numérico em /markets/{id}.
        market_id_str = str(market_id)
        if market_id_str.isdigit():
            m = fetch_market_by_id(market_id_str)
            if m:
                result = _parse_outcome_from_market(m)
                if result:
                    logger.debug(
                        "[PaperTrading] Resultado do mercado %s via busca direta: %s",
                        market_id, result
                    )
                    return result
                # Mercado encontrado mas ainda não resolvido
                if not m.get("closed", False):
                    return None

        # ── Etapa 2: Fallback — varre eventos fechados recentes da série ────────
        events = fetch_live_events_by_series_id(
            CONFIG["polymarket"]["series_id"],
            limit=50,
            closed=True,
            ascending=False,  # mais recentes primeiro
        )
        markets = flatten_event_markets(events)

        for m in markets:
            # Compara por id (numérico), conditionId (0x...) ou slug
            mid_candidates = [
                str(m.get("id", "")),
                str(m.get("conditionId", "")),
                str(m.get("slug", "")),
            ]
            if market_id_str not in mid_candidates:
                continue

            result = _parse_outcome_from_market(m)
            if result:
                logger.debug(
                    "[PaperTrading] Resultado do mercado %s via fallback de série: %s",
                    market_id, result
                )
                return result

    except Exception as e:
        logger.debug("[PaperTrading] Erro ao buscar resultado do mercado %s: %s", market_id, e)

    return None


def save_snapshot(state: dict):
    """Salva um snapshot periódico do saldo para o gráfico de PnL."""
    balance = get_current_balance()
    open_count = len(get_open_orders())
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO paper_snapshots (ts, balance, open_orders) VALUES (?, ?, ?)",
        (int(time.time()), balance, open_count)
    )
    conn.commit()
    conn.close()


def get_summary() -> dict:
    """Retorna um resumo completo do paper trading para o dashboard."""
    stats = get_bankroll_stats()
    balance     = stats.get("balance", INITIAL_BANKROLL)
    total_bets  = stats.get("total_bets", 0)
    wins        = stats.get("wins", 0)
    losses      = stats.get("losses", 0)

    win_rate    = round((wins / total_bets * 100), 1) if total_bets > 0 else 0.0
    total_pnl   = round(balance - INITIAL_BANKROLL, 2)
    roi         = round((total_pnl / INITIAL_BANKROLL) * 100, 2)

    open_orders   = get_open_orders()
    recent_orders = get_recent_orders(10)
    pnl_history   = get_pnl_history(50)

    return {
        "balance":       round(balance, 2),
        "initial":       INITIAL_BANKROLL,
        "total_pnl":     total_pnl,
        "roi":           roi,
        "total_bets":    total_bets,
        "wins":          wins,
        "losses":        losses,
        "win_rate":      win_rate,
        "open_orders":   open_orders,
        "recent_orders": recent_orders,
        "pnl_history":   pnl_history,
    }
