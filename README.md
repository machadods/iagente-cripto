# 💹 IACrypto — Análise Quantitativa de Carteira Cripto

Painel de análise de portfólio de criptomoedas. Interface leve (Streamlit) com
motor quantitativo por baixo: preço histórico real, métricas de risco,
livro-razão de transações e comparação com benchmark.

Roda inteiro com APIs gratuitas e sem cadastro. A IA é opcional.

---

## Contexto

O mercado de cripto é saturado de ferramentas que prometem sinais de compra e
venda. O IACrypto vai na direção oposta: ele mede o que **já aconteceu** com a
sua carteira, com rigor, e diz o que não sabe.

A tese é que o investidor pessoa física raramente tem resposta para as
perguntas que decidem alguma coisa:

- Quanto eu **realmente** paguei, somando todas as compras?
- Quanto do meu resultado já foi **realizado** e quanto ainda é papel?
- Minha carteira está **concentrada** sem eu ter decidido isso?
- Eu fui melhor ou pior do que simplesmente **ter comprado Bitcoin**?

Nenhuma dessas exige prever o futuro. Todas exigem dado correto e conta certa.

## Caso de uso

**Problema:** quem investe em cripto costuma não ter visão consolidada da
carteira, nem base de custo confiável, nem referência para julgar o próprio
desempenho.

**Fluxo típico:**

1. Registrar compras e vendas na aba **Transações** — as posições são derivadas
   daí, não digitadas.
2. Consultar risco e concentração na aba **Risco**.
3. Comparar com Bitcoin e com uma cesta igualmente ponderada na aba
   **Comparação**.
4. Opcionalmente, pedir à IA para interpretar os números já calculados.

**Persona e tom:** analítico e direto. O app não usa linguagem de urgência, não
colore a tela conforme o humor do mercado e não sugere operações.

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
carteira e sinalizava momentos favoráveis. Ele foi medido contra um ano de
preço real e **reprovou**: correlação de postos **−0,24** no horizonte de 30
dias — ou seja, apontava ao contrário — e o estado "oportunidade" nunca ocorreu
em 349 observações. Foi removido em vez de maquiado.

O registro completo está em [RELATORIO_CORRECOES.md](RELATORIO_CORRECOES.md).

---

## Arquitetura

**Entrada**
- `data/transactions.csv` — livro-razão (fonte de verdade das posições)
- CoinGecko `/simple/price` — cotação atual
- CoinGecko `/market_chart` — 1 ano de preço diário por ativo
- Google News RSS — manchetes

**Processamento**
- Consolidação por **custo médio ponderado** (método da Receita Federal)
- Reconstrução da série histórica de valor com as posições de cada data
- Métricas de estrutura (entropia, HHI, nº efetivo de ativos, variância)
- Métricas temporais (volatilidade anualizada, drawdown, VaR/CVaR, Sharpe,
  Sortino, Calmar, TWR, MWR)
- Comparação contra benchmarks normalizados na mesma base

**Saída**
- Painel com posições, risco, comparação e avisos
- Gráficos de alocação, drawdown e desempenho relativo
- Interpretação opcional por LLM, restrita aos dados já calculados

**Segurança do dado:** a IA recebe apenas números que o app já computou. Ela não
calcula métrica, não busca preço e é instruída a não inventar valor nem
recomendar operação. Falha de rede degrada para cache antigo em vez de derrubar
a página.

---

## Base de conhecimento

| Arquivo | Conteúdo |
|---|---|
| `data/transactions.csv` | Compras e vendas — deriva posições, custo médio e PnL |
| `data/portfolio.json` | Moeda de exibição por ativo (e carteira, no modo sem livro-razão) |
| `data/knowledge_base.json` | Contexto editorial por ativo: descrição, riscos, perfil |
| `data/chart_*.json` | Cache do histórico de preço (6 h) |
| `data/market_cache.json` | Cache de cotação (5 min) |
| `data/history.csv` | Log de sessão — **não** alimenta nenhuma métrica de risco |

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

Limiares de alerta, TTLs de cache e horizonte histórico também são
configuráveis — veja `.env.example`.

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
  history.py          # Log de sessão
tests/                # 504 testes
tools/clean_history.py
```

Toda a matemática mora em `src/` e é testada lá. `streamlit_app.py` orquestra e
desenha.

---

## Testes e avaliação

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

**504 testes, 96% de cobertura.** Nenhum faz requisição de rede e nenhum toca a
pasta `data/` real — uma fixture `autouse` redireciona tudo para um diretório
temporário.

Critérios que a suíte cobre explicitamente:

- **Precisão das métricas** — cada fórmula tem teste com valor conhecido.
- **Honestidade do resultado** — `None` quando falta dado, nunca `0.0` disfarçado.
- **Resiliência** — API fora do ar, JSON corrompido, pasta ausente, rate limit.
- **Ausência de previsão** — um teste estrutural falha se qualquer alerta usar
  linguagem preditiva.
- **Ausência de vazamento no backtest** — ruído puro não pode produzir
  correlação alta.

---

## Limitações conhecidas

- **Uma carteira só**, sem autenticação. É uma ferramenta pessoal.
- **Preços em USD.** Outras moedas são só exibição; o motor calcula em dólar.
- **Sem staking, airdrops ou taxas de rede** no livro-razão — apenas compra e venda.
- **Custo médio, não FIFO.** Correto no Brasil; diferente em outras jurisdições.
- Sem livro-razão, o app usa uma **série projetada** — quantidades atuais
  aplicadas a preços passados. Responde "como a alocação de hoje teria se
  comportado", não "quanto eu tinha".

---

## Pitch

Todo aplicativo de cripto promete a mesma coisa: sinais, oportunidades, o
momento certo de comprar. O IACrypto nasceu tentando fazer isso — e o indicador
foi testado contra um ano de dados reais. Ele errava. Pior: errava de forma
sistemática, apontando na direção oposta do que acontecia depois.

O indicador foi apagado. O que sobrou é a parte que funciona.

Porque a pergunta que realmente importa não é "o que vai acontecer". É: **eu
estou indo bem?** E essa quase ninguém responde direito. O investidor sabe o
saldo, mas não sabe quanto pagou. Vê que caiu 30%, mas não sabe se o mercado caiu
40%. Tem cinco moedas e acha que está diversificado, sem perceber que três quartos
do dinheiro estão em uma só.

O IACrypto responde exatamente isso. Ele reconstrói o custo real a partir das suas
transações, mede risco com preço histórico de verdade — drawdown, VaR, Sortino — e
coloca o seu resultado lado a lado com o de ter simplesmente comprado Bitcoin e
não ter feito mais nada.

Às vezes a resposta é desconfortável. Numa carteira real analisada durante o
desenvolvimento, o painel antigo exibia Sharpe de 1,99; o cálculo correto era
**−0,97**, com 75% do patrimônio num único ativo e desempenho abaixo do BTC.
Nenhuma dessas informações estava visível antes.

É esse o produto: não um consultor que adivinha o mercado, mas um instrumento que
mede sem lisonjear. Em um setor onde quase toda ferramenta tem incentivo para
empolgar o usuário, um painel que insiste em dizer a verdade — inclusive quando a
verdade é ruim — é o diferencial.

---

## Aviso

Ferramenta de análise, não de aconselhamento. Os números descrevem o passado e o
estado atual. Nada aqui prevê o futuro nem constitui recomendação de
investimento.
