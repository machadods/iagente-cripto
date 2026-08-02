# Relatório de Auditoria e Correções — IACrypto

**Data:** 1 de agosto de 2026
**Resultado:** 27 defeitos corrigidos, 5 melhorias estruturais, 504 testes, 96% de cobertura

> **Três rodadas.** Seções 1–7: auditoria e correção de defeitos. Seção 8:
> troca da fonte de dados de risco e validação empírica do signal engine
> (que **falhou**). Seção 9: capacidade nova — livro-razão, benchmark,
> alertas descritivos.

---

## Sumário

O `README_AUDITORIA.md` anterior classificava o projeto como **"Bugs críticos: ❌ None"**.
A auditoria encontrou 8 defeitos que corrompiam dados ou derrubavam o app, e
4 métricas que exibiam números incorretos como se fossem válidos.

Cada item abaixo foi reproduzido empiricamente antes de ser corrigido, e cada
correção tem teste de regressão.

---

## 1. Defeitos críticos

### 1.1 Caminhos relativos: o app perdia todos os dados fora da raiz

Cada módulo definia seu próprio caminho relativo (`Path("data")`,
`os.path.join("data", "portfolio.json")`). Caminho relativo depende do
diretório de onde o processo foi iniciado.

Reproduzido a partir de outra pasta:

```
read_history()   -> 0 pontos    (esperado: 208)
load_portfolio() -> {}          (esperado: 5 ativos)
```

Sem erro nenhum — carteira vazia e histórico apagado, silenciosamente.

**Correção:** `config/settings.py` virou fonte única de verdade, com caminhos
absolutos derivados da localização do próprio arquivo. Override via
`IACRYPTO_DATA_DIR`.

### 1.2 Falha da CoinGecko derrubava a página inteira

`prices.py` chamava `response.raise_for_status()` e deixava a exceção subir.
Como o Streamlit executa isso no topo do script, um HTTP 429 (rate limit) —
esperado no plano gratuito — trocava a aplicação por um traceback.

**Correção:** erros viram `PriceFetchError`; 429 e 5xx são reprocessados com
backoff exponencial respeitando `Retry-After`; o cache serve dados antigos como
fallback; a UI mostra um aviso e continua funcionando.

### 1.3 Aba de notícias travava o app

`feedparser.parse(url)` faz o download por conta própria e **não aceita
timeout**. Google News lento = app pendurado.

**Correção:** download via `requests` com timeout, e o feedparser só recebe os
bytes. Além disso a query passou a ser escapada (antes ia crua na URL) e os IDs
CoinGecko viram termos legíveis (`avalanche-2` → `Avalanche AVAX`).

### 1.4 Cache ignorava mudanças na carteira

`get_or_update` só olhava o TTL. Ao adicionar um ativo, o app servia o payload
antigo por até 5 minutos — sem preço para o ativo novo e sem aviso.

**Correção:** o cache guarda a assinatura do que foi pedido (ids + moedas) e se
invalida sozinho quando o pedido muda.

### 1.5 Alias `matic` apontava para um ID inexistente

O mapa tinha `"matic": "polygon"`. Confirmado contra a API real:

```
GET /simple/price?ids=polygon,matic-network,polygon-ecosystem-token,bitcoin
-> {"matic-network":{...}, "polygon-ecosystem-token":{...}, "bitcoin":{...}}
```

`polygon` simplesmente não existe. A CoinGecko **omite IDs inválidos em
silêncio**, sem retornar erro — então o ativo aparecia sem preço e ninguém
descobria a causa.

**Correção:** `matic` → `matic-network`, `pol` → `polygon-ecosystem-token`.
Mapa ampliado de 13 para 48 apelidos, com teste garantindo que nenhum destino
seja inválido. A UI passou a listar explicitamente os ativos sem cotação.

### 1.6 Escrita não atômica corrompia o estado

`save_portfolio`, `save_cache` e o contador de IA gravavam com `write_text`
direto. Crash no meio da escrita — e o Streamlit reinicia o script o tempo
todo — deixava o JSON truncado e irrecuperável. `save_portfolio` também não
criava `data/`, então o primeiro cadastro num clone limpo quebrava com
`FileNotFoundError`.

