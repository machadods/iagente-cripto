# streamlit_app.py — IACrypto
#
# Filosofia:
#   - UX leve por fora, motor quantitativo por dentro
#   - Fontes gratuitas (CoinGecko + Google News RSS), sempre com cache
#   - Nada na tela finge prever preço: o app descreve o estado e o histórico
#   - Chat com IA é opcional e limitado (o app roda 100% sem .env)
#
# Regra de ouro: este arquivo orquestra e desenha. Toda a matemática mora em
# src/ e é testada lá.

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import json  # noqa: E402
import textwrap  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from config import settings  # noqa: E402
from src import alerts as al  # noqa: E402
from src import benchmark as bm  # noqa: E402
from src import knowledge as kb  # noqa: E402
from src import ledger as lg  # noqa: E402
from src import metrics_quant as mq  # noqa: E402
from src.ai import ask_ai, calls_today, is_ai_enabled  # noqa: E402
from src.analytics import calculate_metrics, plot_portfolio  # noqa: E402
from src.cache import cache_age_seconds, clear_cache, get_or_update, make_signature  # noqa: E402
from src.history import append_asset_values, append_value  # noqa: E402
from src.id_resolver import looks_like_valid_id, normalize_coingecko_id  # noqa: E402
from src.market_history import (  # noqa: E402
    MarketHistoryError,
    asset_value_series,
    get_price_history,
    portfolio_value_series,
)
from src.news import get_news_headlines  # noqa: E402
from src.portfolio import load_portfolio, remove_asset, save_portfolio, upsert_asset  # noqa: E402
from src.prices import PriceFetchError, get_prices  # noqa: E402

st.set_page_config(page_title="IACrypto", layout="wide")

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

st.title("IACrypto — Leve por fora, Quant por dentro")


# -----------------------------------------------------------------------------
# Formatação
# -----------------------------------------------------------------------------
def fmt(value, spec="{:,.2f}", fallback="N/A"):
    """Formata um número; `None` vira `fallback`.

    `None` significa "dado insuficiente" em todo o motor quant. Mostrar 0,00 no
    lugar mentiria sobre o risco.
    """
    if value is None:
        return fallback
    try:
        return spec.format(value)
    except (TypeError, ValueError):
        return fallback


def fmt_pct(value, digits=2, fallback="N/A"):
    """Formata uma fração (0.35) como percentual (35,00%)."""
    return fallback if value is None else f"{value * 100:.{digits}f}%"


def fmt_age(seconds):
    if seconds is None:
        return "desconhecida"
    if seconds < 90:
        return f"{seconds:.0f}s"
    if seconds < 5400:
        return f"{seconds / 60:.0f}min"
    return f"{seconds / 3600:.1f}h"


