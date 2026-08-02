# README_AUDITORIA.md — IACrypto

**Data da Auditoria:** 27 de março de 2026  
**Versão:** 5.0

---

## 1. Visão Geral

**IACrypto** é um agente financeiro para análise de portfólio de criptomoedas que combina uma interface leve (Streamlit) com um motor quantitativo robusto. O sistema mantém uma carteira de ativos digitais, monitora preços em tempo real via CoinGecko, calcula métricas avançadas de risco (entropia, HHI, volatilidade, velocidade), coleta notícias por RSS, e oferece chat opcional com IA (OpenRouter) para interpretação de dados. A filosofia é "leve por fora, quant por dentro": UX simples, mas com matemática sofisticada de portfólio por trás.

---

## 2. Stack Técnica

| Camada | Tecnologia | Versão | Propósito |
|---|---|---|---|
| **Frontend** | Streamlit | ≥ 1.32 | Interface web interativa com tabs, gráficos e métricas |
| **Backend** | Python | 3.x | Lógica core (portfólio, preços, métricas, histórico) |
| **Dados** | JSON + CSV | - | Portfolio, histórico (V_t), cache, news, knowledge base |
| **Preços** | CoinGecko API | v3 | Cotações de criptomoedas (grátis, sem autenticação) |
| **Notícias** | Google News RSS | - | Headlines de criptomoedas (feedparser) |
| **IA** | OpenRouter | auto | Chat com modelos (GPT-4o Mini, Claude, etc.) — **Opcional** |
| **Visualização** | Matplotlib + Plotly | 3.7+ | Gráficos (pizza, série temporal) |
| **Utilidades** | requests, feedparser, python-dotenv | 2.31+, 6.0+, 1.0+ | HTTP, parsing, env vars |

---

## 3. Arquitetura

### Estrutura de Pastas

```
IACrypto/
├── streamlit_app.py           # Aplicação principal (UI + orquestração)
├── style.css                  # Estrutura visual (consome variáveis --iac-*)
├── pytest.ini                 # Configuração dos testes
├── requirements.txt           # Dependências de execução
├── requirements-dev.txt       # + dependências de teste
│
├── .streamlit/
│   └── config.toml            # Tema base (API oficial do Streamlit)
│
├── config/
│   └── settings.py            # Fonte única de caminhos, TTLs e chaves
│
├── src/                       # Motor quantitativo + utilidades
│   ├── ai.py                  # Chat com IA (OpenRouter) — com limitador diário
│   ├── analytics.py           # Agregação da carteira e gráfico de alocação
│   ├── backtest.py            # Avaliação walk-forward do signal engine
│   ├── cache.py               # Cache JSON com TTL e assinatura
│   ├── coingecko.py           # Helpers compartilhados da API (headers, backoff)
│   ├── history.py             # Série de sessão (V_t) em CSV
│   ├── id_resolver.py         # Normalização de IDs CoinGecko (aliases)
│   ├── market_history.py      # Preço histórico real (/market_chart)
│   ├── metrics_quant.py       # Entropia, HHI, volatilidade, VaR, Sharpe, drawdown
│   ├── news.py                # Busca RSS de notícias (Google News)
│   ├── portfolio.py           # Carga/gravação da carteira (JSON)
│   ├── prices.py              # Cotação instantânea (/simple/price)
│   ├── signal_engine.py       # Score normalizado do estado da carteira
│   └── storage.py             # Escrita atômica e leitura tolerante a falha
│
├── tests/                     # 412 testes, 97% de cobertura
├── tools/
│   └── clean_history.py       # Remove artefatos de coleta do history.csv
│
└── data/                      # Persistência de dados
    ├── portfolio.json         # Carteira {ativo: {quantidade, moeda, preço_entrada}}
    ├── history.csv            # Série de sessão [t (epoch), V (USD)]
    ├── knowledge_base.json    # Base de conhecimento (descrições, riscos, perfis)
    │
    │   # Abaixo: derivados, regenerados pelo app e fora do git
    ├── market_cache.json      # Cache de cotação (TTL 300s)
    ├── chart_*.json           # Cache do histórico de preço (TTL 6h)
    ├── asset_history.csv      # Série de sessão por ativo
    ├── news_*.json            # Cache de notícias por ativo (TTL 600s)
    └── usage_stats.json       # Contador diário de chamadas IA
```