**Correção:** `src/storage.py` com escrita atômica (tmp + `os.replace` + fsync)
usada por todos os módulos de persistência.

### 1.7 Chave de API vazava na mensagem de erro

Encontrado pelo próprio teste que eu escrevi para o comportamento que o
comentário do código prometia. Provedores de LLM ecoam o request no corpo do
erro, incluindo o header `Authorization`, e a mensagem ia direto para a tela.

**Correção:** função `_redact` remove a chave configurada e qualquer token no
formato `sk-*` / `CG-*` antes de exibir.

### 1.8 Botão "Atualizar agora" nunca funcionou

O botão era criado dentro de `if elapsed >= 10:`, e `last_prompt` era resetado
**antes** de renderizá-lo. No rerun disparado pelo clique a condição era falsa,
o widget não era recriado, e o clique se perdia. Bug clássico de Streamlit.

**Correção:** botão movido para a sidebar, sempre presente. A limpeza usa
`clear_cache()` em vez de gravar `{"timestamp": "1970-01-01"}`, que deixava um
payload sem a chave `prices`.

---

## 2. Métricas que exibiam números errados

### 2.1 "Variância (σ²)" era o HHI com outro nome

```
hhi       = 0.38
variance  = 0.38     <- idênticos, sempre
```

`portfolio_variance` com `vol_by_asset=None` faz Σ virar a identidade, e
`wᵀ I w` é exatamente `Σ wᵢ²` — a definição do HHI. A UI mostrava as duas como
métricas distintas.

**Correção:** o app agora grava histórico **por ativo** (`data/asset_history.csv`),
estima σᵢ real e monta a matriz de covariância completa. Com isso σ² passa a
capturar correlação entre ativos — inclusive hedge, que Σ diagonal não enxerga.
Quando não há histórico suficiente, a UI declara a limitação em vez de fingir.

Também corrigido: `portfolio_variance` não clampava valores negativos (devolvia
5.0 onde o HHI dava 1.0).

### 2.2 PnL sempre 0,00% — e o `portfolio.json` real não tinha base de custo

```
bitcoin:     keys=['quantity', 'currency']
solana:      keys=['quantity', 'currency']
...
invested_usd = 0.0  ->  pnl_pct sempre 0.0
```

Nenhum ativo tinha `entry_price_usd`. A causa: o formulário **regravava** esse
campo com a cotação do momento a cada edição, então qualquer ajuste de
quantidade destruía a base de custo.

**Correção:** `upsert_asset` preserva a base existente; o campo é editável no
formulário; e `pnl_pct` devolve `None` (exibido como "—") quando a base é
desconhecida, em vez de 0,00% — que parecia um resultado válido.

### 2.3 Volatilidade e VaR implausíveis

Rodando contra os dados reais:

```
Volatilidade (a.a.) = 16867.15%
CVaR 95% (1 dia)    = -840.87%      <- perder 8x o patrimônio em um dia
```

Duas causas, ambas nos dados de produção:

**(a) Amplificação por √Δt.** O app grava quando o usuário interage: 83 pares
com Δt < 60 s, o menor com 0,5 ms. Mas o preço de origem só muda a cada
`MARKET_CACHE_TTL` (5 min) — então uma variação vista em 18 s não é difusão de
18 s, é o cache tendo expirado. Escalar por √Δt amplificava por 68x:

```
r=+1.504077  dt=18.752s  -> +10209.34%/dia
```

**(b) Valores parciais gravados como reais.** Quando a API respondia pela
metade, o app somava só os ativos que voltaram:

```
1296.99 -> 0.00    em 170.8s
1295.62 -> 906.93 -> 259.12 -> 1286.66    em ~80s
```

**Correção (a):** a série é reamostrada numa grade regular (LOCF) antes de
qualquer cálculo de retorno. Com Δt uniforme, a conversão para volatilidade
anualizada é um fator único e conhecido. O passo da grade **nunca fica mais
fino que a amostragem real** — reamostrar para mais fino injeta retornos zero e
faz o VaR ler 0,00% para uma carteira que oscilou 25%, o que é pior que não
calcular.

**Correção (b):** o app só grava um ponto quando há cotação para **todos** os
ativos.

Resultado com os mesmos dados:

| Métrica | Antes | Depois |
|---|---|---|
| Volatilidade (a.a.) | 16.867,15% | **12,99%** |
| CVaR 95% (1 dia) | -840,87% | **-0,01%** |
| Sharpe | 0,00 | **1,99** |

### 2.4 Score do signal engine dominado por ruído

A fórmula somava grandezas cruas de escalas incompatíveis:

```
score = 0.4·(dV/dt · 100) + 0.2·(-σ · 10) + 0.3·PnL% + 0.1·(H - HHI)
```

Medido:

```
dV/dt = 1.25 USD/s (par de 0.4s)  ->  score 50.04  ->  "opportunity"
```

Numa escala cuja fronteira era ±2. E o PnL cru decidia sozinho: +7% já
classificava como oportunidade, independentemente de risco.

```
pnl= -7%  -> score -2.055 -> bearish
pnl= +7%  -> score +2.145 -> opportunity
```

Havia ainda um erro dimensional: `dV/dt` é absoluto (USD/s), então uma carteira
de US$ 1 milhão sempre "ganha mais por segundo" que uma de US$ 100 sem estar
melhor. E `H - HHI` somava entropia (cresce com `ln n`, sem limite) com HHI (em
`[0,1]`), então o termo aumentava só por haver mais ativos.

**Correção:** cada componente é normalizado (momentum relativo ao patrimônio em
%/hora; volatilidade anualizada; entropia normalizada por `ln n`) e achatado com
`tanh` para `[-1, 1]`. Score em `[-10, 10]`, pesos somando 1, nenhum termo capaz
de dominar. A UI mostra a decomposição.

---

## 3. Outros defeitos corrigidos

| # | Defeito | Correção |
|---|---|---|
| 1 | Um único `V=0` no histórico apagava a volatilidade de toda a série (`if np.any(values <= 0): return None`) | Filtragem ponto a ponto |
| 2 | Timestamps não-monotônicos (Δt mínimo = **-0,00s**) zeravam a velocidade | Série ordenada na leitura; gravação garante monotonicidade |
| 3 | `history.csv` crescia sem limite (138 de 207 linhas eram duplicatas) | Poda automática em `HISTORY_MAX_ROWS` |
| 4 | `append_value` lia o CSV inteiro a cada rerun para ver 1 linha | Leitura só do fim do arquivo |
| 5 | LaTeX renderizava como bloco de código (markdown indentado com `\[...\]`) | `st.latex()` + `textwrap.dedent` |
| 6 | `###Valor Total` sem espaço não virava título | Corrigido |
| 7 | Opções de moeda vinham das moedas já cadastradas — impossível usar uma nova | Lista fixa em `SUPPORTED_CURRENCIES` |
| 8 | `calculate_metrics` usava `data["quantity"]` → `KeyError` | Acesso tolerante |
| 9 | "Sem cotação" e "vale zero" apareciam iguais na tela | Campo `has_price` + aviso explícito |
| 10 | Figuras matplotlib não fechadas (vazamento por rerun) | `clear_figure=True` + `plt.close` |
| 11 | `datetime.utcnow()` deprecado, devolvia datetime ingênuo | `datetime.now(timezone.utc)` |
| 12 | `score`/`ticker` liam histórico anterior ao ponto recém-gravado | Pipeline único, grava antes de ler |
| 13 | `config/settings.py` dizia `openrouter/auto`, `src/ai.py` dizia `openai/gpt-4o-mini` | Fonte única |
| 14 | `simulate_gbm_paths` entregava um passo a menos que o pedido | Shape `(steps+1, n_sims)` + `seed` |
| 15 | `pandas` e `numpy` importados mas ausentes do `requirements.txt` | Declarados |
| 16 | `use_container_width` removido do Streamlit após 2025-12-31 | Migrado para `width="stretch"` |
| 17 | `usage_stats.json` crescia para sempre | Poda por `AI_USAGE_RETENTION_DAYS` |
| 18 | `load_portfolio` sem encoding explícito (cp1252 no Windows) | UTF-8 |

---

## 4. Melhorias implementadas

Baseadas no que a literatura de portfólio cripto trata como obrigatório —
notadamente que **máximo drawdown é medida mandatória**, e que Sharpe sozinho
engana em ativos assimétricos.

