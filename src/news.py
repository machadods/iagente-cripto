"""news.py — manchetes gratuitas via Google News RSS.

RSS em vez de scraping de HTML: mais estável e sem quebrar a cada mudança de
layout.

Três correções em relação à versão anterior:

1. **Sem timeout.** ``feedparser.parse(url)`` faz a requisição por conta própria
   e não aceita timeout. Com o Google lento, a aba de notícias travava o app.
   Agora o download é feito com ``requests`` (com timeout) e o feedparser só
   recebe os bytes.
2. **Query não escapada.** O termo ia cru na URL; qualquer espaço ou ``&``
   gerava uma busca errada.
3. **Termo de busca ruim.** A busca usava o id CoinGecko literal, então
   ``avalanche-2`` procurava por "avalanche-2" e ``matic-network`` por
   "matic-network". Agora existe um mapa id -> termo legível.
"""
from __future__ import annotations

from typing import Dict, List, Optional
from urllib.parse import urlencode

import feedparser
import requests

from config import settings

# Ids CoinGecko cuja forma literal produz busca ruim no Google News.
_SEARCH_TERMS: Dict[str, str] = {
    "avalanche-2": "Avalanche AVAX",
    "matic-network": "Polygon MATIC",
    "polygon-ecosystem-token": "Polygon POL",
    "binancecoin": "BNB Binance",
    "the-open-network": "Toncoin TON",
    "shiba-inu": "Shiba Inu SHIB",
    "harmony": "Harmony ONE crypto",
    "render-token": "Render Network RNDR",
    "kusama": "Kusama KSM crypto",
    "internet-computer": "Internet Computer ICP",
    "wrapped-bitcoin": "Wrapped Bitcoin WBTC",
    "usd-coin": "USDC stablecoin",
    "staked-ether": "Lido staked ETH",
}


def search_term(coin_id: str) -> str:
    """Converte um id CoinGecko no melhor termo de busca disponível."""
    key = (coin_id or "").strip().lower()
    if not key:
        return ""
    if key in _SEARCH_TERMS:
        return _SEARCH_TERMS[key]
    # Fallback genérico: "avalanche-2" -> "avalanche 2"; hífen vira espaço.
    return key.replace("-", " ").strip()


def build_feed_url(query: str, language: str = "pt-BR", country: str = "BR") -> str:
    """Monta a URL do RSS com a query devidamente escapada."""
    params = {
        "q": query,
        "hl": language,
        "gl": country,
        "ceid": f"{country}:{language.split('-')[0]}",
    }
    return f"{settings.GOOGLE_NEWS_RSS}?{urlencode(params)}"


def get_news_headlines(
    query: str,
    limit: int = 5,
    timeout: Optional[float] = None,
    session: Optional[requests.Session] = None,
) -> List[str]:
    """Devolve até `limit` manchetes para o ativo.

    Nunca levanta exceção: notícia é um extra e não pode derrubar a página.
    Falha de rede, feed inválido ou termo sem resultado devolvem ``[]``.
    """
    term = search_term(query)
    if not term or limit <= 0:
        return []

    timeout = settings.NEWS_TIMEOUT if timeout is None else timeout
    http = session or requests
    url = build_feed_url(term)

    try:
        response = http.get(
            url, timeout=timeout, headers={"User-Agent": "IACrypto (+RSS reader)"}
        )
        response.raise_for_status()
        content = response.content
    except requests.RequestException:
        return []

    feed = feedparser.parse(content)

    headlines: List[str] = []
    for entry in getattr(feed, "entries", [])[:limit]:
        title = (getattr(entry, "title", "") or "").strip()
        if title and title not in headlines:
            headlines.append(title)
    return headlines
