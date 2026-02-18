import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import streamlit as st
from src.portfolio import load_portfolio, add_asset
from src.prices import get_prices
from src.analytics import calculate_metrics, format_portfolio, plot_portfolio
from src.ai import analyze_portfolio
from datetime import date

st.set_page_config(page_title="💹 IAgente Cripto", layout="wide")
st.title("💹 IAgente Cripto")

# Tela inicial com escolha de funcionalidade
option = st.selectbox("Escolha uma opção:", ["Carteira Cripto", "Chat com IA"])

# Carrega carteira
portfolio = load_portfolio()
currency = "BRL"

# --------------------- CARTEIRA CRIPTO ---------------------
if option == "Carteira Cripto":
    st.subheader("Resumo da Carteira")

    # Formulário para adicionar cripto
    with st.form(key="add_crypto_form"):
        st.write("Adicionar nova cripto à carteira:")
        symbol = st.text_input("Nome da cripto (ex: bitcoin)")
        qty_input = st.text_input("Quantidade (ex: 0.015 ou 1,9):")
        crypto_currency = st.selectbox("Moeda de cotação", ["brl", "usd", "btc"])
        submit_button = st.form_submit_button("Adicionar")

    if submit_button:
        if symbol and qty_input:
            try:
                qty = float(qty_input.replace(",", "."))
                if qty > 0:
                    add_asset(symbol, qty, crypto_currency)
                    st.success(f"{symbol.upper()} adicionado à carteira!")
                    portfolio = load_portfolio()  # recarrega a carteira
                else:
                    st.error("Quantidade deve ser maior que 0.")
            except ValueError:
                st.error("Quantidade inválida. Use apenas números, ex: 1.5 ou 1,9.")
        else:
            st.error("Preencha todos os campos.")

    if not portfolio:
        st.warning("Carteira vazia.")
    else:
        symbols = list(portfolio.keys())
        prices = get_prices(symbols, currency)
        metrics = calculate_metrics(portfolio, prices, currency)

        # Resumo textual da carteira completa
        st.text(format_portfolio(metrics, currency))

        # Gráfico da carteira completa
        try:
            img_file = plot_portfolio(metrics)
            st.image(img_file, width=400)
        except ValueError:
            st.warning("Não é possível gerar gráfico. Verifique os valores da carteira.")

        # Seleção de cripto para análise específica
        selected_crypto = st.selectbox("Selecionar Cripto para análise detalhada:", symbols)
        if selected_crypto:
            # Monta métrica específica da cripto selecionada
            asset_data = metrics["assets"][selected_crypto]
            single_metric = {
                "total_value": asset_data["value"],
                "assets": {selected_crypto: asset_data}
            }
            # Chama a IA apenas para essa cripto
            try:
                analysis = analyze_portfolio(single_metric, currency)
                st.subheader(f"Análise IA - {selected_crypto.upper()}")
                st.markdown(analysis)
            except Exception as e:
                st.error(f"Erro ao gerar análise da cripto: {e}")


# --------------------- CHAT COM IA ---------------------
elif option == "Chat com IA":
    if not portfolio:
        st.warning("Carteira vazia. Adicione ativos na seção Carteira Cripto antes de usar o chat.")
    else:
        metrics = calculate_metrics(portfolio, get_prices(list(portfolio.keys()), currency), currency)
        user_question = st.text_input("Faça uma pergunta sobre o mercado ou sua carteira:")

        if user_question:
            try:
                # Chama IA e recebe resposta em Markdown
                answer = analyze_portfolio(metrics, currency)
                
                # Exibe Markdown para melhor leitura
                st.markdown(answer)
            except Exception as e:
                st.error(f"Erro ao gerar análise: {e}")
