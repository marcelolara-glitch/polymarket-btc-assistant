# Backtest — Polymarket BTC 15m Assistant

Este módulo coleta dados históricos e simula o modelo de análise técnica para avaliar sua performance real antes de operar com capital.

## Estrutura

```
backtest/
├── extract_data.py     # Coleta dados da Polymarket e OKX → salva no SQLite
├── run_backtest.py     # Simula o modelo sobre os dados históricos
├── README.md           # Este arquivo
└── data/
    ├── backtest.db     # Banco SQLite com todos os dados coletados (reutilizável)
    └── backtest_results.json  # Último resultado do backtest
```

## Banco de Dados (SQLite)

O arquivo `data/backtest.db` é **persistente e reutilizável**. Ele contém três tabelas:

| Tabela | Conteúdo |
|---|---|
| `poly_markets` | Todos os mercados BTC 15m encerrados (resultado, horário, volume) |
| `btc_candles_1m` | Candles de 1 minuto do BTC/USDT (OHLCV) |
| `extraction_log` | Histórico de cada extração realizada |

Ao rodar o `extract_data.py` novamente, ele **não duplica dados** — apenas insere os registros que ainda não existem no banco (`INSERT OR IGNORE`).

## Como Usar

### Passo 1: Extrair os Dados

```bash
# Extrai os últimos 30 dias (padrão)
python3 backtest/extract_data.py

# Extrai os últimos 6 meses
python3 backtest/extract_data.py --days 180
```

### Passo 2: Rodar o Backtest

```bash
# Backtest padrão (fase MID, sem filtro de confiança)
python3 backtest/run_backtest.py

# Apenas entradas com confiança >= 60% (edge de +10%)
python3 backtest/run_backtest.py --min-edge 0.10

# Analisar a fase EARLY (15-10 min restantes)
python3 backtest/run_backtest.py --phase early

# Analisar a fase LATE (5-0 min restantes)
python3 backtest/run_backtest.py --phase late
```

## Interpretando os Resultados

| Win Rate | Avaliação |
|---|---|
| ≥ 55% | ✅ Modelo com vantagem estatística — operar com confiança |
| 50–55% | ⚠️ Levemente acima do acaso — monitorar mais |
| < 50% | ❌ Abaixo do acaso — revisar o modelo |

O relatório também quebra a performance por **Regime de Mercado** (`TREND_UP`, `TREND_DOWN`, `CHOP`), permitindo identificar em quais condições o modelo é mais preciso.

## Ampliando o Escopo

Quando quiser expandir a análise para 6 meses:
```bash
python3 backtest/extract_data.py --days 180
python3 backtest/run_backtest.py
```
O script de extração aproveita todos os dados já coletados e baixa apenas o que falta.
