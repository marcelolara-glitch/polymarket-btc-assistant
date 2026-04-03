"""
Backtest — Módulo de Extração de Dados Históricos
===================================================
Coleta e persiste em SQLite:
  1. Mercados encerrados da Polymarket (série BTC Up/Down 15m)
  2. Candles de 1 minuto do BTC/USDT via OKX

O banco de dados gerado (backtest/data/backtest.db) é reutilizável:
  - Execute novamente para atualizar com novos dados sem duplicar registros.
  - Amplie o escopo alterando --days (padrão: 30).

Uso:
    python3 backtest/extract_data.py              # últimos 30 dias
    python3 backtest/extract_data.py --days 180   # últimos 6 meses
"""

import sqlite3
import requests
import time
import argparse
import sys
import os
from datetime import datetime, timezone, timedelta

# ─── Configuração ────────────────────────────────────────────────────────────
DB_PATH = os.path.join(os.path.dirname(__file__), "data", "backtest.db")
POLYMARKET_EVENTS_URL = "https://gamma-api.polymarket.com/events"
OKX_CANDLES_URL = "https://www.okx.com/api/v5/market/history-candles"
SERIES_ID = "10192"
OKX_INST_ID = "BTC-USDT"
OKX_BAR = "1m"
BATCH_SIZE = 100  # eventos por requisição Polymarket
OKX_BATCH = 100  # candles por requisição OKX


# ─── Banco de Dados ──────────────────────────────────────────────────────────

def init_db(conn: sqlite3.Connection):
    """Cria as tabelas se ainda não existirem."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS poly_markets (
            id          TEXT PRIMARY KEY,
            question    TEXT,
            start_ts    INTEGER,   -- Unix timestamp (segundos)
            end_ts      INTEGER,   -- Unix timestamp (segundos)
            outcome_up  REAL,      -- preço final da cota UP (0 ou 1)
            outcome_down REAL,     -- preço final da cota DOWN (0 ou 1)
            result      TEXT,      -- 'UP', 'DOWN' ou NULL se não resolvido
            volume      REAL,
            last_trade_price REAL
        );

        CREATE TABLE IF NOT EXISTS btc_candles_1m (
            ts      INTEGER PRIMARY KEY,  -- Unix timestamp em milissegundos
            open    REAL,
            high    REAL,
            low     REAL,
            close   REAL,
            volume  REAL
        );

        CREATE TABLE IF NOT EXISTS extraction_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at      TEXT,
            days_scope  INTEGER,
            poly_inserted INTEGER,
            poly_skipped  INTEGER,
            candles_inserted INTEGER,
            candles_skipped  INTEGER,
            status      TEXT
        );
    """)
    conn.commit()


# ─── Extração Polymarket ─────────────────────────────────────────────────────

def parse_iso(s: str) -> int:
    """Converte string ISO 8601 para Unix timestamp (segundos)."""
    if not s:
        return 0
    s = s.replace("Z", "+00:00")
    try:
        return int(datetime.fromisoformat(s).timestamp())
    except Exception:
        return 0


def determine_result(outcomes: list, prices: list) -> str | None:
    """
    Determina o resultado (UP/DOWN) com base nos outcomePrices.
    A cota que vale '1' (100¢) é a vencedora.
    """
    if not outcomes or not prices:
        return None
    for i, price in enumerate(prices):
        try:
            if float(price) >= 0.99:
                label = str(outcomes[i]).strip().upper()
                if "UP" in label:
                    return "UP"
                if "DOWN" in label:
                    return "DOWN"
        except (ValueError, IndexError):
            pass
    return None