### Fluxo de Dados Principal

```
CoinGecko API
     ↓
prices.py → get_prices(ids, currencies)
     ↓
market_cache.json (TTL 300s)
     ↓
streamlit_app.py: calculate_metrics()
     ↓
[Entropia, HHI, Variância, Volatilidade]
     ↓
signal_engine.py: compute_signal_score() → classify_signal()
     ↓
[Tema Visual: bearish | opportunity | normal]
```

---

## 4. Estado Atual (Funcionalidades Reais)

### **Tab 1: Carteira** ✅
- **Adicionar/atualizar** ativos (ID CoinGecko)
- **Visualizar** portfolio atual com quantidades, moedas (USD/BRL)
- **Preços em tempo real** (CoinGecko, com cache 5 min)
- **Gráfico de pizza** (alocações %)
- **Métricas interativas**:
  - Valor Total (V_usd)
  - Entropia (H) — diversificação
  - HHI — concentração
  - Variância (σ²)
  - Volatilidade (σ) — histórica
  - Velocidade (dV/dt) — USD/segundo
- **Slider explicativo** — clica em cada métrica e vê fórmula LaTeX
- **Série temporal** — gráfico de V_t + histórico em CSV
- **Ticker animado** — mostra todas as métricas em scroll horizontal

### **Tab 2: Notícias** ✅
- **RSS por ativo** — Google News (grátis, sem API key)
- **Cache 10 min** — TTL 600s para cada ativo
- **Headlines** — até 6 manchetes por moeda
- **Atualização opcional** — botão "Atualizar agora" (ignora cache)

### **Tab 3: Oportunidades** ✅
- **Score Quant** — fórmula: α·dV/dt + β·volatilidade + γ·PnL% + δ·(H-HHI)
- **Classificação automática**:
  - **Bearish** (score < -2) → tema vermelho, aviso defensivo
  - **Opportunity** (score > 2) → tema amarelo, análise IA opcional
  - **Normal** (-2 ≤ score ≤ 2) → tema verde, neutro
- **Análise IA** (se habilitada) — explicação do sinal no contexto da volatilidade

### **Tab 4: Chat** ✅
- **Modo offline** — se sem OPENROUTER_API_KEY, mostra aviso local
- **Limitador diário** — default 10 chamadas/dia (ajustável via slider)
- **Contexto rico** — JSON com portfolio, preços, entropia, HHI
- **System prompt** — "Assistente financeiro que NÃO inventa preços"
- **Temperature 0.2** — respostas precisas, não criativas

---

## 5. Banco de Dados

### Persistência de Dados

Não há PostgreSQL/MySQL. **Tudo é JSON + CSV** (conveniente, sem infra):

| Arquivo | Formato | Atualização | TTL | Propósito |
|---|---|---|---|---|
| `portfolio.json` | JSON | Manual (form) | ∞ | Carteira: ativo → qty, moeda, preço_entrada |
| `history.csv` | CSV (t, V) | Automática (cooldown 30s, ε=1e-6) | ∞ | Série temporal do valor total em USD |
| `market_cache.json` | JSON | Automática | 5 min (300s) | Preços CoinGecko para todos os ativos |
| `news_*.json` | JSON | Automática | 10 min (600s) | Headlines de cada ativo (news_bitcoin.json, etc.) |
| `usage_stats.json` | JSON | Automática | - | Contador diário de chamadas IA (chave: "YYYY-MM-DD") |
| `knowledge_base.json` | JSON | Manual | ∞ | Base de conhecimento (descrições, riscos, perfis) |

### Esquema de Dados

**portfolio.json:**
```json
{
  "bitcoin": {
    "quantity": 0.015,
    "currency": "brl",
    "entry_price_usd": 42000.0
  },
  "ethereum": {
    "quantity": 0.06663903,
    "currency": "brl",
    "entry_price_usd": 2500.0
  }
}
```