def as_date(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%d/%m/%Y")


# -----------------------------------------------------------------------------
# Carga: livro-razão -> carteira -> cotações -> histórico
# -----------------------------------------------------------------------------
transactions = lg.read_transactions()
has_ledger = bool(transactions)
holdings = lg.build_holdings(transactions)

legacy_portfolio = load_portfolio()
currency_prefs = {
    asset: (data.get("currency") or settings.BASE_CURRENCY)
    for asset, data in legacy_portfolio.items()
}

# O livro-razão é a fonte de verdade quando existe. Sem ele, o app opera no modo
# antigo (carteira digitada), e avisa que o PnL fica indisponível.
if has_ledger:
    portfolio = lg.holdings_to_portfolio(holdings, currency_prefs)
else:
    portfolio = legacy_portfolio

asset_ids = list(portfolio.keys())
currencies = sorted(
    {(d.get("currency") or settings.BASE_CURRENCY).lower() for d in portfolio.values()}
    | {settings.BASE_CURRENCY}
)

prices, price_error, market_from_cache = {}, None, False
if asset_ids:
    try:
        payload, market_from_cache = get_or_update(
            name=settings.MARKET_CACHE_NAME,
            ttl_seconds=settings.MARKET_CACHE_TTL,
            fetch_fn=lambda: {"prices": get_prices(asset_ids, currencies)},
            signature=make_signature({"ids": sorted(asset_ids), "currencies": currencies}),
        )
        prices = (payload or {}).get("prices") or {}
    except PriceFetchError as exc:
        price_error = str(exc)

market_age = cache_age_seconds(settings.MARKET_CACHE_NAME)

metrics = calculate_metrics(portfolio, prices, settings.BASE_CURRENCY)
values_usd = {s: e["value"] for s, e in metrics["assets"].items()}
V_usd = metrics["total_value"]
missing_prices = metrics["missing_prices"]
prices_usd = {s: (prices.get(s) or {}).get("usd") for s in portfolio}

H = mq.entropy(values_usd)
H_norm = mq.normalized_entropy(values_usd)
HHI = mq.hhi(values_usd)
n_effective = mq.effective_assets(values_usd)
n_assets = sum(1 for v in values_usd.values() if v > 0)

# Registro de sessão: anota o valor nos momentos em que o app foi aberto.
# NÃO alimenta mais nenhuma métrica de risco — isso agora vem do preço
# histórico real. Fica como log intradiário entre os pontos diários, e só
# grava com avaliação completa (valor parcial viraria queda fictícia).
if bool(portfolio) and not missing_prices and price_error is None and V_usd > 0:
    append_value(V_usd)
    append_asset_values(values_usd)

# --- Histórico de preço real ---
price_history, history_error = {}, None
if asset_ids:
    try:
        price_history = get_price_history(asset_ids, days=settings.MARKET_HISTORY_DAYS)
    except MarketHistoryError as exc:
        history_error = str(exc)

# Duas séries que respondem perguntas diferentes:
#   real      -> quanto a carteira valia de fato em cada data (exige ledger)
#   projetada -> como a alocação de hoje teria se comportado
real_series = lg.historical_value_series(transactions, price_history) if has_ledger else []
projected_series = portfolio_value_series(portfolio, price_history)
market_series = real_series if len(real_series) >= 30 else projected_series
series_label = (
    "posições reais de cada data" if market_series is real_series and real_series
    else "alocação atual projetada sobre preços passados"
)
has_market_history = len(market_series) >= 30

asset_series = asset_value_series(portfolio, price_history)
risk = mq.risk_report(market_series)
vol_annual = mq.annualized_volatility(market_series)
vol_by_asset = mq.volatility_by_asset(asset_series)
corr_assets, corr_matrix = mq.correlation_matrix_from_history(asset_series)

cov_assets, cov_matrix = mq.covariance_matrix_from_history(
    asset_series, assets=list(values_usd.keys())
)
if cov_matrix is not None and cov_assets == list(values_usd.keys()):
    var_port = mq.portfolio_variance({a: values_usd[a] for a in cov_assets}, cov_matrix=cov_matrix)
    var_source = "covariância de preço histórico real (inclui correlação)"
elif vol_by_asset:
    var_port = mq.portfolio_variance(values_usd, vol_by_asset=vol_by_asset)
    var_source = "volatilidades individuais (correlação assumida zero)"
else:
    var_port = mq.portfolio_variance(values_usd)
    var_source = "sem histórico de preço — equivale ao HHI"

ledger_summary = lg.summary(transactions, prices_usd, market_series)
drawdown_curve = mq.drawdown_series(market_series)
current_drawdown = drawdown_curve[-1][1] if drawdown_curve else None

comparison = (
    bm.compare(market_series, price_history, asset_ids) if has_market_history else {}
)

active_alerts = al.collect(
    values_usd=values_usd,
    current_drawdown=current_drawdown,
    annualized_volatility=vol_annual,
    correlation_assets=corr_assets,
    correlation_matrix=corr_matrix,
    missing_prices=missing_prices,
    cache_age_seconds=market_age,
    has_ledger=has_ledger,
    assets_without_basis=asset_ids,
)

knowledge = kb.load_knowledge_base()

# -----------------------------------------------------------------------------
# Avisos globais
# -----------------------------------------------------------------------------
if price_error:
    st.error(f"Não foi possível obter cotações: {price_error}")
if history_error:
    st.error(f"Não foi possível obter o histórico de preços: {history_error}")

# -----------------------------------------------------------------------------
# Sidebar
# -----------------------------------------------------------------------------
with st.sidebar:
    st.header("Diagnóstico")
    st.metric("Valor da carteira", f"${V_usd:,.2f}")
    st.metric("Transações registradas", f"{len(transactions)}")
    st.metric("Idade do cache de preços", fmt_age(market_age))
    st.caption(f"Pasta de dados: `{settings.DATA_DIR}`")
    st.caption(
        f"IA: {'habilitada — ' + settings.OPENROUTER_MODEL if is_ai_enabled() else 'offline'}"
        f" · {calls_today()} chamada(s) hoje"
    )

    if st.button("Forçar atualização de preços", width="stretch"):
        clear_cache(settings.MARKET_CACHE_NAME)
        st.rerun()

    st.divider()
    st.caption(
        "Ferramenta de análise. Nada aqui é recomendação de investimento, e "
        "nenhuma métrica exibida tenta prever preço."
    )

# -----------------------------------------------------------------------------
# Abas
# -----------------------------------------------------------------------------
tab_wallet, tab_tx, tab_risk, tab_bench, tab_news, tab_chat = st.tabs(
    ["Carteira", "Transações", "Risco", "Comparação", "Notícias", "Chat"]
)

# ==========================================================
# CARTEIRA
# ==========================================================
with tab_wallet:
    if active_alerts:
        st.subheader("Avisos")
        for alert in active_alerts:
            render = {al.CRITICAL: st.error, al.WARNING: st.warning}.get(alert.severity, st.info)
            render(f"**{alert.title}** — {alert.detail}")
        st.divider()

    left, right = st.columns([1, 1], gap="large")

    with left:
        st.subheader("Carteira atual")

        if not portfolio:
            st.info(
                "Carteira vazia. Registre suas compras na aba **Transações** — "
                "assim o app calcula preço médio, PnL realizado e retorno."
            )
        else:
            rows = []
            for symbol, data in portfolio.items():
                holding = holdings.get(symbol)
                average = holding.avg_price_usd if holding else data.get("entry_price_usd")
                unrealized = (
                    holding.unrealized_pnl_usd(prices_usd.get(symbol)) if holding else None
                )
                rows.append(
                    {
                        "Ativo": symbol.upper(),
                        "Quantidade": f"{data.get('quantity', 0.0):g}",
                        "Preço médio": f"${average:,.2f}" if average else "—",
                        "Valor (USD)": f"${values_usd.get(symbol, 0.0):,.2f}",
                        "Peso": f"{(values_usd.get(symbol, 0.0) / V_usd * 100) if V_usd else 0:.1f}%",
                        "PnL aberto": f"${unrealized:,.2f}" if unrealized is not None else "—",
                    }
                )
            st.markdown(
                pd.DataFrame(rows).to_html(index=False, classes="custom-table"),
                unsafe_allow_html=True,
            )

            if not has_ledger:
                st.caption(
                    "Modo carteira digitada: sem livro-razão, não há preço médio nem PnL. "
                    "Use a aba Transações para migrar."
                )

        st.divider()
        st.subheader("Sobre os ativos")
        if not portfolio:
            st.caption("Adicione ativos para ver o contexto de cada um.")
        for symbol in portfolio:
            entry = kb.describe(symbol, knowledge)
            if not entry:
                continue
            with st.expander(f"{symbol.upper()} — {entry['perfil']}"):
                st.write(entry["descricao"])
                if entry["riscos"]:
                    st.markdown("**Riscos conhecidos**")
                    for risco in entry["riscos"]:
                        st.markdown(f"- {risco}")

        faltando = kb.missing(list(portfolio), knowledge)
        if faltando:
            st.caption(
                "Sem verbete em `data/knowledge_base.json`: "
                + ", ".join(s.upper() for s in faltando)
            )

    with right:
        st.subheader("Mercado agora")
        st.caption(
            f"{'cache' if market_from_cache else 'atualizado agora'} "
            f"({fmt_age(market_age)} atrás, TTL={settings.MARKET_CACHE_TTL}s)"
        )

        if not portfolio:
            st.info("Sem ativos para cotar.")
        else:
            for symbol, data in portfolio.items():
                unit = (data.get("currency") or settings.BASE_CURRENCY).lower()
                quote = prices.get(symbol) or {}
                local, usd = quote.get(unit), quote.get("usd")
                if local is None:
                    st.warning(f"{symbol.upper()}: sem preço em {unit.upper()}.")
                else:
                    line = f"**{symbol.upper()}**: {local:,.6f} {unit.upper()}"
                    if usd is not None and unit != "usd":
                        line += f"  |  USD: {usd:,.2f}"
                    st.write(line)

            st.divider()
            fig = plot_portfolio(metrics)
            if fig:
                st.pyplot(fig, clear_figure=True)
                plt.close(fig)

            # ---- Ticker ----
            items = "".join(
                f"<span>{label}</span>"
                for label in (
                    f"<b>Saldo:</b> ${V_usd:,.2f}",
                    f"<b>ℌ:</b> {H:.4f}",
                    f"<b>HHI:</b> {HHI:.4f}",
                    f"<b>σ²:</b> {var_port:.6f}",
                    f"<b>σ a.a.:</b> {fmt_pct(vol_annual)}",
                    f"<b>MDD:</b> {fmt_pct(risk['max_drawdown'])}",
                    f"<b>Sharpe:</b> {fmt(risk['sharpe'], '{:.2f}')}",
                )
            )
            st.html(
                f'<div class="quant-ticker"><div class="quant-ticker-inner">{items}{items}</div></div>'
            )

            EXPLANATIONS = {
                "Entropia (H)": (
                    r"H = -\sum_i w_i \ln(w_i)",
                    """
                    Mede diversificação, em nats. Máxima quando todos os ativos têm
                    peso igual; zero quando 100% está em um único ativo.

                    A **entropia normalizada** (H / ln n) põe o valor em [0, 1] e
                    permite comparar carteiras de tamanhos diferentes.
                    """,
                ),
                "HHI": (
                    r"HHI = \sum_i w_i^2",
                    """
                    Mede concentração. 1,0 = tudo em um ativo; 1/n = perfeitamente
                    distribuído.

                    O **número efetivo de ativos** (1/HHI) é a leitura intuitiva:
                    5 moedas com 90% em BTC dão número efetivo perto de 1.
                    """,
                ),
                "Variância (σ²)": (
                    r"\sigma^2 = w^{T} \Sigma w",
                    """
                    Risco estrutural: concentração combinada com a volatilidade de
                    cada ativo.

                    Sem volatilidades individuais, Σ vira a identidade e σ² colapsa
                    exatamente no HHI. Aqui Σ vem do preço histórico real, então
                    captura também a correlação entre os ativos.
                    """,
                ),
                "Volatilidade (σ)": (
                    r"\sigma_{a.a.} = \mathrm{std}(r_t)\,\sqrt{T_{ano}/\Delta t}",
                    """
                    Desvio padrão dos retornos logarítmicos, anualizado em base 365
                    dias (cripto negocia 24/7).

                    Calculada sobre preço histórico real numa grade diária.
                    """,
                ),
                "Máximo drawdown": (
                    r"MDD = \min_t \left( \frac{V_t}{\max_{s \le t} V_s} - 1 \right)",
                    """
                    Maior queda do pico ao vale. Mede perda realizada, não oscilação
                    — e por isso é considerado obrigatório em análise de carteira
                    cripto.

                    Cuidado com a assimetria: cair 50% exige subir 100% para voltar.
                    """,
                ),
                "Sharpe e Sortino": (
                    r"S = \frac{R_a - R_f}{\sigma_a} \qquad Sortino = \frac{R_a - R_f}{\sigma_{baixa}}",
                    """
                    Retorno por unidade de risco. O Sharpe usa a volatilidade total;
                    o Sortino só a de baixa.

                    Para cripto o Sortino costuma dizer mais: subir forte não é
                    risco, mas o Sharpe pune os dois lados igualmente.
                    """,
                ),
            }
            choice = st.selectbox("Entenda a métrica:", list(EXPLANATIONS))
            formula, description = EXPLANATIONS[choice]
            st.latex(formula)
            st.markdown(textwrap.dedent(description).strip())

    st.divider()
    st.subheader("Adicionar ou ajustar ativo")
    st.caption(
        "Use isto apenas para definir a **moeda de exibição** ou operar sem "
        "livro-razão. Para registrar compras e vendas, use a aba Transações."
    )
    with st.form("add_asset_form"):
        c1, c2, c3 = st.columns(3)
        raw_symbol = c1.text_input("ID CoinGecko", placeholder="ex: bitcoin")
        qty = c2.number_input("Quantidade", min_value=0.0, step=0.000001, format="%.6f")
        currency = c3.selectbox(
            "Moeda de exibição",
            options=settings.SUPPORTED_CURRENCIES,
            index=settings.SUPPORTED_CURRENCIES.index(settings.BASE_CURRENCY),
            format_func=str.upper,
        )
        if st.form_submit_button("Salvar"):
            symbol = normalize_coingecko_id(raw_symbol)
            if not symbol or not looks_like_valid_id(symbol):
                st.error("Informe um ID CoinGecko válido (letras, números e hífen).")
            else:
                save_portfolio(
                    upsert_asset(legacy_portfolio, symbol, qty, currency)
                )
                st.success(f"Salvo: {symbol} em {currency.upper()}")
                st.rerun()

    if legacy_portfolio:
        with st.expander("Remover ativo da carteira digitada"):
            target = st.selectbox(
                "Ativo", options=sorted(legacy_portfolio), format_func=str.upper
            )
            if st.button("Remover"):
                save_portfolio(remove_asset(legacy_portfolio, target))
                st.rerun()

# ==========================================================
# TRANSAÇÕES
# ==========================================================
with tab_tx:
    st.subheader("Livro-razão")
    st.caption(
        "As posições são **derivadas** destas transações. Custo médio ponderado "
        "— o mesmo método exigido pela Receita Federal para ganho de capital."
    )

    if has_ledger:
        s = ledger_summary
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Investido (posição atual)", f"${s['invested_usd']:,.2f}")
        c2.metric("PnL aberto", fmt(s["unrealized_pnl_usd"], "${:+,.2f}"))
        c3.metric("PnL realizado", f"${s['realized_pnl_usd']:+,.2f}")
        c4.metric("Taxas pagas", f"${s['fees_usd']:,.2f}")

        c5, c6, c7 = st.columns(3)
        c5.metric("PnL aberto (%)", fmt(s["unrealized_pnl_pct"], "{:+,.2f}%"))
        c6.metric(
            "Retorno da carteira (TWR)",
            fmt_pct(s["time_weighted_return"]),
            help="Neutraliza aportes e resgates. É o número comparável com um benchmark.",
        )
        c7.metric(
            "Retorno do seu dinheiro (MWR)",
            fmt_pct(s["money_weighted_return"]),
            help="Anualizado. Conta o timing dos seus aportes — é o que o bolso sentiu.",
        )

        if s["time_weighted_return"] is not None and s["money_weighted_return"] is not None:
            st.caption(
                "TWR mede a carteira; MWR mede as suas decisões de quando aportar. "
                "Divergência grande entre os dois é informação sobre timing, não erro de conta."
            )
        st.divider()

    st.markdown("#### Registrar transação")
    with st.form("tx_form", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        tx_asset = c1.text_input("ID CoinGecko", placeholder="ex: bitcoin")
        tx_kind = c2.selectbox(
            "Operação", options=[lg.BUY, lg.SELL],
            format_func=lambda k: "Compra" if k == lg.BUY else "Venda",
        )
        tx_date = c3.date_input("Data", value=datetime.now().date())

        c4, c5, c6 = st.columns(3)
        tx_qty = c4.number_input("Quantidade", min_value=0.0, step=0.00000001, format="%.8f")
        tx_price = c5.number_input("Preço unitário (USD)", min_value=0.0, step=0.01, format="%.2f")
        tx_fee = c6.number_input("Taxa (USD)", min_value=0.0, step=0.01, format="%.2f")

        tx_note = st.text_input("Observação (opcional)")

        if st.form_submit_button("Registrar"):
            symbol = normalize_coingecko_id(tx_asset)
            if not symbol or not looks_like_valid_id(symbol):
                st.error("Informe um ID CoinGecko válido.")
            else:
                try:
                    stamp = datetime(
                        tx_date.year, tx_date.month, tx_date.day, tzinfo=timezone.utc
                    ).timestamp()
                    lg.append_transaction(
                        lg.make_transaction(
                            asset=symbol, kind=tx_kind, quantity=tx_qty,
                            price_usd=tx_price, fee_usd=tx_fee,
                            timestamp=stamp, note=tx_note,
                        )
                    )
                    st.success("Transação registrada.")
                    st.rerun()
                except lg.LedgerError as exc:
                    st.error(f"Transação inválida: {exc}")

    if not has_ledger and legacy_portfolio:
        st.divider()
        st.markdown("#### Migrar carteira existente")
        st.caption(
            "Cria uma compra inicial para cada ativo já cadastrado. Sem preço de "
            "entrada conhecido, usa a cotação atual — e nesse caso o PnL nasce em "
            "zero, o que é honesto: a base de custo real é desconhecida."
        )
        if st.button("Gerar transações a partir da carteira atual"):
            seeded = lg.seed_from_portfolio(legacy_portfolio, prices_usd)
            if seeded:
                lg.write_transactions(seeded)
                st.success(f"{len(seeded)} transação(ões) criada(s).")
                st.rerun()
            else:
                st.warning("Nada a migrar (sem quantidade ou sem cotação).")

    if has_ledger:
        st.divider()
        st.markdown("#### Histórico")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Data": as_date(t.timestamp),
                        "Ativo": t.asset.upper(),
                        "Operação": "Compra" if t.kind == lg.BUY else "Venda",
                        "Quantidade": f"{t.quantity:g}",
                        "Preço (USD)": f"${t.price_usd:,.2f}",
                        "Taxa": f"${t.fee_usd:,.2f}",
                        "Total": f"${t.cash_flow_usd:+,.2f}",
                        "Nota": t.note,
                    }
                    for t in reversed(transactions)
                ]
            ),
            hide_index=True,
            width="stretch",
        )

        with st.expander("Remover transação"):
            labels = [
                f"{i}: {as_date(t.timestamp)} — {t.kind} {t.quantity:g} {t.asset.upper()}"
                for i, t in enumerate(transactions)
            ]
            chosen = st.selectbox("Transação", options=range(len(labels)),
                                  format_func=lambda i: labels[i])
            if st.button("Remover transação"):
                lg.delete_transaction(chosen)
                st.rerun()

