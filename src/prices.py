import requests
from config.settings import COINGECKO_URL

def get_prices(symbols, currency):
    ids = ','.join(symbols)
    url = f"{COINGECKO_URL}?ids={ids}&vs_currencies={currency}"
    response = requests.get(url)
    data = response.json()
    return data