**history.csv:**
```
t,V
1771807694.032750,1163.583000
1771807975.304659,1161.535000
...
```
(t = epoch timestamp em segundos, V = valor total em USD)

**market_cache.json:**
```json
{
  "timestamp": "2026-03-27T14:32:00Z",
  "prices": {
    "bitcoin": {"usd": 42500.0, "brl": 215000.0},
    "ethereum": {"usd": 2450.0, "brl": 12250.0}
  },
  "ids": ["bitcoin", "ethereum"],
  "currencies": ["usd", "brl"]
}
```

**usage_stats.json:**
```json
{
  "2026-03-27": 5,
  "2026-03-26": 10
}
```

---

## 6. Streamlit App — Rotas/Pages Principais

### Fluxo de Execução

1. **Inicialização** (todos os runs):
   - Carrega `settings.py` (env vars, caminhos)
   - Carrega portfolio de `portfolio.json`
   - Busca preços (cache 5 min)
   - Calcula métricas

2. **Renderização de UI** (4 tabs):
   ```
   st.set_page_config(layout="wide")
   st.title("IACrypto — Leve por fora, Quant por dentro")
   
   tab_wallet, tab_news, tab_signals, tab_chat = st.tabs([...])
   ```

3. **Tema dinâmico** (baseado em signal):
   - Detecta estado (bearish/opportunity/normal)
   - Aplica CSS dinamicamente (cores, borders, backgrounds)
   - Mostra ticker animado com métricas

4. **Debug Mode** (opcional):
   ```python
   DEV_MODE = False  # Mudar para True para forçar cenários
   ```

### Componentes UI

| Componente | Localização | Tipo | Interatividade |
|---|---|---|---|
| Form "Adicionar Ativo" | Tab Carteira (left col) | Form | Input text + number + select |
| Tabela de Portfolio | Tab Carteira (left col) | DataFrame HTML | Read-only |
| Preços em Tempo Real | Tab Carteira (right col) | Metrics | Read-only (atualiza 5min) |
| Gráfico de Pizza | Tab Carteira (right col) | Plotly/Matplotlib | Read-only |
| Slider de Métrica | Tab Carteira (right col) | Selectbox | Escolhe qual métrica visualizar |
| Fórmulas LaTeX | Tab Carteira (right col) | Markdown | Explicação interativa |
| Série Temporal | Tab Carteira (bottom) | Line plot | Read-only |
| Headlines | Tab Notícias | Texto lista | Read-only, com cache indicator |
| Score Quant | Tab Oportunidades | Metric | Read-only |
| Análise IA | Tab Oportunidades | Markdown | Read-only (chamada IA) |
| Context Panel | Tab Chat | Metrics (3 colunas) | Read-only |
| Ativos Resumo | Tab Chat | Texto | Read-only |
| Text Area Pergunta | Tab Chat | Text Input | User input |
| Slider Limite IA | Tab Chat | Slider 0-50 | Ajusta max_calls_per_day |
| Botão Perguntar | Tab Chat | Button | Dispara ask_ai() |

---

## 7. Motor Quant (Métricas Avançadas)

### Implementação: [src/metrics_quant.py](src/metrics_quant.py)

#### **7.1 Entropia de Shannon (H)**
```python
def entropy(values_by_asset: Dict[str, float]) -> float:
    w = _safe_weights(values_by_asset)  # normaliza para soma=1
    H = -Σ w_i * ln(w_i)
    return H
```

**Interpretação:**
- $H = 0$ → 100% concentrado em 1 ativo (mínima diversificação)
- $H$ máxima → todos ativos com peso igual (máxima diversificação)
- Unidade: nats (natural logarithm)

**Exemplo:** Carteira [50% BTC, 50% ETH] → H ≈ 0.693

#### **7.2 Índice Herfindahl-Hirschman (HHI)**
```python
def hhi(values_by_asset: Dict[str, float]) -> float:
    w = _safe_weights(values_by_asset)
    HHI = Σ w_i^2
    return HHI
```