# ==========================================================
# RISCO
# ==========================================================
with tab_risk:
    st.subheader("Risco e retorno")

    if not has_market_history:
        st.warning("Histórico de preço insuficiente para calcular risco.")
    else:
        days = (market_series[-1][0] - market_series[0][0]) / 86400.0
        st.caption(
            f"Base: preço histórico real da CoinGecko — {len(market_series)} pontos "
            f"diários cobrindo {days:.0f} dias, usando **{series_label}**."
        )

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Volatilidade (a.a.)", fmt_pct(risk["annualized_volatility"]))
    r2.metric("Máximo drawdown", fmt_pct(risk["max_drawdown"]))
    r3.metric("VaR 95% (1 dia)", fmt_pct(risk["var_95"]))
    r4.metric("CVaR 95% (1 dia)", fmt_pct(risk["cvar_95"]))

    r5, r6, r7, r8 = st.columns(4)
    r5.metric("Sharpe", fmt(risk["sharpe"], "{:.2f}"))
    r6.metric("Sortino", fmt(risk["sortino"], "{:.2f}"))
    r7.metric("Calmar", fmt(risk["calmar"], "{:.2f}"))
    r8.metric("Retorno do período", fmt(risk["total_return_pct"], "{:+,.2f}%"))

    st.divider()
    st.subheader("Estrutura da carteira")
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Entropia (H)", f"{H:.4f}")
    s2.metric("Entropia normalizada", f"{H_norm:.4f}")
    s3.metric("HHI", f"{HHI:.4f}")
    s4.metric("Nº efetivo de ativos", f"{n_effective:.2f}",
              help=f"1/HHI. São {n_assets} ativos com valor > 0.")
    st.metric("Variância (σ²)", f"{var_port:.6f}")
    st.caption(f"Fonte da covariância: {var_source}.")

    st.divider()
    st.subheader("Curva de drawdown")
    if len(drawdown_curve) >= 2:
        fig_dd, ax = plt.subplots(figsize=(10, 3))
        ax.fill_between(
            [datetime.fromtimestamp(t) for t, _ in drawdown_curve],
            [d * 100 for _, d in drawdown_curve], 0, color="#ff4444", alpha=0.45,
        )
        ax.set_ylabel("drawdown (%)")
        ax.set_title("Distância do pico histórico")
        fig_dd.autofmt_xdate(rotation=25)
        fig_dd.patch.set_alpha(0)
        st.pyplot(fig_dd, clear_figure=True)
        plt.close(fig_dd)
    else:
        st.info("Histórico insuficiente.")

    st.divider()
    st.subheader("Correlação entre ativos")
    if corr_matrix is not None and len(corr_assets) >= 2:
        st.dataframe(
            pd.DataFrame(
                corr_matrix,
                index=[a.upper() for a in corr_assets],
                columns=[a.upper() for a in corr_assets],
            ).style.format("{:.2f}").background_gradient(cmap="RdYlGn_r", vmin=-1, vmax=1),
            width="stretch",
        )
        st.caption(
            "Correlação alta esvazia a diversificação: um HHI baixo não protege se "
            "todos os ativos caem juntos."
        )
    else:
        st.info("Histórico insuficiente para correlação.")

    if vol_by_asset:
        st.subheader("Volatilidade anualizada por ativo")
        st.markdown(
            pd.DataFrame(
                [
                    {"Ativo": a.upper(), "σ anualizada": f"{v * 100:.1f}%"}
                    for a, v in sorted(vol_by_asset.items(), key=lambda i: i[1], reverse=True)
                ]
            ).to_html(index=False, classes="custom-table"),
            unsafe_allow_html=True,
        )

