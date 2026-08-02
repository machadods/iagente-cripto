# IACrypto

Painel de análise de carteira de criptomoedas. Interface leve (Streamlit) com
motor quantitativo por baixo: preço histórico real, métricas de risco, livro-razão
de transações e comparação com benchmark.

Roda inteiro com APIs gratuitas e sem cadastro. A IA é opcional.

---

## O que ele faz

| Aba | Conteúdo |
|---|---|
| **Carteira** | Posições, preço médio, PnL aberto, alocação e contexto de cada ativo |
| **Transações** | Livro-razão de compras e vendas — origem de tudo que envolve custo |
| **Risco** | Volatilidade, drawdown, VaR/CVaR, Sharpe/Sortino/Calmar, correlação |
| **Comparação** | Carteira vs. Bitcoin buy & hold vs. cesta igualmente ponderada |
| **Notícias** | Manchetes por ativo (Google News RSS) |
| **Chat** | Interpretação dos números por LLM — opcional |

## O que ele **não** faz

Isto importa tanto quanto a lista acima:

- **Não prevê preço.** Nenhuma métrica na tela tenta antecipar o mercado.
- **Não recomenda operações.** Não existe sinal de compra ou venda.
- **Não conecta em corretora.** Nada é executado; as transações são digitadas.
- **Não é multiusuário.** Uma carteira, sem autenticação, dados locais.

Uma versão anterior tinha um "engine de oportunidades" que classificava a
carteira e sugeria momentos favoráveis. Ele foi medido contra um ano de preço
real e reprovou — correlação de postos **-0,24** em 30 dias, ou seja, apontava
ao contrário, e o estado "oportunidade" nunca ocorreu em 349 observações. Foi
removido em vez de maquiado. O histórico está em
[RELATORIO_CORRECOES.md](RELATORIO_CORRECOES.md).

---

## Instalação

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Requer Python 3.10+. Nenhuma chave de API é necessária para as funções
principais.

### Configuração opcional

Copie `.env.example` para `.env`. Tudo é opcional:

| Variável | Efeito |
|---|---|
| `OPENROUTER_API_KEY` | Habilita a aba Chat. Sem ela, o app roda offline. |
| `COINGECKO_API_KEY` | Chave Demo gratuita: eleva o limite de requisições. |
| `IACRYPTO_DATA_DIR` | Move a pasta de dados. |

Os limiares de alerta, TTLs de cache e horizonte histórico também são
configuráveis — veja `.env.example`.

---

## Como usar

**1. Registre suas transações** (aba Transações). As posições são *derivadas*
delas; você não digita saldo. Já tem uma carteira cadastrada? Existe um botão
para migrar.

**2. Consulte o risco** (aba Risco). Métricas calculadas sobre um ano de preço
real da CoinGecko, em base diária.

**3. Compare** (aba Comparação). `-30%` isolado não diz nada. Contra Bitcoin e
contra a cesta igual, diz.

---

## Como interpretar as métricas

**Máximo drawdown** — maior queda do pico ao vale. Mede perda real, não
oscilação. Atenção à assimetria: cair 50% exige subir 100% para voltar.

**Sharpe vs. Sortino** — retorno por unidade de risco. O Sharpe pune oscilação
para os dois lados; o Sortino, só para baixo. Em cripto o Sortino costuma dizer
mais, porque subir forte não é risco.

**VaR / CVaR 95% (1 dia)** — percentil empírico dos retornos diários, sem
premissa de normalidade. O VaR é a perda no pior dia entre 20; o CVaR é a média
dos dias piores que isso. Retornos de cripto têm caudas gordas, e o VaR
paramétrico subestimaria justamente os dias que importam.

**HHI e nº efetivo de ativos** — concentração. Cinco moedas com 90% em BTC dão
número efetivo perto de 1: no papel são cinco, na prática é uma.

**Correlação** — se todos os ativos andam juntos, um HHI baixo não protege. É a
diferença entre diversificação nominal e real.

**TWR vs. MWR** — o TWR mede o desempenho *da carteira*, neutralizando aportes,
e é o número comparável com um benchmark. O MWR (XIRR) mede o desempenho *do seu
dinheiro*, contando o timing dos aportes. Divergência entre os dois é informação
sobre timing, não erro de conta.

**Custo médio** — método de custo médio ponderado, o mesmo exigido pela Receita
Federal para apuração de ganho de capital.

`N/A` significa histórico insuficiente para o cálculo. É diferente de zero, e a
distinção é proposital.

---

## Fontes de dados

| Fonte | Uso | Custo | Cache |
|---|---|---|---|
| CoinGecko `/simple/price` | Cotação atual | grátis | 5 min |
| CoinGecko `/market_chart` | 1 ano de preço diário | grátis | 6 h |
| Google News RSS | Manchetes | grátis | 10 min |
| OpenRouter | Chat (opcional) | pago | limite diário |

O cache existe para respeitar o limite gratuito da CoinGecko (100 req/min).
Falha de rede degrada para o cache antigo em vez de derrubar a página.

---

## Estrutura

```
streamlit_app.py      # UI e orquestração — só desenha, não calcula
config/settings.py    # Caminhos, TTLs, limiares. Fonte única de verdade.
src/
  ledger.py           # Livro-razão: custo médio, PnL, TWR/MWR
  market_history.py   # Preço histórico real (/market_chart)
  metrics_quant.py    # Entropia, HHI, volatilidade, VaR, Sharpe, drawdown
  benchmark.py        # Comparação com BTC e cesta igual
  alerts.py           # Avisos descritivos sobre o estado atual
  analytics.py        # Agregação e gráfico de alocação
  knowledge.py        # Contexto editorial por ativo
  portfolio.py        # Carteira digitada (modo sem livro-razão)
  prices.py           # Cotação instantânea
  news.py             # RSS
  ai.py               # Chat via OpenRouter, com limite diário
  cache.py            # Cache com TTL e assinatura
  storage.py          # Escrita atômica
  coingecko.py        # Helpers de API compartilhados
  history.py          # Log de sessão (não alimenta risco)
tests/                # 504 testes
tools/clean_history.py
```

Toda a matemática mora em `src/` e é testada lá. `streamlit_app.py` orquestra e
desenha.

---

## Testes

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

Nenhum teste faz requisição de rede e nenhum toca a pasta `data/` real — uma
fixture `autouse` redireciona tudo para um diretório temporário.

Cobertura:

```bash
python -m pytest tests/ --cov=src --cov=config --cov-report=term-missing
```

---

## Limitações conhecidas

- **Uma carteira só**, sem autenticação. É uma ferramenta pessoal.
- **Preços em USD.** Outras moedas são só exibição; o motor calcula em dólar.
- **Sem staking, airdrops ou taxas de rede** no livro-razão — apenas compra e venda.
- **Custo médio, não FIFO.** Correto no Brasil; diferente em outras jurisdições.
- A **série projetada** (usada quando não há livro-razão) aplica as quantidades
  atuais a preços passados. Responde "como a alocação de hoje teria se
  comportado", não "quanto eu tinha". Com livro-razão, o app usa a série real.

---

## Aviso

Ferramenta de análise, não de aconselhamento. Os números descrevem o passado e o
estado atual. Nada aqui prevê o futuro nem constitui recomendação de
investimento.