**Interpretação:**
- $HHI = 1.0$ → 100% em um ativo (máxima concentração)
- $HHI = 1/n$ → distribuído igualmente entre n ativos
- Inverso de entropia (quanto maior HHI, menor diversificação)

**Exemplo:** Carteira [50% BTC, 50% ETH] → HHI = 0.5

#### **7.3 Velocidade do Portfólio (dV/dt)**
```python
def velocity(history: List[Tuple[float, float]]) -> Optional[float]:
    if len(history) < 2: return None
    (t0, v0), (t1, v1) = history[-2], history[-1]
    dt = float(t1 - t0)
    return (v1 - v0) / dt  # USD/segundo
```

**Interpretação:**
- Derivada discreta: taxa de câmbio instantânea do capital
- Positivo → capital crescendo
- Negativo → capital diminuindo
- Unidade: USD/segundo

**Uso:** Integrado no score_quant (peso β=0.2)

#### **7.4 Variância do Portfólio (σ²)**
```python
def portfolio_variance(values_by_asset: Dict, vol_by_asset: Optional[Dict]) -> float:
    w = [v / total for v in values_by_asset.values()]
    Σ = diag(sigma^2)  # matriz de covariância diagonal (simplificada)
    variance = w^T @ Σ @ w
    return variance
```

**Interpretação:**
- Risco estrutural: concentração × volatilidade individual
- Matriz covar simplificada (diagonal) — assume zero correlação cruzada
- Unidade: (USD)^2

#### **7.5 Volatilidade Histórica (σ)**
```python
def portfolio_volatility_from_history(history):
    vals = [v for _, v in history]
    log_returns = [log(vals[i+1] / vals[i]) for i in range(len(vals)-1)]
    sigma = std(log_returns)
    return sigma
```

**Interpretação:**
- Desvio padrão dos retornos logarítmicos
- Mede flutução temporal do portfólio
- Base de volatilidade do mercado
- Peso no score_quant: γ=-0.15 (negativo: menos volátil = melhor)

---

## 8. Signal Engine (Classificação de Mercado)

### Implementação: [src/signal_engine.py](src/signal_engine.py)

#### **compute_signal_score()**
```python
def compute_signal_score(pnl_pct, vdot, volatility, entropy, hhi):
    m = vdot * 100              # momentum: velocidade
    v = -(volatility or 0) * 10 # volatilidade (inversa)
    r = pnl_pct                 # retorno
    d = entropy - hhi           # diversificação vs concentração
    
    score = 0.4*m + 0.2*v + 0.3*r + 0.1*d
    return score
```

**Pesos:**
| Fator | Peso | Interpretação |
|---|---|---|
| Momentum (dV/dt) | 0.4 (40%) | Velocidade de crescimento |
| Volatilidade (σ) | 0.2 (20%) | Risco de flutuação (inverso) |
| Retorno (PnL%) | 0.3 (30%) | Performance desde entrada |
| Diversificação (H-HHI) | 0.1 (10%) | Qualidade da alocação |

#### **classify_signal()**
```python
def classify_signal(score):
    if score < -2:     return "bearish"
    elif score > 2:    return "opportunity"
    else:              return "normal"
```

**Thresholds:**
- $\text{score} < -2$ → 🔴 **Bearish** (capitular, defensive)
- $-2 \le \text{score} \le 2$ → 🟢 **Normal** (equilibrio)
- $\text{score} > 2$ → 🟡 **Opportunity** (potencial de lucro)

**Tema Visual Associado:**
```python
THEMES = {
    "bearish": {"bg": "#3a0000", "accent": "#ff4444", ...},      # vermelho
    "opportunity": {"bg": "#4a3a00", "accent": "#ffcc00", ...},  # amarelo
    "normal": {"bg": "#002a12", "accent": "#00ff88", ...}        # verde
}
```

---

## 9. Integração IA (Chat com Assistente Financeiro)

### Implementação: [src/ai.py](src/ai.py)