# ==========================================================
# COMPARAÇÃO
# ==========================================================
with tab_bench:
    st.subheader("Comparação com referências")

    if not comparison or not comparison.get("series"):
        st.info("Histórico de preço insuficiente para comparar.")
    else:
        st.success(bm.verdict(comparison))
        st.caption(
            "**Bitcoin (buy & hold)** é o custo de oportunidade direto. "
            "**Cesta igual** distribui o mesmo capital igualmente entre os seus "
            "ativos e isola *seleção* de *alocação*: se ela vai melhor, o problema "
            "não foi escolher as moedas, foi o peso de cada uma."
        )

        fig_bm, ax = plt.subplots(figsize=(10, 4))
        for name, series in comparison["series"].items():
            ax.plot(
                [datetime.fromtimestamp(t) for t, _ in series],
                [v for _, v in series],
                label=name,
                linewidth=2.0 if name == "Carteira" else 1.4,
            )
        ax.axhline(100, color="#888", linewidth=0.8, linestyle="--")
        ax.set_ylabel("base 100")
        ax.legend(frameon=False)
        fig_bm.autofmt_xdate(rotation=25)
        fig_bm.patch.set_alpha(0)
        st.pyplot(fig_bm, clear_figure=True)
        plt.close(fig_bm)

        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Série": name,
                        "Retorno": fmt(stats["total_return_pct"], "{:+,.1f}%"),
                        "Volatilidade (a.a.)": fmt_pct(stats["annualized_volatility"], 1),
                        "Máx. drawdown": fmt_pct(stats["max_drawdown"], 1),
                        "Sharpe": fmt(stats["sharpe"], "{:.2f}"),
                    }
                    for name, stats in comparison["stats"].items()
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Comparação de um período específico e de uma carteira específica. "
            "Não indica o que vai acontecer a seguir."
        )

