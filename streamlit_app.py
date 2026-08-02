# streamlit_app.py — IACrypto 5.0
#
# Filosofia:
#   - Manter UX leve/original (Carteira + Notícias + Oportunidades + Chat)
#   - Colocar "motor quantitativo" por baixo (Entropia, HHI, Histórico, dV/dt,
#     Sharpe/Sortino/Calmar, drawdown, VaR)
#   - Usar fontes gratuitas (CoinGecko + Google News RSS) com CACHE
#   - Chat com IA é opcional e limitado (não quebra o app se não houver .env)
#
# Regra de ouro deste arquivo: ele orquestra e desenha. Toda a matemática mora
# em src/metrics_quant.py e src/signal_engine.py, e é testada lá.

import sys
from pathlib import Path

# Garante que a raiz do projeto entra no sys.path ao rodar "streamlit run".
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import json  # noqa: E402
import textwrap  # noqa: E402
from datetime import datetime  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
import streamlit.components.v1 as components  # noqa: E402

from config import settings  # noqa: E402
from src import metrics_quant as mq  # noqa: E402
from src.ai import ask_ai, calls_today, is_ai_enabled  # noqa: E402
from src.analytics import calculate_metrics, plot_portfolio  # noqa: E402
from src.cache import cache_age_seconds, clear_cache, get_or_update, make_signature  # noqa: E402
from src.backtest import evaluate_signal  # noqa: E402
from src.history import append_asset_values, append_value, read_history  # noqa: E402
from src.id_resolver import looks_like_valid_id, normalize_coingecko_id  # noqa: E402
from src.market_history import (  # noqa: E402
    MarketHistoryError,
    asset_value_series,
    get_price_history,
    portfolio_value_series,
)
from src.news import get_news_headlines  # noqa: E402
from src.portfolio import (  # noqa: E402
    invested_usd,
    load_portfolio,
    pnl_pct as compute_pnl_pct,
    remove_asset,
    save_portfolio,
    upsert_asset,
)
from src.prices import PriceFetchError, get_prices  # noqa: E402
from src.signal_engine import compute_signal_breakdown, explain_signal  # noqa: E402

# -----------------------------------------------------------------------------
# Config Streamlit
# -----------------------------------------------------------------------------
st.set_page_config(page_title="IACrypto 5.0", layout="wide")

DEV_MODE = False

THEMES = {
    "bearish": {
        "bg": "#3a0000",
        "panel": "#5a0000",
        "accent": "#ff4444",
        "text": "#ffffff",
        "border": "#ff2222",
    },
    "opportunity": {
        "bg": "#4a3a00",
        "panel": "#7a6000",
        "accent": "#ffcc00",
        "text": "#ffffff",
        "border": "#ffcc00",
    },
    "normal": {
        "bg": "#002a12",
        "panel": "#004422",
        "accent": "#00ff88",
        "text": "#ffffff",
        "border": "#00ff88",
    },
}

st.markdown(
    '<link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@400;600;700'
    '&display=swap" rel="stylesheet">',
    unsafe_allow_html=True,
)

css_path = ROOT / "style.css"
if css_path.exists():
    st.markdown(
        f"<style>{css_path.read_text(encoding='utf-8', errors='ignore')}</style>",
        unsafe_allow_html=True,
    )
else:
    st.warning("style.css não encontrado.")

st.title("IACrypto 5.0 — Leve por fora, Quant por dentro")

if DEV_MODE:
    st.markdown("### 🧪 Debug de Cenário")
    debug_mode = st.radio(
        "Escolha o cenário para testar:",
        ["Automático", "Forçar Baixa 🔴", "Forçar Faixa Alta 🟡", "Forçar Normal 🟢"],
        horizontal=True,
    )
else:
    debug_mode = "Automático"


# -----------------------------------------------------------------------------
# Helpers de formatação
# -----------------------------------------------------------------------------
def fmt(value, spec="{:,.2f}", fallback="N/A"):
    """Formata um número, devolvendo `fallback` quando o valor é None.

    None significa "histórico insuficiente" em todo o motor quant, e precisa
    aparecer como tal — mostrar 0,00 no lugar mentiria sobre o risco.
    """
    if value is None:
        return fallback
    try:
        return spec.format(value)
    except (TypeError, ValueError):
        return fallback


def fmt_pct(value, digits=2, fallback="N/A"):
    """Formata uma fração (0.35) como percentual (35,00%)."""
    if value is None:
        return fallback
    return f"{value * 100:.{digits}f}%"


def fmt_age(seconds):
    if seconds is None:
        return "desconhecida"
    if seconds < 90:
        return f"{seconds:.0f}s"
    if seconds < 5400:
        return f"{seconds / 60:.0f}min"
    return f"{seconds / 3600:.1f}h"