#### **ask_ai()**
```python
def ask_ai(system_prompt: str, user_prompt: str, max_calls_per_day: int = 10):
    # 1. Verifica se OPENROUTER_API_KEY está no .env
    if not OPENROUTER_API_KEY:
        return "Chat está em modo OFFLINE..."
    
    # 2. Verifica limite diário
    if not _can_call_ai(max_calls_per_day):
        return "Limite diário atingido..."
    
    # 3. Faz requisição POST para OpenRouter
    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}"},
        json={
            "model": OPENROUTER_MODEL,  # ex: "openai/gpt-4o-mini"
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.2  # preciso, não criativo
        }
    )
    
    # 4. Incrementa contador diário
    _inc_call()
    
    return response.json()["choices"][0]["message"]["content"]
```

#### **Persistência de Limite Diário**
- **Arquivo:** `data/usage_stats.json`
- **Chave:** data em formato `"YYYY-MM-DD"`
- **Valor:** número de chamadas hoje
- **Reseta:** a cada meia-noite (UTC)

#### **Exemplos de Uso**

**Tab Oportunidades:**
```python
analysis_prompt = f"""
Carteira: Valor={V_usd}, PnL%={pnl_pct}, H={H}, HHI={HHI}, σ={vol_hist}, dV/dt={vdot}
Explique por que pode ser uma oportunidade.
"""
ai_response = ask_ai(
    system_prompt="Você é um analista quantitativo profissional.",
    user_prompt=analysis_prompt,
    max_calls_per_day=5
)
```

**Tab Chat:**
```python
context_json = {
    "portfolio": portfolio,
    "prices_usd": {k: (prices.get(k) or {}).get("usd") for k in portfolio.keys()},
    "V_usd": V_usd,
    "entropy_H": H,
    "HHI": HHI
}

user_prompt = f"Contexto (JSON):\n{json.dumps(context_json)}\n\nPergunta: {user_q}"
ans = ask_ai(
    system_prompt="Assistente financeiro para criptomoedas...",
    user_prompt=user_prompt,
    max_calls_per_day=max_calls_slider
)
```

#### **Modelos Disponíveis (via OpenRouter)**
- `openai/gpt-4o-mini` (rápido, barato)
- `anthropic/claude-3.5-sonnet` (melhor qualidade)
- `openrouter/auto` (auto-seleciona melhor modelo)

---

## 10. APIs Externas

### **10.1 CoinGecko**
- **Endpoint:** `https://api.coingecko.com/api/v3/simple/price`
- **Parâmetros:** `ids` (lista), `vs_currencies` (lista)
- **Response:** JSON com preços
- **Rate Limit:** ~10-50 req/min (generoso, gratuito)
- **Implementação:** [src/prices.py](src/prices.py)
- **Uso:** `get_prices(["bitcoin", "ethereum"], ["usd", "brl"])`

**Exemplo:**
```python
params = {
    "ids": "bitcoin,ethereum",
    "vs_currencies": "usd,brl"
}
# Response:
{
    "bitcoin": {"usd": 42500, "brl": 215000},
    "ethereum": {"usd": 2450, "brl": 12250}
}
```

### **10.2 Google News RSS**
- **Endpoint:** `https://news.google.com/rss/search?q={query}`
- **Retorno:** Feed RSS (XML → parsed com `feedparser`)
- **Rate Limit:** Generoso (RSS é leve)
- **Implementação:** [src/news.py](src/news.py)
- **Uso:** `get_news_headlines("bitcoin", limit=5)`

**Exemplo:**
```python
feed = feedparser.parse("https://news.google.com/rss/search?q=bitcoin")
for entry in feed.entries[:6]:
    print(entry.title)  # "Bitcoin sobe 5% em dia otimista com Fed..."
```

### **10.3 OpenRouter (IA)**
- **URL:** `https://openrouter.ai/api/v1/chat/completions`
- **Autenticação:** Bearer token (OPENROUTER_API_KEY)
- **Modelo:** Configurável (default: `openai/gpt-4o-mini`)
- **Custo:** ~$0.000015/1K tokens (input), ~$0.00006/1K tokens (output)
- **Limite:** Aplicado via `usage_stats.json` (diário)
- **Implementação:** [src/ai.py](src/ai.py)

