# Contexto do Projeto: Polymarket BTC 15m Assistant

Este documento serve como preâmbulo para contextualizar o agente de IA sobre o estado atual, arquitetura e histórico de decisões do projeto **Polymarket BTC 15m Assistant**.

## 1. Visão Geral do Projeto
O projeto é um assistente de trading automatizado focado exclusivamente no mercado "Bitcoin Up or Down - 15 Minutes" da Polymarket. Ele analisa o preço do BTC em tempo real, calcula indicadores técnicos, determina o regime de mercado e emite sinais de probabilidade (LONG/SHORT) com base em um modelo de *scoring* direcional.

O repositório original em JavaScript foi totalmente portado para **Python 3.11** e expandido com uma interface web (FastAPI), um módulo de backtest e um sistema de Paper Trading.

**Repositório GitHub:** `marcelolara-glitch/polymarket-btc-assistant` (Público)
**Branch Principal:** `main` (com proteção de branch exigindo Pull Requests)

## 2. Arquitetura e Componentes Principais

O projeto está estruturado de forma modular:

*   **`src/data/`**: Módulos de conexão com APIs externas.
    *   `binance.py`: Fonte primária de klines (OHLCV) de 1 minuto. **Nota importante:** Foi alterado para usar a API da **OKX** internamente para evitar o erro 451 (bloqueio geográfico) da Binance em servidores na nuvem.
    *   `polymarket.py`: Conexão com a API Gamma e CLOB da Polymarket para buscar o mercado ativo e as odds em tempo real.
    *   `chainlink.py`: Conexão via RPC da Polygon para buscar o preço de referência on-chain do BTC.
*   **`src/indicators/`**: Cálculos matemáticos puros (RSI, MACD, VWAP, Heiken Ashi).
*   **`src/engines/`**: O "cérebro" do robô.
    *   `regime.py`: Determina se o mercado está em TREND_UP, TREND_DOWN ou CHOP.
    *   `probability.py`: Calcula o *score* direcional combinando todos os indicadores e o regime.
    *   `edge.py`: Compara a probabilidade do modelo com as odds da Polymarket para calcular a vantagem matemática (*Edge*) e decidir se deve ENTRAR ou AGUARDAR.
*   **`web/`**: Interface de usuário.
    *   `server.py`: Servidor FastAPI que roda o loop de análise em background (paralelizado com `asyncio` para ciclo de ~3s) e serve a API.
    *   `templates/dashboard.html`: Dashboard em tempo real com polling a cada 5s (substituiu SSE por estabilidade), exibindo preços, indicadores, mercado ativo, Paper Trading e Console de Logs.
*   **`paper_trading/`**: Módulo de simulação de apostas.
    *   `engine.py`: Gerencia uma banca virtual (inicial de $1.000 USDC), registra ordens em um banco SQLite local (`paper_trading/data/paper_trading.db`) e calcula PnL.
*   **`backtest/`**: Módulo de validação histórica.
    *   `extract_data.py` e `run_backtest.py`: Baixa dados históricos e simula o modelo. O último backtest (30 dias, 2.880 mercados) mostrou um **Win Rate de 70.8%** na fase MID com confiança ≥ 60%.
*   **`src/utils/logger.py`**: Sistema de logging estruturado com rotação diária (`logs/app.log` para sistema, `logs/decisions.log` para cálculos detalhados) e buffer em memória para o dashboard.

## 3. Histórico de Decisões e Correções Críticas

1.  **Migração JS -> Python:** Realizada para facilitar a evolução futura com agentes de IA e bibliotecas de análise de dados.
2.  **Bloqueio da Binance (Erro 451):** A API da Binance bloqueava o IP do servidor (Singapura). A fonte de dados de klines foi trocada para a **OKX**, mantendo a interface do módulo `binance.py` intacta para não quebrar o resto do código.
3.  **Proteção de Branch:** O repositório foi tornado **Público** para permitir o uso de regras de proteção de branch na conta gratuita do GitHub. **Regra de Ouro:** Todas as alterações de código devem ser feitas em branches separadas (ex: `feature/nome-da-feature`) e submetidas via Pull Request para a `main`.
4.  **Performance do Ciclo:** O loop de análise sequencial levava ~13s. Foi refatorado com `asyncio.gather` no `server.py` para rodar as chamadas HTTP em paralelo, reduzindo o ciclo para ~3s.
5.  **Price to Beat:** O mercado BTC 15m não tem um *strike price* fixo na API. O "Price to Beat" exibido no dashboard é o preço de abertura do candle de 1 minuto da OKX no exato `eventStartTime` do mercado, simulando o comportamento da Chainlink.
6.  **Logging:** Implementado logging extensivo (nível DEBUG) nos motores de probabilidade e edge para permitir auditoria completa de cada decisão tomada pelo robô.

## 4. Próximos Passos Planejados

O sistema atual está rodando em ambiente de testes (servidor efêmero) com o Paper Trading ativo. Os próximos passos lógicos para a evolução do projeto são:

1.  **Deploy em Produção:** Hospedar o servidor FastAPI em um serviço de nuvem 24/7 (ex: Render.com) para que o Paper Trading possa acumular dados reais ao longo de dias/semanas.
2.  **Otimização de Parâmetros:** Usar os dados do backtest e os logs de decisão para ajustar os pesos dos indicadores e melhorar o Win Rate.
3.  **Integração de Trading Real:** Após validação do Paper Trading, implementar a conexão com uma carteira Polygon real via chave privada para assinar e enviar ordens diretamente ao CLOB da Polymarket.

---
*Instrução para o Agente: Ao iniciar a conversa, confirme o recebimento deste contexto e pergunte ao usuário qual dos próximos passos ele deseja atacar primeiro, ou se há uma nova demanda.*
