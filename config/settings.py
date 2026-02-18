import os
from dotenv import load_dotenv

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
OPENROUTER_MODEL = "openrouter/auto"

BASE_URL_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