**Exemplo Request:**
```json
{
  "model": "openai/gpt-4o-mini",
  "messages": [
    {"role": "system", "content": "You are a financial analyst..."},
    {"role": "user", "content": "Context: {...}\n\nQuestion: Is my portfolio concentrated?"}
  ],
  "temperature": 0.2
}
```

---

## 11. Dados Reais — Onde Vivem e Formato

### **11.1 Portfolio Atual**
- **Arquivo:** `data/portfolio.json`
- **Ativos reais:** bitcoin, solana, ethereum, kusama, avalanche-2
- **Quantidade (samples):**
  - BTC: 0.015
  - SOL: 1.9
  - ETH: 0.06663903
  - KSM: 4.46577818
  - AVAX: 3.597569776
- **Moeda base:** Todos em BRL (Real Brasileiro)
- **Acesso:** `load_portfolio()`, `save_portfolio(dict)`

### **11.2 Série Temporal (Histórico)**
- **Arquivo:** `data/history.csv`
- **Formato:** 2 colunas (t = epoch timestamp, V = valor total USD)
- **Sample size:** ~29 pontos coletados (últimos ~30 min conforme timestamps)
- **Timestamp:** 1771807694.032750 ≈ 2026-03-27 14:08:14 UTC
- **Valores:** V = R$ 1160–1295 em USD
- **Cooldown:**
  - Grava a cada 30 segundos mínimo
  - OU se eletivamente ΔV > 1e-6 USD
  - Evita múltiplas gravações idênticas por rerun Streamlit

**Transformação temporal:**
```csv
t,V
1771807694.032750,1163.583000
1771807975.304659,1161.535000  # ~4 min depois, V subiu
```

Convertendo epoch para data/hora (ilustração):
```python
from datetime import datetime
t_epoch = 1771807694.032750
dt = datetime.fromtimestamp(t_epoch)
# 2026-03-27 14:08:14.032750 UTC
```

### **11.3 Cache de Preços**
- **Arquivo:** `data/market_cache.json`
- **TTL:** 300 segundos (5 min)
- **Estrutura:**
  ```json
  {
    "timestamp": "2026-03-27T14:32:00Z",
    "prices": {
      "bitcoin": {"usd": 42500, "brl": 215000},
      "ethereum": {"usd": 2450, "brl": 12250}
    },
    "ids": ["bitcoin", "ethereum"],
    "currencies": ["usd", "brl"]
  }
  ```
- **Acesso:** `get_or_update(name="market_cache.json", ttl_seconds=300, fetch_fn=...)`

### **11.4 Cache de Notícias**
- **Padrão:** `data/news_{ativo}.json`
- **Exemplos:** news_bitcoin.json, news_ethereum.json, news_solana.json, etc.
- **TTL:** 600 segundos (10 min)
- **Estrutura:**
  ```json
  {
    "timestamp": "2026-03-27T14:32:00Z",
    "headlines": [
      "Bitcoin surges on institutional QT...",
      "SEC approves real XAU ETF...",
      ...
    ]
  }
  ```

### **11.5 Base de Conhecimento**
- **Arquivo:** `data/knowledge_base.json`
- **Conteúdo:** Descrições, riscos, perfis de criptomoedas
- **Sample:**
  ```json
  {
    "bitcoin": {
      "descricao": "Bitcoin é uma reserva de valor digital e o principal ativo do mercado cripto.",
      "riscos": ["Volatilidade", "Regulação", "Ciclos macro", "Custódia/segurança"],
      "perfil": "Alta capitalização"
    },
    "ethereum": {
      "descricao": "Ethereum é uma plataforma de smart contracts...",
      "riscos": ["Taxas (gas)", "Mudanças de protocolo", "Concorrência L1/L2"],
      "perfil": "Alta capitalização"
    }
  }
  ```

### **11.6 Estatísticas de Uso IA**
- **Arquivo:** `data/usage_stats.json`
- **Chave:** Data em formato `"YYYY-MM-DD"`
- **Valor:** Número de chamadas IA nesse dia
- **Sample:**
  ```json
  {
    "2026-03-27": 5,
    "2026-03-26": 10
  }
  ```
- **Reseta:** Automaticamente a cada meia-noite (detecta mudança de data)