# -----------------------------------------------------------------------------
# Carga de dados: carteira -> preços -> histórico
# -----------------------------------------------------------------------------
portfolio = load_portfolio()
asset_ids = list(portfolio.keys())

currencies = sorted(
    {(data.get("currency") or settings.BASE_CURRENCY).lower() for data in portfolio.values()}
    | {settings.BASE_CURRENCY}  # USD sempre presente: é a base do histórico
)

# A assinatura amarra o cache ao que foi efetivamente pedido. Sem ela, adicionar
# um ativo novo deixava a carteira até 5 minutos sem cotação para ele.
market_signature = make_signature({"ids": sorted(asset_ids), "currencies": currencies})

prices = {}
price_error = None
market_from_cache = False

if asset_ids:
    try:
        market_payload, market_from_cache = get_or_update(
            name=settings.MARKET_CACHE_NAME,
            ttl_seconds=settings.MARKET_CACHE_TTL,
            fetch_fn=lambda: {"prices": get_prices(asset_ids, currencies)},
            signature=market_signature,
        )
        prices = (market_payload or {}).get("prices") or {}
    except PriceFetchError as exc:
        # Sem cache e sem rede: o app segue de pé, só sem cotação.
        price_error = str(exc)

market_age = cache_age_seconds(settings.MARKET_CACHE_NAME)

# ============================
# MOTOR QUANT GLOBAL
# ============================
metrics = calculate_metrics(portfolio, prices, settings.BASE_CURRENCY)
values_usd = {symbol: entry["value"] for symbol, entry in metrics["assets"].items()}
V_usd = metrics["total_value"]
missing_prices = metrics["missing_prices"]

H = mq.entropy(values_usd)
H_norm = mq.normalized_entropy(values_usd)
HHI = mq.hhi(values_usd)
n_effective = mq.effective_assets(values_usd)
n_assets = sum(1 for value in values_usd.values() if value > 0)

# Só grava quando a avaliação está COMPLETA: com preço para todo ativo da
# carteira e sem erro de cotação.
#
# O history.csv real do projeto tinha linhas com V = 0,00 e valores parciais
# (ex.: 1.295 -> 906 -> 259 em ~80 s). Não foi o mercado: foi a API falhando e o
# app gravando a soma dos ativos que responderam como se fosse o patrimônio.
# Isso produzia um drawdown de -80% inteiramente fictício.
valuation_complete = bool(portfolio) and not missing_prices and price_error is None

# Grava ANTES de ler o histórico, para que gráfico, velocidade e score usem
# exatamente a mesma série. Antes, score e ticker liam a versão anterior.
wrote_history = False
if valuation_complete and V_usd > 0:
    wrote_history = append_value(V_usd)
    append_asset_values(values_usd)

# --- Série de sessão: só serve para a velocidade "agora" ---
# Ela mede o valor quando o usuário abre o app, então é uma série de
# comportamento de uso, não de mercado. Boa para dV/dt instantâneo, imprestável
# para risco.
hist = read_history(limit=5000)
vdot = mq.velocity(hist)
vdot_trend = mq.velocity_ols(hist)

# --- Série de mercado: preço histórico REAL, base de todo o motor de risco ---
# 366 pontos diários por ativo cobrindo um ano, contra ~200 snapshots de sessão
# cobrindo 20 horas. É a diferença entre medir mercado e medir hábito de uso.
price_history = {}
history_error = None
if asset_ids:
    try:
        price_history = get_price_history(asset_ids, days=settings.MARKET_HISTORY_DAYS)
    except MarketHistoryError as exc:
        history_error = str(exc)

market_series = portfolio_value_series(portfolio, price_history)
asset_series = asset_value_series(portfolio, price_history)
has_market_history = len(market_series) >= 30

risk = mq.risk_report(market_series)
vol_annual = mq.annualized_volatility(market_series)

# Volatilidade individual e covariância vindas de preço real.
vol_by_asset = mq.volatility_by_asset(asset_series)
cov_assets, cov_matrix = mq.covariance_matrix_from_history(
    asset_series, assets=list(values_usd.keys())
)
if cov_matrix is not None and cov_assets == list(values_usd.keys()):
    var_port = mq.portfolio_variance({a: values_usd[a] for a in cov_assets}, cov_matrix=cov_matrix)
    var_source = "covariância de preço histórico real (inclui correlação entre ativos)"
elif vol_by_asset:
    var_port = mq.portfolio_variance(values_usd, vol_by_asset=vol_by_asset)
    var_source = "volatilidades individuais (correlação assumida zero)"
else:
    var_port = mq.portfolio_variance(values_usd)
    var_source = "sem histórico de preço — equivale ao HHI"

pnl_pct = compute_pnl_pct(portfolio, values_usd)
invested = invested_usd(portfolio)

breakdown = compute_signal_breakdown(
    pnl_pct=pnl_pct,
    vdot=vdot,
    volatility=vol_annual,
    entropy=H,
    hhi=HHI,
    v_usd=V_usd,
    n_assets=n_assets,
)
score = breakdown.score
state = breakdown.state