**Nova aba "Risco":**

- **Máximo drawdown** e curva submarina — mede perda real, não oscilação
- **Sharpe / Sortino / Calmar** — Sortino pune só a volatilidade de baixa, o
  que importa em cripto porque subir não é risco
- **VaR e CVaR históricos (95%, 1 dia)** — percentil empírico, sem premissa de
  normalidade; retornos de cripto têm caudas gordas e o VaR paramétrico
  subestimaria exatamente os dias que importam
- **Matriz de correlação entre ativos** — HHI baixo não protege se todos os
  ativos caem juntos
- **Volatilidade anualizada por ativo**
- **Entropia normalizada** (`H/ln n`, em `[0,1]`) e **número efetivo de ativos**
  (`1/HHI`) — a carteira real tem 5 ativos mas número efetivo **1,71**

**Robustez:**

- Detecção de artefatos de coleta (`detect_anomalies`) com aviso na UI
- `tools/clean_history.py` — limpeza com prévia por padrão e backup automático
- Chave Demo gratuita da CoinGecko suportada (eleva o rate limit)
- Remoção de ativo pela UI
- Sidebar de diagnóstico (idade do cache, pontos no histórico, uso de IA)
- Toda a configuração exposta por variáveis de ambiente

**Anualização em base 365 dias**, não 252: cripto negocia 24/7.

---

## 5. Testes

```
370 passed in 17.91s

Name                   Stmts   Miss  Cover
------------------------------------------
config/settings.py        49      3    94%
src/ai.py                 89      2    98%
src/analytics.py          72      1    99%
src/cache.py              77      2    97%
src/history.py           158      6    96%
src/id_resolver.py        19      0   100%
src/metrics_quant.py     326     15    95%
src/news.py               37      0   100%
src/portfolio.py          86      1    99%
src/prices.py             84      0   100%
src/signal_engine.py      73      1    99%
src/storage.py            50      2    96%
------------------------------------------
TOTAL                   1120     33    97%
```

Antes: nenhum teste.

Características da suíte:

- **Nenhum teste toca a rede.** `requests` é dublado em `prices`, `news` e `ai`.
- **Nenhum teste toca `data/`.** Uma fixture `autouse` redireciona
  `settings.DATA_DIR` para um `tmp_path`, então nem um teste distraído consegue
  sobrescrever a carteira real.
- **Teste de fumaça do app real** (`test_app_smoke.py`) executa
  `streamlit_app.py` de ponta a ponta com o `AppTest` oficial: carteira vazia,
  JSON corrompido, pasta `data/` ausente, API fora do ar. Pega a classe de bug
  que teste unitário não pega — exceção durante o render.
- **Cada defeito acima tem teste de regressão nomeado**, com o valor medido nos
  dados reais no comentário.

Rodar:

```bash
python -m pytest tests/ -q
```

Com cobertura:

```bash
python -m pytest tests/ --cov=src --cov=config --cov-report=term-missing
```

---

## 6. Arquivos novos

| Arquivo | Papel |
|---|---|
| `src/storage.py` | Escrita atômica e leitura de JSON tolerante a falha |
| `tools/clean_history.py` | Limpeza de artefatos do histórico (prévia + backup) |
| `tests/` (10 arquivos) | Suíte completa |
| `pytest.ini` | Configuração |
| `requirements-dev.txt` | Dependências de teste |
| `data/asset_history.csv` | Série por ativo — base para σ real e correlação |

---

## 8. Segunda rodada — melhorias estruturais

### 8.1 Fonte do risco trocada por preço histórico real

**O problema não era de implementação, era de origem do dado.** Todo o motor de
risco rodava sobre `data/history.csv`: o valor da carteira anotado quando o
usuário abria o app. Isso é uma série temporal de *comportamento de uso*, não de
mercado. Eram 208 amostras cobrindo ~20 horas, com 83 pares separados por menos
de 60 segundos.

`src/market_history.py` busca `/coins/{id}/market_chart`: **366 pontos diários
por ativo, cobrindo um ano**, de graça, uma chamada a cada 6 h.