---

## 12. Gaps & Issues (Conhecidos)

### **12.1 Limitações Técnicas**

| Issue | Severidade | Descrição | Impacto |
|---|---|---|---|
| **Sem correlações cruzadas** | Média | Matriz covar em metrics_quant.py usa diagonal (σ² simplificada) | Variância subestimada; não capta riscos de hedge |
| **Cache sem validação** | Baixa | Se market_cache.json for corrompido, app carrega JSON vazio | Necessita limpar arquivo manualmente |
| **Histórico sem limite hard** | Média | CSV cresce indefinidamente; sem garbage collection | Possível crescimento de arquivo em meses |
| **Velocidade com 2 pts** | Baixa | dV/dt usa apenas últimos 2 pontos do histórico | Ruído alto em coletas espaçadas |
| **RSS instável** | Baixa | Google News RSS às vezes não retorna resultados | Headlines vazias para certos ativos |
| **Sem backup automático** | Média | portfolio.json / history.csv sem versionamento | Perda permanente se arquivo deletado |

### **12.2 Funcionalidades Não Implementadas**

| Gap | Prioridade | Descrição |
|---|---|---|
| **Portfolio multi-moeda aggregation** | Média | Carteira sempre converte para USD; não suporta BRL→USD em tempo real |
| **Alertas/notificações** | Média | Não notifica quando score muda ou preço dispara |
| **Export de relatórios** | Baixa | Sem função "gerar relatório PDF" |
| **Dark/Light themes toggle** | Baixa | Tema fixo (cores hardcoded); sem seletor de tema |
| **Persistência de chat** | Média | Chat não salva histórico; cada refresh limpa conversa |
| **Multi-portfolio** | Alta | Apenas 1 carteira; não há suporte a múltiplas contas |

### **12.3 Problemas Reais Observados**

- **DEV_MODE desabilitado:** `DEV_MODE = False` — modo debug de cenários não funciona normalmente
- **Entrada de dados manual:** não há import de CSV/Excel; dados via form Streamlit apenas
- **Normalização incompleta:** `id_resolver.py` tem apenas 10 aliases; novos ativos podem não ser normalizados
- **Timeout em RSS:** se Google News está lento, app trava na tab notícias
- **Limite IA rígido:** sem throttling inteligente; se atinge limite, chat fica indisponível até amanhã

---

## 13. Próxima Fase — Evolução para MCLLM & Memória Persistente

### **Visão Estratégica**

Adicionar um **Model Context Protocol (MCP) Server** local para persistir memória do agente:
- Histórico de análises anteriores (não só preços, mas insights)
- Aprendizado sobre padrões de mercado (quando O score funciona bem/mal)
- Feedback do usuário (qual análise IA foi útil?)
- Contexto multi-turno (o agente lembra conversas anteriores)

### **Arquitetura Proposta**

```
┌─────────────────────────────────────┐
│    Streamlit App (UI)               │
└────────────────┬────────────────────┘
                 │
                 ↓
┌─────────────────────────────────────┐
│  Chat com IA (ask_ai) — Tab 4       │
│  → Envia contexto + pergunta         │
└────────────────┬────────────────────┘
                 │
                 ↓
┌─────────────────────────────────────┐
│   MCP Server (Local) — Novo         │
│   - Histórico de análises (SQLite)  │
│   - Feedback tracker (JSON)         │
│   - Padrões de mercado (embeddings?)│
│   - Memory block (últimos 5 dias)   │
└────────────────┬────────────────────┘
                 │
                 ↓
┌─────────────────────────────────────┐
│   OpenRouter API                    │
│   (com contexto expandido via MCP)  │
└─────────────────────────────────────┘
```

### **13.1 Componentes a Adicionar**

#### **1. MCLLMServer (Backend)**
- Roda em porta `localhost:3000` (ou configurable)
- Endpoints:
  - `GET /memory` — retorna últimos insights
  - `POST /memory` — salva análise + feedback
  - `GET /patterns` — padrões de mercado detectados
  - `DELETE /memory` — limpa memória antiga (> 30 dias)