if debug_mode == "Forçar Baixa 🔴":
    state = "bearish"
elif debug_mode == "Forçar Faixa Alta 🟡":
    state = "opportunity"
elif debug_mode == "Forçar Normal 🟢":
    state = "normal"

theme = THEMES[state]

# O tema dinâmico injeta APENAS variáveis CSS — nenhum seletor do Streamlit.
#
# Antes, este bloco repetia oito seletores acoplados a internals do Streamlit
# (incluindo `div[class^="css-"]`, que casa com nomes de classe gerados por hash
# e muda a cada release), duplicando o que o style.css já dizia. Agora os
# seletores vivem só no style.css e aqui ficam quatro linhas de valor.
st.markdown(
    f"""
<style>
:root {{
    --iac-bg: {theme["bg"]};
    --iac-panel: {theme["panel"]};
    --iac-accent: {theme["accent"]};
    --iac-text: {theme["text"]};
    --iac-border: {theme["border"]};
}}
</style>
""",
    unsafe_allow_html=True,
)

# -----------------------------------------------------------------------------
# Avisos globais de integridade dos dados
# -----------------------------------------------------------------------------
if price_error:
    st.error(f"Não foi possível obter cotações: {price_error}")
elif missing_prices:
    st.warning(
        "Sem cotação para: "
        + ", ".join(sym.upper() for sym in missing_prices)
        + ". Verifique se o ID CoinGecko está correto — a API omite IDs inexistentes "
        "em silêncio, sem retornar erro."
    )

if market_from_cache and market_age is not None and market_age > settings.MARKET_CACHE_TTL:
    st.warning(
        f"Preços vindos de cache antigo ({fmt_age(market_age)}). "
        "A CoinGecko não respondeu na última tentativa."
    )

# -----------------------------------------------------------------------------
# Sidebar — diagnóstico e controles
# -----------------------------------------------------------------------------
with st.sidebar:
    st.header("Diagnóstico")
    st.caption(f"Pasta de dados: `{settings.DATA_DIR}`")
    st.metric("Pontos no histórico", f"{len(hist)}")
    st.metric("Idade do cache de preços", fmt_age(market_age))
    st.metric("Chamadas de IA hoje", f"{calls_today()}")
    st.caption(
        f"IA: {'habilitada (' + settings.OPENROUTER_MODEL + ')' if is_ai_enabled() else 'offline'}"
    )

    if st.button("Forçar atualização de preços", width="stretch"):
        clear_cache(settings.MARKET_CACHE_NAME)
        st.rerun()

    st.divider()
    st.caption(
        "Este app é uma ferramenta de análise. Nada aqui é recomendação de "
        "investimento."
    )

# -----------------------------------------------------------------------------
# Tabs principais
# -----------------------------------------------------------------------------
tab_wallet, tab_risk, tab_news, tab_signals, tab_chat = st.tabs(
    ["Carteira", "Risco", "Notícias", "Sinal", "Chat"]
)

