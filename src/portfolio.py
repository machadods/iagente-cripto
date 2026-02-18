import json
from pathlib import Path

FILE_PATH = Path("data/portfolio.json")

def load_portfolio():
    if not FILE_PATH.exists():
        return {}
    with open(FILE_PATH, "r") as f:
        return json.load(f)

def save_portfolio(data):
    with open(FILE_PATH, "w") as f:
        json.dump(data, f, indent=2)

def add_asset(symbol, quantity, currency):
    portfolio = load_portfolio()
    portfolio[symbol.lower()] = {
        "quantity": quantity,
        "currency": currency.lower()
    }
    save_portfolio(portfolio)