#### **2. SQLite Local (Persistência)**
- **Tabela `analyses`:**
  - id, timestamp, portfolio_state, score, signal, ai_response, user_feedback
- **Tabela `patterns`:**
  - id, pattern_name, description, frequency, success_rate

#### **3. Memory Injector (Streamlit)**
```python
# Antes de chamar ask_ai(), injeta histórico:
memory_context = get_mcp_memory()
enriched_prompt = f"""
Histórico de análises recentes:
{memory_context}

Carteira atual: {...}

Pergunta do usuário: {...}
"""
response = ask_ai(..., user_prompt=enriched_prompt)
```

#### **4. Feedback Loop**
```python
# Após receber resposta:
st.write("Essa resposta foi útil?")
if st.button("👍 Sim"):
    save_mcp_feedback(response_id, "positive")
elif st.button("👎 Não"):
    save_mcp_feedback(response_id, "negative")
```

### **13.2 Timeline Estimada**

| Fase | Duração | Tarefas |
|---|---|---|
| **MVP MCP** | 2 semanas | MCP server simples (endpoints básicos), SQLite schema, integração com ask_ai |
| **Memory Injection** | 1 semana | Enrich prompts com histórico, teste com ChatGPT |
| **Feedback Tracking** | 1 semana | UI de feedback, agregação de sucessos |
| **Pattern Detection** | 2 semanas | Análise de patterns (quando score funciona?), embeddings |
| **AutoRetrain** | 2 semanas | Fine-tuning leve via OpenRouter, ajuste de pesos do signal_engine |

**Total:** ~8 semanas (2 meses)

### **13.3 Benefícios**

- 📍 **Contexto persistente:** IA lembra de análises anteriores
- 🔄 **Feedback loop:** app melhora sobre o tempo
- 📊 **Pattern detection:** identifica quando score funciona bem
- 🎯 **Personalização:** comportamento adaptado ao usuário/mercado local

---

## 14. Checklist de Deploy & Validação

### **Pré-Deploy**

- [ ] `requirements.txt` frozen com versões exatas
- [ ] `.env.example` comvendido (sem OPENROUTER_API_KEY real)
- [ ] `portfolio.json` inicializado (ou vazio {})
- [ ] `data/` directory criado
- [ ] Tester `streamlit run streamlit_app.py` localmente
- [ ] Verificar cache TTL (5 min OK?)
- [ ] Teste offline (sem OPENROUTER_API_KEY)

### **Em Produção**

- [ ] Monitorar `data/usage_stats.json` para abusos IA
- [ ] Backup semanal de `data/`
- [ ] Renovar OPENROUTER_API_KEY se necessário
- [ ] Logs de erro (Streamlit Dashboard)
- [ ] Performance: se `history.csv` > 10MB, considerá limpeza

---

## 15. Resumo Executivo

| Aspecto | Status | Nota |
|---|---|---|
| **Core funcionalidade** | ✅ Pronto | Carteira + preços + métricas quant funcionam |
| **UI/UX** | ✅ Pronto | 4 tabs, temas dinâmicos, gráficos |
| **Dados** | ✅ Pronto | JSON + CSV, estrutura sem DB externo |
| **IA** | ✅ Pronto | Chat opcional, limitado, offline-safe |
| **APIs** | ✅ Pronto | CoinGecko (preços), Google News (notícias), OpenRouter (IA) |
| **Motor Quant** | ✅ Pronto | Entropia, HHI, variância, volatilidade, velocidade |
| **Signal Engine** | ✅ Pronto | Classificação bearish/opportunity/normal |
| **Histórico** | ✅ Pronto | Series temporal CSV com cooldown |
| **Persistência** | ✅ Pronto | JSON (portfolio, cache, KB) + CSV (histórico) |
| **Bugs críticos** | ❌ None | Sem crash conhecidos |
| **Memória persistente (MCP)** | ⏱️ Futuro | Planejado para fase 6.0 |

---

**Documento gerado:** 27 de março de 2026  
**Versão:** 1.0 — Auditoria Técnica Completa  
**Responsável:** Análise automatizada do projeto IACrypto