# ==========================================================
# TAB 1 — CARTEIRA
# ==========================================================
with tab_wallet:
    left, right = st.columns([1, 1], gap="large")

    with left:
        st.subheader("Adicionar ativo à carteira")
        st.caption(
            "Use o **ID CoinGecko** (ex: bitcoin, solana, ethereum). "
            "O app corrige apelidos comuns (btc → bitcoin, avax → avalanche-2)."
        )

        with st.form("add_asset_form", clear_on_submit=False):
            raw_symbol = st.text_input("ID CoinGecko", value="", placeholder="ex: bitcoin")
            qty = st.number_input(
                "Quantidade", min_value=0.0, value=0.0, step=0.000001, format="%.6f"
            )
            # Lista fixa de moedas. Antes as opções vinham das moedas já
            # presentes na carteira, então era impossível cadastrar uma nova.
            currency = st.selectbox(
                "Moeda base",
                options=settings.SUPPORTED_CURRENCIES,
                index=settings.SUPPORTED_CURRENCIES.index(settings.BASE_CURRENCY),
                format_func=str.upper,
            )
            entry_price_input = st.number_input(
                "Preço de entrada em USD (0 = manter/estimar)",
                min_value=0.0,
                value=0.0,
                step=0.01,
                format="%.2f",
                help=(
                    "Base de custo usada no PnL. Deixe 0 para preservar a base já "
                    "cadastrada — ou, em ativo novo, usar a cotação atual."
                ),
            )
            submitted = st.form_submit_button("Adicionar / Atualizar")

        if submitted:
            symbol = normalize_coingecko_id(raw_symbol)
            if not symbol:
                st.error("Informe um ID CoinGecko válido.")
            elif not looks_like_valid_id(symbol):
                st.error(
                    f"'{symbol}' não parece um ID CoinGecko (use apenas letras, "
                    "números e hífen — ex: avalanche-2)."
                )
            else:
                entry_price = float(entry_price_input)
                is_new = symbol not in portfolio
                if entry_price <= 0 and is_new:
                    # Ativo novo sem base informada: estima pela cotação atual.
                    entry_price = float((prices.get(symbol) or {}).get("usd") or 0.0)

                updated = upsert_asset(
                    portfolio,
                    symbol=symbol,
                    quantity=qty,
                    currency=currency,
                    entry_price_usd=entry_price,
                    keep_existing_entry_price=True,
                )
                save_portfolio(updated)
                st.success(f"Salvo: {symbol} (qty={qty:g}) em {currency.upper()}")
                st.rerun()

        st.divider()
        st.subheader("Carteira atual")

        if not portfolio:
            st.warning("Carteira vazia. Adicione um ativo acima.")
        else:
            rows = []
            for symbol, data in portfolio.items():
                entry = data.get("entry_price_usd")
                rows.append(
                    {
                        "Ativo": symbol.upper(),
                        "Quantidade": f"{data.get('quantity', 0.0):g}",
                        "Moeda": (data.get("currency") or "").upper(),
                        "Entrada (USD)": f"{entry:,.2f}" if entry else "—",
                        "Valor (USD)": f"{values_usd.get(symbol, 0.0):,.2f}",
                    }
                )
            st.markdown(
                pd.DataFrame(rows).to_html(index=False, classes="custom-table"),
                unsafe_allow_html=True,
            )

            with st.expander("Remover ativo"):
                to_remove = st.selectbox(
                    "Ativo", options=sorted(portfolio.keys()), format_func=str.upper
                )
                if st.button("Remover da carteira"):
                    save_portfolio(remove_asset(portfolio, to_remove))
                    st.success(f"{to_remove.upper()} removido.")
                    st.rerun()

    with right:
        st.subheader("Mercado atual (CoinGecko /simple/price)")
        st.caption(
            f"{'cache' if market_from_cache else 'atualizado agora'} "
            f"({fmt_age(market_age)} atrás, TTL={settings.MARKET_CACHE_TTL}s) "
            "— reduz rate limit."
        )

        if not portfolio:
            st.info("Adicione ativos para ver preços.")
        else:
            for symbol, data in portfolio.items():
                unit = (data.get("currency") or settings.BASE_CURRENCY).lower()
                quote = prices.get(symbol) or {}
                price_local = quote.get(unit)
                price_usd = quote.get("usd")

                if price_local is None:
                    st.warning(f"{symbol.upper()}: sem preço em {unit.upper()}.")
                else:
                    line = f"**{symbol.upper()}**: {price_local:,.6f} {unit.upper()}"
                    if price_usd is not None and unit != "usd":
                        line += f"  |  USD: {price_usd:,.2f}"
                    st.write(line)

            st.divider()
            st.subheader("🧮 Resumo + Gráfico")

            col_a, col_b = st.columns(2)
            col_a.metric("Valor total (USD)", f"${V_usd:,.2f}")
            col_b.metric(
                "PnL sobre a entrada",
                fmt(pnl_pct, "{:+,.2f}%", fallback="—"),
                help=(
                    "Requer preço de entrada cadastrado. Sem base de custo o PnL "
                    "não é calculável — e mostrar 0% seria enganoso."
                ),
            )
            if pnl_pct is None and portfolio:
                st.caption(
                    "Cadastre o *Preço de entrada em USD* dos ativos para habilitar o PnL."
                )

            fig = plot_portfolio(metrics)
            if fig:
                # clear_figure evita acumular uma figura por rerun do Streamlit.
                st.pyplot(fig, clear_figure=True)
                plt.close(fig)
            else:
                st.info("Sem dados suficientes para gerar gráfico.")

            # ---- Ticker animado ----
            ticker_html = f"""
            <span style='margin-right:60px;'>⇅ <b>dV/dt:</b> {fmt(vdot, '{:.6f}')} USD/s</span>
            <span style='margin-right:60px;'>±∞ <b>Saldo:</b> ${V_usd:,.2f}</span>
            <span style='margin-right:60px;'><b>ℌ:</b> {H:.4f}</span>
            <span style='margin-right:60px;'><b>HHI:</b> {HHI:.4f}</span>
            <span style='margin-right:60px;'><b>σ²:</b> {var_port:.6f}</span>
            <span style='margin-right:60px;'><b>σ a.a.:</b> {fmt_pct(vol_annual)}</span>
            <span style='margin-right:60px;'><b>MDD:</b> {fmt_pct(risk['max_drawdown'])}</span>
            """
            components.html(
                f"""
                <div style="overflow:hidden; white-space:nowrap; background:transparent;
                            padding:12px 0; border-radius:8px; color:#fff;">
                    <div style="display:inline-block; animation: quant_scroll 25s linear infinite;
                                font-size:22px;">
                        {ticker_html}{ticker_html}
                    </div>
                </div>
                <style>
                @keyframes quant_scroll {{
                    0%   {{ transform: translateX(0%); }}
                    100% {{ transform: translateX(-50%); }}
                }}
                </style>
                """,
                height=70,
            )

            # ---- Explicação interativa das métricas ----
            # As fórmulas usam st.latex(): a versão anterior escrevia \[...\]
            # dentro de um markdown indentado, e o Streamlit renderizava tudo
            # como bloco de código, com o LaTeX cru visível na tela.
            EXPLANATIONS = {
                "Valor Total (V)": (
                    r"V = \sum_i q_i \cdot p_i",
                    """
                    Capital total alocado, em USD. É a base de todas as demais
                    métricas e a série que alimenta o histórico.
                    """,
                ),
                "Entropia (H)": (
                    r"H = -\sum_i w_i \ln(w_i)",
                    """
                    Mede diversificação, em nats. Máxima quando todos os ativos
                    têm peso igual; zero quando 100% está em um único ativo.

                    A **entropia normalizada** (H / ln n) põe o valor em [0, 1]
                    e permite comparar carteiras com números diferentes de ativos.
                    """,
                ),
                "HHI": (
                    r"HHI = \sum_i w_i^2",
                    """
                    Mede concentração. 1,0 = tudo em um ativo; 1/n = perfeitamente
                    distribuído.

                    O **número efetivo de ativos** (1/HHI) é a leitura intuitiva:
                    uma carteira de 5 moedas com 90% em BTC tem número efetivo
                    perto de 1.
                    """,
                ),
                "Variância (σ²)": (
                    r"\sigma^2 = w^{T} \Sigma w",
                    """
                    Risco estrutural: concentração combinada com a volatilidade de
                    cada ativo.

                    Atenção ao insumo: **sem** volatilidades individuais, Σ vira a
                    identidade e σ² colapsa exatamente no HHI. O app agora estima
                    σ_i a partir do histórico por ativo, e usa a matriz de
                    covariância completa quando há observações suficientes.
                    """,
                ),
                "Volatilidade (σ)": (
                    r"\sigma_{a.a.} = \mathrm{std}(r_t)\,\sqrt{T_{ano}/\Delta t}",
                    """
                    Desvio padrão dos retornos logarítmicos, anualizado em base
                    365 dias (cripto negocia 24/7).

                    Calculada sobre o **preço histórico real** da CoinGecko, numa
                    grade diária — não sobre os snapshots gravados quando você
                    abre o app. Aqueles mediriam sua frequência de uso, não o
                    mercado.
                    """,
                ),
                "Velocidade (dV/dt)": (
                    r"\frac{dV}{dt} \approx \frac{V_t - V_{t-k}}{\Delta t}",
                    """
                    Variação do capital por segundo, calculada sobre uma janela
                    mínima de tempo.

                    A janela mínima existe porque o Streamlit reexecuta o script a
                    cada clique: dois pontos separados por meio segundo produziam
                    velocidades de dezenas de USD/s, puro ruído.
                    """,
                ),
            }

            choice = st.selectbox(
                "Selecione a métrica para entender:", list(EXPLANATIONS.keys())
            )
            formula, description = EXPLANATIONS[choice]
            st.markdown(f"#### {choice}")
            st.latex(formula)
            st.markdown(textwrap.dedent(description).strip())

    st.divider()
    st.subheader("Série temporal (V_t) + Velocidade (dV/dt)")

    c1, c2, c3 = st.columns(3)
    if not valuation_complete and portfolio:
        st.caption(
            "Histórico pausado: só gravamos um ponto quando há cotação para "
            "todos os ativos. Registrar uma avaliação parcial criaria uma queda "
            "fictícia na série."
        )

    c1.metric(
        "Ponto gravado neste run?",
        "sim" if wrote_history else ("não (dados incompletos)" if not valuation_complete else "não (cooldown)"),
    )
    c2.metric("Velocidade (USD/s)", fmt(vdot, "{:.6f}"))
    c3.metric(
        "Tendência OLS (USD/s)",
        fmt(vdot_trend, "{:.6f}"),
        help="Regressão linear sobre a última hora — menos sensível a ruído que dois pontos.",
    )

    if len(hist) >= 2:
        times = [datetime.fromtimestamp(t) for t, _ in hist]
        values = [v for _, v in hist]

        fig_hist, ax_hist = plt.subplots(figsize=(10, 3.5))
        ax_hist.plot(times, values, color="#00ff88", linewidth=1.6)
        ax_hist.set_xlabel("tempo")
        ax_hist.set_ylabel("V (USD)")
        ax_hist.set_title("V_t — histórico do valor total em USD")
        fig_hist.autofmt_xdate(rotation=25)
        fig_hist.patch.set_alpha(0)
        st.pyplot(fig_hist, clear_figure=True)
        plt.close(fig_hist)
    else:
        st.info(
            "Histórico ainda pequeno. Interaja com o app algumas vezes para formar a curva."
        )

