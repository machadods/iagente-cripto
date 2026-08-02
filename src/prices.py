"""prices.py — cotações via CoinGecko (/simple/price).

A versão anterior chamava ``response.raise_for_status()`` e deixava a exceção
subir. Como o Streamlit executa isso no topo do script, um 429 (rate limit) ou
uma instabilidade da API derrubava o app inteiro com um traceback na tela.

Agora:
  - erros de rede/HTTP viram :class:`PriceFetchError` (o chamador decide)
  - 429 e 5xx são reprocessados com backoff exponencial, respeitando o
    cabeçalho ``Retry-After`` quando a API o envia
  - a resposta é validada antes de ser devolvida
  - a chave Demo gratuita da CoinGecko é usada se estiver no .env
"""
from __future__ import annotations

import time
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Union

import requests

from config import settings
from src.coingecko import RETRY_STATUS, headers as _headers, retry_delay as _retry_delay

COINGECKO_URL = settings.COINGECKO_URL

Prices = Dict[str, Dict[str, float]]


class PriceFetchError(RuntimeError):
    """Falha ao obter cotações (rede, rate limit ou resposta inválida)."""


def _as_csv(value: Union[str, Iterable[str]]) -> str:
    """Normaliza lista ou string em CSV, sem duplicatas e sem itens vazios."""
    if isinstance(value, str):
        items: Sequence[str] = value.split(",")
    else:
        items = list(value or [])

    seen: List[str] = []
    for item in items:
        token = str(item).strip().lower()
        if token and token not in seen:
            seen.append(token)
    return ",".join(seen)




def _validate(payload: object) -> Prices:
    """Garante o formato ``{id: {moeda: preço}}``, descartando lixo."""
    if not isinstance(payload, dict):
        raise PriceFetchError(f"resposta inesperada da CoinGecko: {type(payload).__name__}")

    out: Prices = {}
    for coin_id, quotes in payload.items():
        if not isinstance(quotes, dict):
            continue
        clean: Dict[str, float] = {}
        for currency, price in quotes.items():
            try:
                value = float(price)
            except (TypeError, ValueError):
                continue
            if value == value:  # descarta NaN
                clean[str(currency).lower()] = value
        if clean:
            out[str(coin_id).lower()] = clean
    return out


def get_prices(
    ids: Union[str, Iterable[str]],
    vs_currencies: Union[str, Iterable[str]] = "usd",
    timeout: Optional[float] = None,
    retries: Optional[int] = None,
    session: Optional[requests.Session] = None,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> Prices:
    """Busca cotações na CoinGecko.

    Args:
        ids: ids CoinGecko (``["bitcoin", "ethereum"]`` ou ``"bitcoin,ethereum"``).
        vs_currencies: moedas de cotação (``"usd"`` ou ``["usd", "brl"]``).
        sleep_fn: injetável para os testes não dormirem de verdade. Resolvido
            aqui dentro, e não como valor default: um default ``time.sleep``
            seria capturado no import e ignoraria qualquer monkeypatch.

    Returns:
        ``{id: {moeda: preço}}``. Ids inexistentes simplesmente não aparecem —
        a CoinGecko os omite em silêncio, então quem chama precisa conferir.

    Raises:
        PriceFetchError: falha de rede, rate limit persistente ou payload inválido.
    """
    ids_csv = _as_csv(ids)
    currencies_csv = _as_csv(vs_currencies) or settings.BASE_CURRENCY

    # Sem ids não há o que pedir; a API responderia 400.
    if not ids_csv:
        return {}

    timeout = settings.COINGECKO_TIMEOUT if timeout is None else timeout
    attempts = max(1, settings.COINGECKO_RETRIES if retries is None else retries)
    http = session or requests
    sleep = sleep_fn if sleep_fn is not None else time.sleep

    params = {"ids": ids_csv, "vs_currencies": currencies_csv}
    last_error: Optional[str] = None

    for attempt in range(attempts):
        try:
            response = http.get(
                COINGECKO_URL, params=params, timeout=timeout, headers=_headers()
            )
        except requests.RequestException as exc:
            last_error = f"erro de rede: {exc}"
            if attempt < attempts - 1:
                sleep(_retry_delay(None, attempt))
                continue
            break

        if response.status_code in RETRY_STATUS:
            last_error = f"HTTP {response.status_code} da CoinGecko"
            if attempt < attempts - 1:
                sleep(_retry_delay(response, attempt))
                continue
            break

        if response.status_code >= 400:
            raise PriceFetchError(f"HTTP {response.status_code} da CoinGecko")

        try:
            return _validate(response.json())
        except ValueError as exc:  # JSON malformado
            raise PriceFetchError(f"JSON inválido da CoinGecko: {exc}") from exc

    raise PriceFetchError(last_error or "falha ao consultar a CoinGecko")
