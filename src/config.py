"""
Configuração central do assistente de trading Polymarket BTC 15m.
Todas as configurações são lidas de variáveis de ambiente, com valores padrão incluídos.
"""

import os

CONFIG = {
    # Símbolo de trading na Binance
    "symbol": "BTCUSDT",

    # URLs base das APIs
    "binance_base_url": "https://api.binance.com",
    "gamma_base_url": "https://gamma-api.polymarket.com",
    "clob_base_url": "https://clob.polymarket.com",

    # Intervalo de polling em segundos (equivalente a 1000ms)
    "poll_interval_s": 1,

    # Janela de candle em minutos (mercado 15m)
    "candle_window_minutes": 15,

    # Parâmetros de indicadores técnicos
    "vwap_slope_lookback_minutes": 5,
    "rsi_period": 14,
    "rsi_ma_period": 14,
    "macd_fast": 12,
    "macd_slow": 26,
    "macd_signal": 9,

    # Configurações da Polymarket (via variáveis de ambiente)
    "polymarket": {
        "market_slug": os.environ.get("POLYMARKET_SLUG", ""),
        "series_id": os.environ.get("POLYMARKET_SERIES_ID", "10192"),
        "series_slug": os.environ.get("POLYMARKET_SERIES_SLUG", "btc-up-or-down-15m"),
        "auto_select_latest": os.environ.get("POLYMARKET_AUTO_SELECT_LATEST", "true").lower() == "true",
        "live_data_ws_url": os.environ.get("POLYMARKET_LIVE_WS_URL", "wss://ws-live-data.polymarket.com"),
        "up_outcome_label": os.environ.get("POLYMARKET_UP_LABEL", "Up"),
        "down_outcome_label": os.environ.get("POLYMARKET_DOWN_LABEL", "Down"),
    },

    # Configurações da Chainlink / Polygon (fallback on-chain)
    "chainlink": {
        "polygon_rpc_urls": (
            [u.strip() for u in os.environ.get("POLYGON_RPC_URLS", "").split(",") if u.strip()]
            or [
                # RPCs testados e confirmados funcionais (ordem de prioridade)
                "https://1rpc.io/matic",
                "https://polygon-bor-rpc.publicnode.com",
                "https://polygon.drpc.org",
                "https://rpc.ankr.com/polygon",
            ]
        ),
        "polygon_rpc_url": os.environ.get("POLYGON_RPC_URL", "https://1rpc.io/matic"),
        "polygon_wss_urls": [
            u.strip() for u in os.environ.get("POLYGON_WSS_URLS", "").split(",") if u.strip()
        ],
        "polygon_wss_url": os.environ.get("POLYGON_WSS_URL", ""),
        "btc_usd_aggregator": os.environ.get(
            "CHAINLINK_BTC_USD_AGGREGATOR",
            "0xc907E116054Ad103354f2D350FD2514433D57F6f"
        ),
    },

    # Configurações de proxy (lidas automaticamente das variáveis padrão de ambiente)
    "proxy": {
        "url": (
            os.environ.get("HTTPS_PROXY")
            or os.environ.get("https_proxy")
            or os.environ.get("HTTP_PROXY")
            or os.environ.get("http_proxy")
            or os.environ.get("ALL_PROXY")
            or os.environ.get("all_proxy")
            or None
        )
    },
}