# ==========================================================
# TAB 2 — RISCO
# ==========================================================
with tab_risk:
    st.subheader("Risco e retorno ajustado")

    if history_error:
        st.error(f"Não foi possível obter o histórico de preços: {history_error}")
    elif not has_market_history:
        st.warning(
            "Sem histórico de preço suficiente para calcular risco. "
            "Verifique se os IDs CoinGecko estão corretos."
        )
    else:
        span_days = (market_series[-1][0] - market_series[0][0]) / 86400.0
        st.caption(
            f"Base: **preço histórico real** da CoinGecko — {len(market_series)} pontos "
            f"diários cobrindo {span_days:.0f} dias. As quantidades **atuais** são "
            "aplicadas aos preços passados, ou seja: como a alocação de hoje teria se "
            "comportado. Não é o valor histórico da conta (as posições mudaram)."
        )

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Volatilidade (a.a.)", fmt_pct(risk["annualized_volatility"]))
    r2.metric(
        "Máximo drawdown",
        fmt_pct(risk["max_drawdown"]),
        help="Maior queda do pico ao vale. Mede perda real, não oscilação.",
    )
    r3.metric("VaR 95% (1 dia)", fmt_pct(risk["var_95"]))
    r4.metric(
        "CVaR 95% (1 dia)",
        fmt_pct(risk["cvar_95"]),
        help="Perda média nos dias em que o VaR é rompido (Expected Shortfall).",
    )

    r5, r6, r7, r8 = st.columns(4)
    r5.metric("Sharpe", fmt(risk["sharpe"], "{:.2f}"))
    r6.metric(
        "Sortino",
        fmt(risk["sortino"], "{:.2f}"),
        help="Como o Sharpe, mas só a volatilidade de baixa conta como risco.",
    )
    r7.metric("Calmar", fmt(risk["calmar"], "{:.2f}"))
    r8.metric(
        "Retorno do período",
        fmt(risk["total_return_pct"], "{:+,.2f}%"),
        help="Retorno da alocação atual ao longo de toda a janela histórica.",
    )

    st.divider()
    st.subheader("Estrutura da carteira")

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Entropia (H)", f"{H:.4f}")
    s2.metric("Entropia normalizada", f"{H_norm:.4f}", help="H / ln(n), em [0, 1].")
    s3.metric("HHI", f"{HHI:.4f}")
    s4.metric(
        "Nº efetivo de ativos",
        f"{n_effective:.2f}",
        help=f"1/HHI. A carteira tem {n_assets} ativos com valor > 0.",
    )

    st.metric("Variância do portfólio (σ²)", f"{var_port:.6f}")
    st.caption(f"Fonte da matriz de covariância: {var_source}.")

    st.divider()
    st.subheader("Curva de drawdown")
    dd = mq.drawdown_series(market_series)
    if len(dd) >= 2:
        fig_dd, ax_dd = plt.subplots(figsize=(10, 3))
        ax_dd.fill_between(
            [datetime.fromtimestamp(t) for t, _ in dd],
            [d * 100 for _, d in dd],
            0,
            color="#ff4444",
            alpha=0.45,
        )
        ax_dd.set_ylabel("drawdown (%)")
        ax_dd.set_title("Distância do pico histórico")
        fig_dd.autofmt_xdate(rotation=25)
        fig_dd.patch.set_alpha(0)
        st.pyplot(fig_dd, clear_figure=True)
        plt.close(fig_dd)
    else:
        st.info("Histórico insuficiente para a curva de drawdown.")

    st.divider()
    st.subheader("Correlação entre ativos")
    corr_assets, corr_matrix = mq.correlation_matrix_from_history(asset_series)
    if corr_matrix is not None and len(corr_assets) >= 2:
        corr_df = pd.DataFrame(
            corr_matrix,
            index=[a.upper() for a in corr_assets],
            columns=[a.upper() for a in corr_assets],
        )
        st.dataframe(
            corr_df.style.format("{:.2f}").background_gradient(
                cmap="RdYlGn_r", vmin=-1, vmax=1
            ),
            width="stretch",
        )
        st.caption(
            "Correlação alta esvazia a diversificação: um HHI baixo não protege "
            "se todos os ativos caem juntos."
        )
    else:
        st.info("Histórico de preço insuficiente para calcular correlação.")

    if vol_by_asset:
        st.subheader("Volatilidade anualizada por ativo")
        vol_df = pd.DataFrame(
            [
                {"Ativo": asset.upper(), "σ anualizada": f"{value * 100:.1f}%"}
                for asset, value in sorted(
                    vol_by_asset.items(), key=lambda item: item[1], reverse=True
                )
            ]
        )
        st.markdown(
            vol_df.to_html(index=False, classes="custom-table"), unsafe_allow_html=True
        )

