# ai.py
import requests
from datetime import datetime
from config.settings import (
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    BASE_URL_OPENROUTER
)

def analyze_portfolio(metrics, currency, user_question=None):
    """
    Gera análise da carteira usando IA.
    Se user_question for None: análise completa da carteira.
    Se user_question for fornecida: resposta direcionada à pergunta.
    """
    assets_str = ""
    for symbol, data in metrics["assets"].items():
        price_formatted = f"{data['price']:,.2f}"
        value_formatted = f"{data['value']:,.2f}"
        allocation_pct = data.get("allocation", 0) * 100
        assets_str += f"{data['quantity']} {symbol.upper()} que valem {currency} {value_formatted} (preço unitário: {currency} {price_formatted}, alocação: {allocation_pct:.1f}%)\n"

    today = datetime.now().strftime("%d/%m/%Y")

    if user_question:
        # Se pergunta do usuário, usamos apenas o prompt da pergunta + contexto da carteira
        prompt = f"""
Você é um analista financeiro de criptomoedas.
Use os dados da carteira abaixo para responder de forma **curta, direta e objetiva** à pergunta do usuário.
Carteira (em {currency}, {today}):
{assets_str}

Pergunta do usuário: {user_question}
"""
    else:
        # Análise completa
        prompt = f"""
Você é um analista financeiro de criptomoedas. 
Gere uma análise detalhada da carteira abaixo em **português**. usando Markdown para títulos e listas curtas.
Use sempre a moeda informada ({currency}) e inclua a data da análise ({today}).

Dados da carteira:
Total: {metrics['total_value']:.2f} {currency}
Ativos:
{assets_str}

Inclua:
- Resumo do desempenho diário de cada cripto
- Concentração de risco
- Observações importantes
- Recomendação geral

Evite textos muito longos. Destaque valores importantes em negrito.
Use frases claras, explique os riscos e destaque valores.
"""

    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [{"role": "user", "content": prompt}]
    }

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json"
    }

    response = requests.post(BASE_URL_OPENROUTER, headers=headers, json=payload)
    data = response.json()
    return data["choices"][0]["message"]["content"]
