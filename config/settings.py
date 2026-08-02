"""settings.py — fonte única de verdade para caminhos e configuração.

Por que este módulo existe:
  Antes, cada módulo definia o seu próprio caminho relativo (``Path("data")``,
  ``os.path.join("data", "portfolio.json")``, ...). Caminho relativo depende do
  diretório de onde o processo foi iniciado, então rodar o app de qualquer pasta
  que não fosse a raiz do projeto fazia a carteira aparecer vazia e o histórico
  sumir — sem erro nenhum, só dados fantasma.

Agora todos os caminhos são absolutos e derivados da localização deste arquivo.

Override para testes/deploy:
  ``IACRYPTO_DATA_DIR`` troca a pasta de dados. Os módulos resolvem o caminho
  via :func:`data_path` **na hora da chamada**, então monkeypatch em
  ``settings.DATA_DIR`` também funciona.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Raiz do projeto = pasta que contém config/ (ou seja, um nível acima daqui).
ROOT_DIR = Path(__file__).resolve().parent.parent

# Carrega o .env da raiz explicitamente — load_dotenv() sem argumento procura a
# partir do CWD e falhava quando o app era iniciado de outra pasta.
load_dotenv(ROOT_DIR / ".env")

DATA_DIR = Path(os.getenv("IACRYPTO_DATA_DIR") or (ROOT_DIR / "data"))


def data_path(*parts: str) -> Path:
    """Resolve um caminho dentro da pasta de dados.

    Lê ``DATA_DIR`` no momento da chamada de propósito: assim os testes podem
    redirecionar a pasta inteira com um único monkeypatch.
    """
    return Path(DATA_DIR).joinpath(*parts)


def ensure_data_dir() -> Path:
    """Cria a pasta de dados se ela não existir e devolve o caminho."""
    d = Path(DATA_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


# -----------------------------------------------------------------------------
# Arquivos de dados
# -----------------------------------------------------------------------------
PORTFOLIO_FILENAME = "portfolio.json"
TRANSACTIONS_FILENAME = "transactions.csv"
HISTORY_FILENAME = "history.csv"
ASSET_HISTORY_FILENAME = "asset_history.csv"
USAGE_STATS_FILENAME = "usage_stats.json"
KNOWLEDGE_BASE_FILENAME = "knowledge_base.json"
MARKET_CACHE_NAME = "market_cache.json"

# Mantido porque `streamlit_app.py` e código antigo importam este nome.
DEFAULT_PORTFOLIO_FILE = data_path(PORTFOLIO_FILENAME)

# -----------------------------------------------------------------------------
# Cache (TTL em segundos)
# -----------------------------------------------------------------------------
# 5 min para preços é o intervalo recomendado pela própria CoinGecko para
# portfolio trackers no plano gratuito (100 req/min, 10k req/mês).
MARKET_CACHE_TTL = int(os.getenv("MARKET_CACHE_TTL", "300"))
NEWS_CACHE_TTL = int(os.getenv("NEWS_CACHE_TTL", "600"))

# Série histórica de preços (/coins/{id}/market_chart).
# Dado diário não muda mais de uma vez por dia; 6 h de TTL já é conservador e
# mantém o consumo em 1 chamada por ativo a cada 6 h.
MARKET_HISTORY_TTL = int(os.getenv("MARKET_HISTORY_TTL", "21600"))
# 365 dias é o teto do plano gratuito e dá granularidade diária.
MARKET_HISTORY_DAYS = int(os.getenv("MARKET_HISTORY_DAYS", "365"))

# -----------------------------------------------------------------------------
# Histórico da série temporal
# -----------------------------------------------------------------------------
HISTORY_COOLDOWN_SECONDS = int(os.getenv("HISTORY_COOLDOWN_SECONDS", "30"))
HISTORY_EPSILON = float(os.getenv("HISTORY_EPSILON", "1e-6"))
# Poda o CSV para não crescer sem limite (o app grava a cada rerun do Streamlit).
HISTORY_MAX_ROWS = int(os.getenv("HISTORY_MAX_ROWS", "20000"))
# dt mínimo entre dois pontos para calcular dV/dt. Sem isso, dois reruns
# separados por 0,4s viravam uma velocidade de dezenas de USD/s.
VELOCITY_MIN_DT_SECONDS = float(os.getenv("VELOCITY_MIN_DT_SECONDS", "60"))

# -----------------------------------------------------------------------------
# APIs externas
# -----------------------------------------------------------------------------
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
COINGECKO_MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"
COINGECKO_PRO_URL = "https://pro-api.coingecko.com/api/v3/simple/price"
# Chave Demo é opcional e gratuita; eleva o rate limit e dá cabeçalhos de quota.
COINGECKO_API_KEY = (os.getenv("COINGECKO_API_KEY") or "").strip()
COINGECKO_TIMEOUT = float(os.getenv("COINGECKO_TIMEOUT", "10"))
COINGECKO_RETRIES = int(os.getenv("COINGECKO_RETRIES", "3"))

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"
NEWS_TIMEOUT = float(os.getenv("NEWS_TIMEOUT", "8"))

BASE_URL_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_API_KEY = (os.getenv("OPENROUTER_API_KEY") or "").strip()
# Default alinhado com .env.example. Antes, config/ dizia "openrouter/auto" e
# src/ai.py dizia "openai/gpt-4o-mini" — duas fontes de verdade divergentes.
OPENROUTER_MODEL = (os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini").strip()
OPENROUTER_TIMEOUT = float(os.getenv("OPENROUTER_TIMEOUT", "25"))
AI_MAX_CALLS_PER_DAY = int(os.getenv("AI_MAX_CALLS_PER_DAY", "10"))
# Quantos dias de contador de uso manter em usage_stats.json.
AI_USAGE_RETENTION_DAYS = int(os.getenv("AI_USAGE_RETENTION_DAYS", "90"))

# -----------------------------------------------------------------------------
# Moedas
# -----------------------------------------------------------------------------
BASE_CURRENCY = "usd"
# Lista fixa. Antes, as opções do selectbox vinham das moedas já presentes na
# carteira, o que tornava impossível adicionar um ativo em uma moeda nova.
SUPPORTED_CURRENCIES = ("usd", "brl", "eur", "gbp", "jpy", "cad", "aud", "btc", "eth")

# -----------------------------------------------------------------------------
# Alertas
#
# Limiares de atenção sobre o estado ATUAL da carteira. Nenhum deles tenta
# antecipar preço: substituíram o antigo signal engine, que foi medido como
# anti-preditivo (correlação de postos -0,24 em 30 dias) e removido.
# -----------------------------------------------------------------------------
# Peso máximo de um único ativo antes de avisar.
ALERT_SINGLE_ASSET_LIMIT = float(os.getenv("ALERT_SINGLE_ASSET_LIMIT", "0.5"))
# HHI de 0,4 equivale a ~2,5 ativos efetivos.
ALERT_HHI_LIMIT = float(os.getenv("ALERT_HHI_LIMIT", "0.4"))
ALERT_DRAWDOWN_LIMIT = float(os.getenv("ALERT_DRAWDOWN_LIMIT", "-0.3"))
# 100% a.a. é o normal de cripto; acima disso vale registrar.
ALERT_VOLATILITY_LIMIT = float(os.getenv("ALERT_VOLATILITY_LIMIT", "1.0"))
ALERT_CORRELATION_LIMIT = float(os.getenv("ALERT_CORRELATION_LIMIT", "0.8"))

# -----------------------------------------------------------------------------
# Métricas de risco
# -----------------------------------------------------------------------------
# Cripto negocia 24/7: 365 dias, não 252 dias úteis.
TRADING_DAYS_PER_YEAR = 365
SECONDS_PER_YEAR = TRADING_DAYS_PER_YEAR * 24 * 3600
RISK_FREE_RATE_ANNUAL = float(os.getenv("RISK_FREE_RATE_ANNUAL", "0.0"))
VAR_CONFIDENCE = float(os.getenv("VAR_CONFIDENCE", "0.95"))

# Intervalo da grade regular usada para calcular retornos.
#
# O app amostra quando o usuário interage, então o Δt entre pontos varia de
# frações de segundo a horas. Escalar retornos por √Δt sobre intervalos muito
# curtos explode a estimativa: no histórico real do projeto, um salto de 18 s
# virava +10.209%/dia. E não poderia ser diferente — o preço de origem só muda
# a cada MARKET_CACHE_TTL, então uma variação observada em 18 s não é difusão
# de 18 s, é o cache tendo expirado.
#
# Reamostrar numa grade regular resolve estruturalmente: todos os Δt ficam
# iguais e a escala passa a ser conhecida. Nunca abaixo do TTL do cache.
RETURNS_RESAMPLE_SECONDS = max(
    MARKET_CACHE_TTL, int(os.getenv("RETURNS_RESAMPLE_SECONDS", "3600"))
)