# ==========================================================
# TAB 3 — NOTÍCIAS
# ==========================================================
with tab_news:
    st.subheader("Notícias por ativo (Google News RSS — grátis)")
    st.caption("RSS é mais estável que scraping. As manchetes variam conforme o Google.")

    if not portfolio:
        st.info("Adicione ativos para ver notícias.")
    else:
        for symbol in portfolio.keys():
            cache_name = f"news_{symbol}.json"
            try:
                payload, from_cache = get_or_update(
                    name=cache_name,
                    ttl_seconds=settings.NEWS_CACHE_TTL,
                    fetch_fn=lambda s=symbol: {"headlines": get_news_headlines(s, limit=6)},
                    signature=make_signature({"symbol": symbol, "limit": 6}),
                )
            except Exception as exc:  # noqa: BLE001 — notícia nunca derruba a página
                st.warning(f"{symbol.upper()}: falha ao buscar notícias ({exc}).")
                continue

            st.markdown(f"### {symbol.upper()} {'(cache)' if from_cache else '(atualizado)'}")
            headlines = (payload or {}).get("headlines") or []
            if not headlines:
                st.write("_Sem manchetes no momento (ou RSS instável para este termo)._")
            else:
                for headline in headlines:
                    st.write(f"- {headline}")
            st.divider()