# ==========================================================
# NOTÍCIAS
# ==========================================================
with tab_news:
    st.subheader("Notícias por ativo (Google News RSS)")
    if not portfolio:
        st.info("Adicione ativos para ver notícias.")
    else:
        for symbol in portfolio:
            try:
                payload, from_cache = get_or_update(
                    name=f"news_{symbol}.json",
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
                st.write("_Sem manchetes no momento._")
            for headline in headlines:
                st.write(f"- {headline}")
            st.divider()

# ==========================================================
# CHAT
# ==========================================================
with tab_chat:
    st.subheader("Chat com IA (opcional)")
    st.caption("Requer OPENROUTER_API_KEY no .env. Sem ela, fica offline.")

    context = {
        "portfolio": portfolio,
        "prices_usd": prices_usd,
        "values_usd": values_usd,
        "V_usd": V_usd,
        "entropy_H": H,
        "entropy_normalized": H_norm,
        "HHI": HHI,
        "effective_assets": n_effective,
        "portfolio_variance": var_port,
        "risk": risk,
        "ledger": ledger_summary,
        "benchmark_excess": comparison.get("excess") if comparison else None,
        "alerts": [a.as_dict() for a in active_alerts],
    }

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Valor total", f"${V_usd:,.2f}")
    c2.metric("Sharpe", fmt(risk["sharpe"], "{:.2f}"))
    c3.metric("Máx. drawdown", fmt_pct(risk["max_drawdown"]))
    c4.metric("Avisos ativos", f"{len(active_alerts)}")

    user_q = st.text_area("Pergunta (ex: 'minha carteira está concentrada?')", height=120)
    max_calls = st.slider(
        "Limite diário de chamadas", 0, 50, settings.AI_MAX_CALLS_PER_DAY
    )
    st.caption(f"Usadas hoje: {calls_today()} de {max_calls}.")

    if st.button("Perguntar"):
        if not user_q.strip():
            st.warning("Escreva uma pergunta antes de enviar.")
        else:
            st.markdown("### Resposta")
            st.write(
                ask_ai(
                    system_prompt=(
                        "Você é um assistente financeiro para criptomoedas. Você NÃO "
                        "inventa preços e NÃO faz previsões. Interpreta apenas os dados "
                        "fornecidos (carteira, métricas, avisos) de forma clara e direta. "
                        "Se faltar dado, você pede o dado. Você não dá recomendação de "
                        "investimento."
                    ),
                    user_prompt=(
                        "Contexto (JSON):\n"
                        f"{json.dumps(context, ensure_ascii=False, indent=2, default=str)}\n\n"
                        f"Pergunta do usuário:\n{user_q}"
                    ),
                    max_calls_per_day=max_calls,
                )
            )