def extract_polymarket(conn: sqlite3.Connection, since_ts: int, until_ts: int) -> tuple[int, int]:
    """
    Baixa todos os mercados encerrados da Polymarket no período especificado.
    Retorna (inseridos, ignorados).
    """
    inserted = 0
    skipped = 0
    offset = 0

    print(f"\n[Polymarket] Extraindo mercados de {datetime.fromtimestamp(since_ts, tz=timezone.utc).date()} "
          f"até {datetime.fromtimestamp(until_ts, tz=timezone.utc).date()}...")

    while True:
        params = {
            "series_id": SERIES_ID,
            "closed": "true",
            "limit": BATCH_SIZE,
            "offset": offset,
            "order": "endDate",
            "ascending": "true",
        }
        try:
            r = requests.get(POLYMARKET_EVENTS_URL, params=params, timeout=20)
            r.raise_for_status()
            events = r.json()
        except Exception as e:
            print(f"  [AVISO] Erro ao buscar eventos (offset={offset}): {e}")
            break

        if not events:
            break

        batch_in_range = 0
        for event in events:
            markets = event.get("markets", [])
            for m in markets:
                end_ts = parse_iso(m.get("endDate", ""))
                start_ts = parse_iso(m.get("startDate", ""))

                # Filtra pelo período desejado
                if end_ts < since_ts:
                    continue
                if end_ts > until_ts:
                    continue

                batch_in_range += 1
                market_id = m.get("id") or m.get("conditionId") or m.get("questionID")
                if not market_id:
                    continue

                question = m.get("question", "")
                outcomes = m.get("outcomes", [])
                if isinstance(outcomes, str):
                    import json
                    try:
                        outcomes = json.loads(outcomes)
                    except Exception:
                        outcomes = []

                prices = m.get("outcomePrices", [])
                if isinstance(prices, str):
                    import json
                    try:
                        prices = json.loads(prices)
                    except Exception:
                        prices = []

                result = determine_result(outcomes, prices)

                up_price = None
                down_price = None
                for i, outcome in enumerate(outcomes):
                    label = str(outcome).strip().upper()
                    price_val = None
                    try:
                        price_val = float(prices[i]) if i < len(prices) else None
                    except (ValueError, TypeError):
                        pass
                    if "UP" in label:
                        up_price = price_val
                    elif "DOWN" in label:
                        down_price = price_val

                volume = None
                try:
                    volume = float(m.get("volume") or 0)
                except (ValueError, TypeError):
                    pass

                last_trade = None
                try:
                    last_trade = float(m.get("lastTradePrice") or 0) or None
                except (ValueError, TypeError):
                    pass

                try:
                    conn.execute("""
                        INSERT OR IGNORE INTO poly_markets
                        (id, question, start_ts, end_ts, outcome_up, outcome_down, result, volume, last_trade_price)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (market_id, question, start_ts, end_ts, up_price, down_price, result, volume, last_trade))
                    if conn.execute("SELECT changes()").fetchone()[0] > 0:
                        inserted += 1
                    else:
                        skipped += 1
                except Exception as e:
                    print(f"  [AVISO] Erro ao inserir mercado {market_id}: {e}")

        conn.commit()

        # Verifica se já passou do período desejado
        last_event_end = parse_iso(events[-1].get("endDate", ""))
        if last_event_end > until_ts:
            break

        offset += BATCH_SIZE

        # Progresso
        if offset % 500 == 0:
            print(f"  ... processados {offset} eventos, inseridos até agora: {inserted}")

        time.sleep(0.2)  # respeita rate limit

    print(f"  [OK] Polymarket: {inserted} novos mercados inseridos, {skipped} já existiam.")
    return inserted, skipped


# ─── Extração OKX (BTC Candles 1m) ──────────────────────────────────────────

def extract_btc_candles(conn: sqlite3.Connection, since_ts_ms: int, until_ts_ms: int) -> tuple[int, int]:
    """
    Baixa candles de 1 minuto do BTC/USDT via OKX para o período especificado.
    OKX retorna no máximo 100 candles por requisição; paginamos com 'after'.
    Retorna (inseridos, ignorados).
    """
    inserted = 0
    skipped = 0
    after = until_ts_ms  # começa do mais recente e vai para o passado

    print(f"\n[OKX] Extraindo candles 1m de "
          f"{datetime.fromtimestamp(since_ts_ms/1000, tz=timezone.utc).date()} "
          f"até {datetime.fromtimestamp(until_ts_ms/1000, tz=timezone.utc).date()}...")

    while after > since_ts_ms:
        params = {
            "instId": OKX_INST_ID,
            "bar": OKX_BAR,
            "limit": str(OKX_BATCH),
            "after": str(after),
        }
        try:
            r = requests.get(OKX_CANDLES_URL, params=params, timeout=20)
            r.raise_for_status()
            data = r.json().get("data", [])
        except Exception as e:
            print(f"  [AVISO] Erro ao buscar candles (after={after}): {e}")
            break

        if not data:
            break

        for k in data:
            ts = int(k[0])
            if ts < since_ts_ms:
                continue
            try:
                conn.execute("""
                    INSERT OR IGNORE INTO btc_candles_1m (ts, open, high, low, close, volume)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (ts, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
                if conn.execute("SELECT changes()").fetchone()[0] > 0:
                    inserted += 1
                else:
                    skipped += 1
            except Exception as e:
                print(f"  [AVISO] Erro ao inserir candle {ts}: {e}")

        conn.commit()

        # Avança para o lote anterior (mais antigo)
        oldest_ts = int(data[-1][0])
        if oldest_ts <= since_ts_ms:
            break
        after = oldest_ts

        if inserted % 5000 == 0 and inserted > 0:
            print(f"  ... {inserted} candles inseridos até agora")

        time.sleep(0.15)

    print(f"  [OK] OKX: {inserted} novos candles inseridos, {skipped} já existiam.")
    return inserted, skipped


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Extração de dados históricos para backtest")
    parser.add_argument("--days", type=int, default=30, help="Número de dias para extrair (padrão: 30)")
    args = parser.parse_args()

    days = args.days
    until_dt = datetime.now(tz=timezone.utc)
    since_dt = until_dt - timedelta(days=days)

    since_ts = int(since_dt.timestamp())
    until_ts = int(until_dt.timestamp())
    since_ts_ms = since_ts * 1000
    until_ts_ms = until_ts * 1000

    print("=" * 60)
    print(f"  Extração de Dados Históricos — Últimos {days} dias")
    print(f"  Período: {since_dt.date()} → {until_dt.date()}")
    print(f"  Banco de dados: {DB_PATH}")
    print("=" * 60)

    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    start_time = time.time()

    # 1. Extrai mercados da Polymarket
    poly_ins, poly_skip = extract_polymarket(conn, since_ts, until_ts)

    # 2. Extrai candles do BTC
    candle_ins, candle_skip = extract_btc_candles(conn, since_ts_ms, until_ts_ms)

    elapsed = time.time() - start_time

    # 3. Registra no log
    conn.execute("""
        INSERT INTO extraction_log
        (run_at, days_scope, poly_inserted, poly_skipped, candles_inserted, candles_skipped, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        datetime.now(tz=timezone.utc).isoformat(),
        days, poly_ins, poly_skip, candle_ins, candle_skip, "OK"
    ))
    conn.commit()

    # 4. Resumo final
    total_poly = conn.execute("SELECT COUNT(*) FROM poly_markets").fetchone()[0]
    total_candles = conn.execute("SELECT COUNT(*) FROM btc_candles_1m").fetchone()[0]
    resolved = conn.execute("SELECT COUNT(*) FROM poly_markets WHERE result IS NOT NULL").fetchone()[0]

    print("\n" + "=" * 60)
    print("  EXTRAÇÃO CONCLUÍDA")
    print("=" * 60)
    print(f"  Tempo total:           {elapsed:.1f}s")
    print(f"  Mercados Polymarket:   {total_poly} total ({resolved} com resultado)")
    print(f"  Candles BTC 1m:        {total_candles} total")
    print(f"  Banco de dados:        {DB_PATH}")
    print("=" * 60)

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