# ==========================================================
# TAB 4 — SINAL
#
# Esta aba já se chamou "Oportunidades" e anunciava "Possível oportunidade
# detectada". O backtest walk-forward (aba abaixo) não sustenta essa linguagem:
# o score não mostrou poder preditivo. O que sobrou é o que ele de fato é —
# um resumo mecânico do estado atual.
# ==========================================================
with tab_signals:
    st.subheader("Sinal — resumo do estado atual")

    m1, m2 = st.columns(2)
    m1.metric("Score", f"{score:+.2f}", help="Escala [-10, +10].")
    m2.metric("Faixa", state.upper())

    st.caption(explain_signal(breakdown))

    st.markdown("#### Decomposição do score")
    st.caption(
        "Cada componente é normalizado e achatado com tanh, então nenhum termo "
        "domina sozinho. Pesos: 40% momentum, 20% volatilidade, 30% retorno, "
        "10% diversificação. Esses pesos são uma escolha de projeto, não um "
        "resultado de otimização."
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Componente": name,
                    "Valor normalizado": f"{breakdown.components[name]:+.3f}",
                    "Contribuição no score": f"{value:+.3f}",
                }
                for name, value in breakdown.contributions.items()
            ]
        ),
        hide_index=True,
        width="stretch",
    )

    st.divider()
    st.subheader("O score prevê alguma coisa?")

    if not has_market_history:
        st.info(
            "Sem histórico de preço suficiente para avaliar o sinal. "
            "A avaliação precisa de pelo menos 30 pontos diários."
        )
    else:
        horizon = st.selectbox(
            "Horizonte de avaliação (dias)", [7, 14, 30], index=0
        )
        evaluation = evaluate_signal(
            market_series,
            horizon_days=float(horizon),
            lookback_days=30.0,
            entropy=H,
            hhi=HHI,
            n_assets=n_assets,
        )

        st.caption(
            "Teste **walk-forward**: em cada dia do histórico, o score é calculado "
            "apenas com dados até aquele dia, e comparado com o retorno realizado "
            f"nos {horizon} dias seguintes. Nenhuma informação do futuro entra no "
            "cálculo do sinal."
        )

        rows = []
        for state_name, stats in (evaluation["by_state"] or {}).items():
            if not stats.get("count"):
                rows.append(
                    {
                        "Faixa": state_name,
                        "Ocorrências": 0,
                        "Retorno médio à frente": "—",
                        "Mediana": "—",
                        "% positivos": "—",
                    }
                )
                continue
            rows.append(
                {
                    "Faixa": state_name,
                    "Ocorrências": stats["count"],
                    "Retorno médio à frente": f"{stats['mean_forward_return'] * 100:+.2f}%",
                    "Mediana": f"{stats['median_forward_return'] * 100:+.2f}%",
                    "% positivos": f"{stats['hit_rate'] * 100:.0f}%",
                }
            )
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

        e1, e2 = st.columns(2)
        e1.metric("Observações", f"{evaluation['samples']}")
        e2.metric(
            "Correlação score × retorno futuro",
            fmt(evaluation["correlation"], "{:+.2f}"),
            help="Correlação de postos (Spearman). Perto de 0 = sem relação.",
        )

        verdict = str(evaluation["verdict"])
        if evaluation["correlation"] is not None and abs(evaluation["correlation"]) >= 0.2:
            st.warning(verdict)
        else:
            st.info(verdict)

        st.caption(
            "Limitações: uma carteira, um período, sem custo de transação e sem "
            "teste fora da amostra. Mesmo um resultado favorável aqui seria "
            "indício fraco — e um resultado nulo é motivo suficiente para não "
            "agir com base no score."
        )

    st.divider()
    st.caption(
        "Este painel descreve o estado da carteira. Não é recomendação de compra "
        "ou venda, e o score não deve ser usado para decidir operações."
    )

    if is_ai_enabled():
        if st.button("Pedir leitura da IA sobre estes números"):
            analysis_prompt = textwrap.dedent(
                f"""
                Estado da carteira (dados já calculados, não recalcule):
                - Valor total: US$ {V_usd:,.2f}
                - PnL sobre a entrada: {fmt(pnl_pct, '{:+.2f}%')}
                - Entropia H: {H:.4f} (normalizada: {H_norm:.4f})
                - HHI: {HHI:.4f} (nº efetivo de ativos: {n_effective:.2f})
                - Volatilidade anualizada: {fmt_pct(vol_annual)}
                - Máximo drawdown: {fmt_pct(risk['max_drawdown'])}
                - Sharpe: {fmt(risk['sharpe'], '{:.2f}')} | Sortino: {fmt(risk['sortino'], '{:.2f}')}
                - Score: {score:+.2f} (faixa {state})
                - Decomposição: {json.dumps(breakdown.components, ensure_ascii=False)}

                Descreva em português, de forma técnica e sóbria, a estrutura de
                risco que esses números indicam. Aponte as limitações dos dados.
                Não recomende comprar nem vender, e não trate o score como previsão.
                """
            ).strip()

            st.write(
                ask_ai(
                    system_prompt=(
                        "Você é um analista quantitativo. Interpreta apenas os números "
                        "fornecidos, não inventa dados e não dá recomendação de "
                        "investimento."
                    ),
                    user_prompt=analysis_prompt,
                    max_calls_per_day=5,
                )
            )
    else:
        st.caption("Análise por IA indisponível (sem OPENROUTER_API_KEY no .env).")

