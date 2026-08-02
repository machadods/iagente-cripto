"""coingecko.py — utilidades compartilhadas dos clientes da CoinGecko.

`prices.py` (cotação instantânea) e `market_history.py` (série histórica) falam
com a mesma API, com as mesmas regras de rate limit e autenticação. O que é
comum aos dois mora aqui.
"""
from __future__ import annotations

from typing import Dict, Optional

import requests

from config import settings

# Erros transitórios: vale a pena tentar de novo.
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


def headers() -> Dict[str, str]:
    """Cabeçalhos da requisição, incluindo a chave Demo se estiver configurada.

    A chave é opcional: a API pública funciona sem ela, só com limite menor.
    """
    out = {"Accept": "application/json"}
    if settings.COINGECKO_API_KEY:
        out["x-cg-demo-api-key"] = settings.COINGECKO_API_KEY
    return out


def retry_delay(response: Optional[requests.Response], attempt: int) -> float:
    """Backoff exponencial (1s, 2s, 4s...), respeitando ``Retry-After``.

    A CoinGecko envia ``Retry-After`` em alguns 429; obedecer é mais educado e
    mais rápido que chutar o backoff.
    """
    if response is not None:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                return max(0.0, float(raw))
            except (TypeError, ValueError):
                pass
    return float(2**attempt)