A reconstrução aplica as quantidades **atuais** aos preços passados. Isso não é
o valor histórico da conta (as posições mudaram) e o módulo não finge que é — é
a resposta para "como a alocação de hoje teria se comportado", que é justamente
o que interessa para medir risco.

Efeito nas métricas da carteira real:

| Métrica | Snapshots de sessão | Preço histórico real |
|---|---|---|
| Volatilidade (a.a.) | 12,99% | **48,37%** |
| CVaR 95% (1 dia) | -0,01% | **-6,07%** |
| Máximo drawdown | -80,51% (artefato) | **-58,67%** |
| Sharpe | 1,99 | **-0,98** |
| Retorno do período | — | **-47,27%** |

Repare que os números da coluna do meio não eram só imprecisos: eram
*otimistas*. Sharpe de 1,99 contra o valor real de -0,98.

A série de sessão continua existindo, mas restrita ao que ela mede bem: a
velocidade `dV/dt` instantânea.

### 8.2 O signal engine foi medido — e reprovou

`src/backtest.py` faz avaliação **walk-forward**: em cada dia do histórico, o
score é calculado usando apenas dados até aquele dia, e comparado com o retorno
realizado no horizonte seguinte. Nenhuma informação do futuro entra no cálculo.

Resultado sobre a carteira real, 349 observações de um ano:

| Horizonte | Correlação score × retorno futuro | Leitura |
|---|---|---|
| 7 dias | -0,09 | sem poder preditivo |
| 14 dias | -0,11 | sem poder preditivo |
| 30 dias | **-0,24** | **negativa — aponta ao contrário** |

E o achado mais direto: **o estado `opportunity` nunca ocorreu**, em nenhum dos
349 dias. O limiar `+2` é inatingível na prática. O estado ao redor do qual a
interface inteira foi construída — o tema amarelo, o alerta, o disparo da
análise por IA — era código morto.

Em 30 dias, períodos classificados como `bearish` foram seguidos de **-2,1%**,
enquanto `normal` foi seguido de **-7,4%**. Ser classificado como pessimista era
o melhor desfecho.

**Consequência aplicada:** a aba "Oportunidades" virou "Sinal". Saiu a
linguagem de previsão ("Possível oportunidade detectada"), entrou a descrição do
estado atual — e o próprio resultado do backtest é exibido na interface, com as
limitações explícitas (uma carteira, um período, sem custo de transação, sem
teste fora da amostra).

O score não foi removido: ele descreve o estado com honestidade. O que foi
removido é a promessa de que ele antecipa algo.

### 8.3 CSS desacoplado

`style.css` caiu de **392 para 176 linhas** — o arquivo tinha o bloco inteiro
duplicado, com a maioria das regras comentada.

O tema dinâmico agora injeta **apenas variáveis CSS**, sem nenhum seletor. Antes
eram 8 seletores acoplados a internals do Streamlit, incluindo
`div[class^="css-"]`, que casa com nomes de classe gerados por hash e muda a
cada release.

| | Antes | Depois |
|---|---|---|
| Seletores internos no `streamlit_app.py` | 8 | 1 |
| Linhas de `style.css` | 392 | 176 |
| `div[class^="css-"]` | sim | removido |

O que sobrou de acoplamento (`data-testid`) está concentrado no topo do
`style.css`, com aviso: se um upgrade do Streamlit quebrar o visual, é nesse
arquivo que se procura, e em nenhum outro.

### 8.4 Repositório reorganizado

O git rastreava a **v1** na raiz (`src/app.py`, `data/streamlit_app.py`) enquanto
o código 5.0 vivia fora do controle de versão, em `IACrypto_5.0/IACrypto_5.0/`.
O repositório versionava o código morto e ignorava o vivo.

O 5.0 passou a ocupar a raiz, o aninhamento duplo acabou, e a v1 continua
recuperável no commit `4832031`. O trabalho foi dividido em 8 commits temáticos
na branch `auditoria-5.0`.

---

## 9. Terceira rodada — capacidade nova

As rodadas anteriores corrigiram defeitos. Esta adiciona função.

### 9.1 Livro-razão de transações (`src/ledger.py`)

As posições passaram a ser **derivadas** das transações, não digitadas. Isso
destravou de uma vez: custo médio ponderado (método da Receita Federal), PnL
realizado separado do não realizado, taxas acumuladas, e — o mais importante —
a **série histórica de valor verdadeira**, com as posições que existiam em cada
data.

