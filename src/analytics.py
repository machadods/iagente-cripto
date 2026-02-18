import matplotlib.pyplot as plt

def calculate_metrics(portfolio, prices, currency):
    total = 0
    details = {}

    for symbol, data in portfolio.items():
        qty = data["quantity"]
        price = prices.get(symbol, {}).get(currency.lower(), 0)
        value = qty * price

        details[symbol] = {
            "quantity":qty,
            "price": price,
            "value": value
        }

        total += value

    for symbol in details:
        if total > 0:
            details[symbol]["allocation"] = details[symbol]["value"] / total
        else:
            details[symbol]["allocation"] = 0

    return {
        "total_value": total,
        "assets": details
    }
    
def format_portfolio(metrics, currency="BRL"):
    """
    Retorna um texto formatado da carteira para exibição.
    """
    total_value = metrics["total_value"]
    assets = metrics["assets"]

    lines = [f"Valor Total da Carteira: {currency} {total_value:,.2f}\n", "Ativos:"]
    for symbol, data in assets.items():
        qty = data.get("quantity", 0)
        price = data.get("price", 0)
        value = data.get("value", 0)
        allocation = data.get("allocation", 0) * 100
        lines.append(f"- {symbol.upper()}: {qty} unidades, preço {currency} {price:,.2f}, valor {currency} {value:,.2f}, alocação {allocation:.1f}%")

    return "\n".join(lines)

def plot_portfolio(metrics, filename="portfolio.png"):
    """
    Gera um gráfico de pizza da alocação da carteira.
    """
    assets = metrics["assets"]
    labels = []
    sizes = []

    for symbol, data in assets.items():
        allocation = data.get("allocation", 0)
        if allocation is None or allocation != allocation:  # verifica NaN
            allocation = 0
        labels.append(symbol.upper())
        sizes.append(allocation)

    # Se todas as alocações forem zero, não gera gráfico
    if all(size == 0 for size in sizes):
        print("Todos os valores são zero. Gráfico de pizza não gerado.")
        return None

    fig, ax = plt.subplots()
    ax.pie(sizes, labels=labels, autopct=lambda p: f"{p:.1f}%" if p > 0 else "", startangle=90)
    ax.axis('equal')  # Garante gráfico circular
    plt.title("Alocação da Carteira")
    plt.savefig(filename, bbox_inches="tight")
    plt.close()
    return filename
