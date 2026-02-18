from src.portfolio import add_asset, load_portfolio
from src.prices import get_prices
from src.analytics import calculate_metrics, format_portfolio
from src.ai import analyze_portfolio

def main():
    print("=== AGENTE CRIPTO ===")

    action = input("1 adicionar ativo | 2 analisar carteira: ")

    if action == "1":
        symbol = input("Nome da cripto (ex: bitcoin): ")
        qty = float(input("Quantidade: "))
        currency = input("Cotação (usd, brl, btc): ")

        add_asset(symbol, qty, currency)
        print("Ativo salvo.")

    elif action == "2":
        portfolio = load_portfolio()

        if not portfolio:
            print("Carteira vazia.")
            return

        currency = list(portfolio.values())[0]["currency"]
        symbols = list(portfolio.keys())

        prices = get_prices(symbols, currency)
        metrics = calculate_metrics(portfolio, prices, currency)
        portfolio_text = format_portfolio(metrics, currency.upper())
        # Terminal CLI
        print("\nResumo da Carteira:")
        print(portfolio_text)

        print("\nAnálise IA:")
        print(analysis)
        
        print("\nResumo numérico:")
        print(metrics)

        print("\nAnálise IA:")
        analysis = analyze_portfolio(metrics, currency.upper())
        print(analysis)

if __name__ == "__main__":
    main()
