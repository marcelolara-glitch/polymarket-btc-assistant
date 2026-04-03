# Polymarket BTC 15m Assistant (Python Edition)

Este é um assistente de trading em tempo real para os mercados **"Bitcoin Up or Down" de 15 minutos** na plataforma Polymarket.

O projeto foi originalmente desenvolvido em JavaScript e **portado integralmente para Python** para facilitar a evolução, manutenção e integração com agentes de Inteligência Artificial e modelos de Machine Learning.

## Funcionalidades

O assistente combina múltiplas fontes de dados e indicadores técnicos para fornecer uma previsão direcional (LONG/SHORT) a cada segundo:

*   **Integração Polymarket:** Seleção automática do mercado ativo, preços UP/DOWN e liquidez via Gamma API e CLOB API.
*   **Preço em Tempo Real:** Conexão WebSocket com o feed Chainlink da Polymarket (o mesmo exibido na UI oficial).
*   **Fallback On-Chain:** Caso o WebSocket falhe, o sistema busca o preço do BTC/USD diretamente do contrato Chainlink na rede Polygon via RPC.
*   **Referência Spot:** Conexão WebSocket com a Binance para o preço spot do BTCUSDT.
*   **Análise Técnica (TA):** Cálculo em tempo real de Heiken Ashi, RSI, MACD, VWAP e Delta de preço (1m/3m).
*   **Motor de Decisão:** Algoritmo de *scoring* que avalia os indicadores, ajusta a probabilidade com base no tempo restante do mercado e calcula o *edge* (vantagem estatística) contra as *odds* da Polymarket.

## Arquitetura para Agentes de IA

A estrutura do projeto foi desenhada para ser modular e facilmente compreensível por agentes de IA (como GPT-4, Claude, etc.):

*   `src/config.py`: Configurações centrais e variáveis de ambiente.
*   `src/data/`: Módulos de conexão com APIs externas (Binance, Polymarket, Chainlink).
*   `src/indicators/`: Implementação matemática pura dos indicadores técnicos (RSI, MACD, VWAP, Heiken Ashi). **Ideal para a IA adicionar novos indicadores (ex: Bollinger Bands, ATR).**
*   `src/engines/`: Motores lógicos.
    *   `probability.py`: Transforma os indicadores em um *score* direcional. **Aqui a IA pode implementar modelos preditivos complexos.**
    *   `edge.py`: Compara a previsão com o mercado e decide a entrada.
    *   `regime.py`: Classifica o estado do mercado (Tendência, Lateral, etc.).
*   `main.py`: Loop principal que orquestra a coleta de dados, chama os motores e renderiza o painel no terminal.

## Requisitos

*   Python 3.10 ou superior
*   Gerenciador de pacotes `pip`

## Instalação e Execução

1. **Clone o repositório:**
   ```bash
   git clone https://github.com/SEU_USUARIO/polymarket-btc-assistant.git
   cd polymarket-btc-assistant
   ```

2. **Crie um ambiente virtual (recomendado):**
   ```bash
   python -m venv venv
   source venv/bin/activate  # No Windows: venv\Scripts\activate
   ```

3. **Instale as dependências:**
   ```bash
   pip install -r requirements.txt
   ```

4. **(Opcional) Configure as variáveis de ambiente:**
   Copie o arquivo de exemplo e edite conforme necessário:
   ```bash
   cp .env.example .env
   ```
   *Nota: O assistente funciona perfeitamente com as configurações padrão sem precisar do arquivo `.env`.*

5. **Execute o assistente:**
   ```bash
   python main.py
   ```

## Configuração Avançada (Fallback Chainlink)

Para garantir estabilidade caso a API da Polymarket fique instável, é altamente recomendável configurar RPCs da rede Polygon no seu arquivo `.env`:

```env
POLYGON_RPC_URL=https://polygon-rpc.com
POLYGON_RPC_URLS=https://polygon-rpc.com,https://rpc.ankr.com/polygon
```

## Suporte a Proxy

O assistente suporta proxies HTTP(S) e SOCKS5 nativamente através das variáveis de ambiente padrão do sistema operacional:

```env
HTTPS_PROXY=http://usuario:senha@host:porta
ALL_PROXY=socks5://usuario:senha@host:porta
```

## Aviso Legal

Este software é fornecido apenas para fins educacionais e de pesquisa. **Não constitui aconselhamento financeiro.** O uso de bots e assistentes de trading envolve riscos significativos de perda de capital. Use por sua própria conta e risco.