Antes havia duas séries possíveis e ambas eram aproximações. Agora:

| Série | Responde |
|---|---|
| Real (via livro-razão) | "quanto minha carteira valia naquele dia" |
| Projetada (fallback) | "como a alocação de hoje teria se comportado" |

O app usa a real quando há histórico suficiente e diz na tela qual está usando.

Também entraram **TWR** e **MWR**. O TWR neutraliza aportes e mede a carteira;
o MWR (XIRR, resolvido por bisseção) conta o timing e mede o seu dinheiro. A
divergência entre os dois é informação sobre timing, não erro de conta.

### 9.2 Comparação com benchmark (`src/benchmark.py`)

`-47%` isolado não decide nada. Duas referências construídas do mesmo histórico
já baixado:

* **Bitcoin buy & hold** — o custo de oportunidade direto.
* **Cesta igualmente ponderada** dos mesmos ativos — isola *seleção* de
  *alocação*.

Resultado medido na carteira real, 364 dias:

> A carteira ficou **3,3 p.p. abaixo do Bitcoin** e **11,2 p.p. acima da cesta
> igual**.

A leitura é específica: escolher esses ativos foi melhor que distribuir igual
entre eles, mas o conjunto perdeu para simplesmente ter ficado em BTC.

### 9.3 Signal engine removido, alertas no lugar (`src/alerts.py`)

`signal_engine.py` e `backtest.py` foram **apagados** (seguem no histórico do
git). Rebaixar não bastava: um indicador medido como anti-preditivo, ocupando
uma aba e mudando a cor da tela, é passivo.

No lugar entraram regras que afirmam algo verificável sobre o estado atual —
concentração, drawdown, volatilidade, correlação média, cotação faltando, cache
velho. Um teste estrutural (`test_nenhum_alerta_faz_previsao`) proíbe linguagem
preditiva no texto dos alertas, para impedir a reincidência.

Na carteira real, os alertas disparam com informação útil:

```
[!] Queda de 55% desde o pico — para voltar seria preciso subir 124%
[~] BITCOIN é 75% da carteira — acima do limite de 50%
[~] HHI em 0.58 — equivale a 1.7 ativos (são 5 no papel)
```

### 9.4 Base de conhecimento em uso (`src/knowledge.py`)

`knowledge_base.json` existia desde o início e **nunca era lido** — só havia uma
constante com o nome do arquivo. Agora alimenta a aba Carteira, e foi ampliado
de 3 para 12 ativos, cobrindo toda a carteira real.

### 9.5 Documentação

`README_AUDITORIA.md` (800 linhas) foi apagado. Ele ainda documentava a fórmula
antiga do score, um peso `γ=-0.15` que nunca existiu no código, e a linha "Bugs
críticos: None". Documentação falsa ao lado de documentação correta é pior que
documentação nenhuma.

No lugar, um `README.md` que descreve o que o app faz, **o que ele não faz**, e
como interpretar cada métrica.

---

## 10. Pendência conhecida

O `data/history.csv` atual ainda contém os artefatos descritos em 2.3(b): 10
linhas com `V=0` e um ponto em 259,12. Eles inflam o máximo drawdown de ~-32%
para **-80,51%**.

O app **não corrige isso sozinho** — apagar dado do usuário sem autorização não
é decisão do código. Ele detecta e avisa na aba Risco. Para limpar:

```bash
python tools/clean_history.py
```

Mostra a prévia. Com `--apply`, grava e deixa backup em `data/history.csv.bak`.

Prévia atual:

```
Pontos:   208
Drawdown atual: -80.51%
10 linha(s) com V = 0 (coleta falhou por completo).
1 ponto(s) suspeito(s):
  2026-02-23 15:27:46  V =     259.12  (desvia -77.8% dos dois vizinhos)
Depois da limpeza: 197 pontos
Drawdown recalculado: -31.77%
```

Um ponto de 906,93 (desvio de -30%) permanece: o limiar padrão é conservador de
propósito, preferindo manter dado possivelmente real. Ajuste com
`--max-step 0.25` se quiser removê-lo também.