# ==========================================================
# TAB 5 — CHAT
# ==========================================================
with tab_chat:
    st.subheader("Chat com IA (opcional e limitado)")
    st.caption(
        "O chat só funciona com **OPENROUTER_API_KEY** no .env. Sem ela, fica offline."
    )

    system_prompt = (
        "Você é um assistente financeiro para criptomoedas. "
        "Você NÃO inventa preços. Você interpreta apenas os dados fornecidos pelo "
        "usuário (carteira, métricas e manchetes) de forma clara e direta. "
        "Se faltar dado, você pede o dado. Você não dá recomendação de investimento."
    )

    context = {
        "portfolio": portfolio,
        "prices_usd": {
            symbol: (prices.get(symbol) or {}).get("usd") for symbol in portfolio
        },
        "values_usd": values_usd,
        "V_usd": V_usd,
        "invested_usd": invested,
        "pnl_pct": pnl_pct,
        "entropy_H": H,
        "entropy_normalized": H_norm,
        "HHI": HHI,
        "effective_assets": n_effective,
        "portfolio_variance": var_port,
        "risk": risk,
        "signal": breakdown.as_dict(),
    }

    st.subheader("Resumo do estado atual")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Valor total (USD)", f"${V_usd:,.2f}")
    c2.metric("Entropia (H)", f"{H:.4f}")
    c3.metric("HHI", f"{HHI:.4f}")
    c4.metric("Sharpe", fmt(risk["sharpe"], "{:.2f}"))

    st.markdown("#### Ativos")
    if not portfolio:
        st.info("Carteira vazia.")
    for symbol, data in portfolio.items():
        st.write(
            f"**{symbol.upper()}** — {data.get('quantity', 0):g} unidades | "
            f"Preço USD: {fmt((prices.get(symbol) or {}).get('usd'))} | "
            f"Valor USD: {values_usd.get(symbol, 0.0):,.2f}"
        )

    user_q = st.text_area(
        "Pergunta (ex: 'minha carteira está concentrada?')", height=120
    )
    max_calls = st.slider(
        "Limite diário de chamadas IA",
        min_value=0,
        max_value=50,
        value=settings.AI_MAX_CALLS_PER_DAY,
        step=1,
    )
    st.caption(f"Chamadas usadas hoje: {calls_today()} de {max_calls}.")

    if st.button("Perguntar"):
        if not user_q.strip():
            st.warning("Escreva uma pergunta antes de enviar.")
        else:
            user_prompt = (
                "Contexto (JSON):\n"
                f"{json.dumps(context, ensure_ascii=False, indent=2, default=str)}\n\n"
                "Pergunta do usuário:\n"
                f"{user_q}"
            )
            st.markdown("### Resposta")
            st.write(
                ask_ai(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    max_calls_per_day=max_calls,
                )
            )
