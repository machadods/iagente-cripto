"""market_history.py — série histórica de preços real (CoinGecko /market_chart).

Por que este módulo existe
--------------------------
Até aqui, todo o motor de risco rodava sobre ``data/history.csv``: o valor da
carteira anotado **quando o usuário abria o app**. Isso não é uma série temporal
de mercado — é uma série temporal de comportamento de uso. Sharpe, Sortino, VaR
e drawdown calculados em cima disso medem com que frequência alguém clicou.

Os números do projeto ilustram o tamanho do problema: 208 amostras cobrindo
cerca de 20 horas, com 83 pares separados por menos de 60 segundos. Anualizar
volatilidade a partir daí é estatística vazia.

Aqui buscamos o preço histórico de verdade: ``/coins/{id}/market_chart``
devolve 366 pontos diários cobrindo um ano inteiro, por ativo, de graça.

Reconstrução da carteira
------------------------
``portfolio_value_series`` aplica as quantidades **atuais** aos preços passados.
Isso não é o valor histórico real da carteira (as posições mudaram ao longo do
tempo) e o módulo não finge que é: é a resposta para "como a alocação de hoje
teria se comportado no último ano". Para análise de risco é justamente o que se
quer — mede a exposição atual, não a biografia da conta.
"""
from __future__ import annotations

import time
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import requests

from config import settings
from src.cache import get_or_update, make_signature
from src.coingecko import RETRY_STATUS, headers, retry_delay

Point = Tuple[float, float]
PriceHistory = Dict[str, List[Point]]


class MarketHistoryError(RuntimeError):
    """Falha ao obter a série histórica (rede, rate limit ou payload inválido)."""


def _chart_url(coin_id: str) -> str:
    return f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart"


def _parse_prices(payload: object) -> List[Point]:
    """Converte ``{"prices": [[ms, preço], ...]}`` em ``[(segundos, preço)]``.

    A CoinGecko devolve o timestamp em **milissegundos**; o resto do projeto
    trabalha em segundos (epoch), como ``time.time()``.
    """
    if not isinstance(payload, dict):
        raise MarketHistoryError(
            f"resposta inesperada da CoinGecko: {type(payload).__name__}"
        )

    raw = payload.get("prices")
    if not isinstance(raw, list):
        raise MarketHistoryError("resposta sem a chave 'prices'")

    out: List[Point] = []
    for entry in raw:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        try:
            timestamp = float(entry[0]) / 1000.0
            price = float(entry[1])
        except (TypeError, ValueError):
            continue
        if price > 0 and timestamp > 0:
            out.append((timestamp, price))

    out.sort(key=lambda point: point[0])
    return out


def fetch_market_chart(
    coin_id: str,
    vs_currency: str = "usd",
    days: int = 365,
    timeout: Optional[float] = None,
    retries: Optional[int] = None,
    session: Optional[requests.Session] = None,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> List[Point]:
    """Baixa a série histórica de um ativo. Devolve ``[(epoch_s, preço)]``.

    A granularidade é escolhida pela própria API a partir de ``days`` (diária
    acima de 90 dias). Não passamos ``interval`` de propósito: no plano
    gratuito ele é rejeitado.

    Raises:
        MarketHistoryError: rede, rate limit persistente ou payload inválido.
    """
    coin = (coin_id or "").strip().lower()
    if not coin:
        return []

    timeout = settings.COINGECKO_TIMEOUT if timeout is None else timeout
    attempts = max(1, settings.COINGECKO_RETRIES if retries is None else retries)
    http = session or requests
    sleep = sleep_fn if sleep_fn is not None else time.sleep

    params = {"vs_currency": (vs_currency or "usd").lower(), "days": str(int(days))}
    last_error: Optional[str] = None

    for attempt in range(attempts):
        try:
            response = http.get(
                _chart_url(coin), params=params, timeout=timeout, headers=headers()
            )
        except requests.RequestException as exc:
            last_error = f"erro de rede: {exc}"
            if attempt < attempts - 1:
                sleep(retry_delay(None, attempt))
                continue
            break

        if response.status_code in RETRY_STATUS:
            last_error = f"HTTP {response.status_code} da CoinGecko"
            if attempt < attempts - 1:
                sleep(retry_delay(response, attempt))
                continue
            break

        if response.status_code == 404:
            # ID inexistente: devolve vazio em vez de explodir. O app já avisa
            # separadamente sobre ativos sem cotação.
            return []

        if response.status_code >= 400:
            raise MarketHistoryError(f"HTTP {response.status_code} da CoinGecko")

        try:
            return _parse_prices(response.json())
        except ValueError as exc:
            raise MarketHistoryError(f"JSON inválido da CoinGecko: {exc}") from exc

    raise MarketHistoryError(last_error or "falha ao consultar a CoinGecko")


def get_price_history(
    ids: Iterable[str],
    days: Optional[int] = None,
    vs_currency: str = "usd",
    session: Optional[requests.Session] = None,
) -> PriceHistory:
    """Série histórica de vários ativos, com cache em disco por ativo.

    Uma chamada de rede por ativo, cacheada por ``MARKET_HISTORY_TTL`` (padrão
    6 h — dado diário não muda mais que isso). Um ativo que falhe não derruba os
    demais: ele apenas fica de fora do resultado.
    """
    horizon = settings.MARKET_HISTORY_DAYS if days is None else int(days)
    out: PriceHistory = {}

    for coin_id in ids or []:
        coin = str(coin_id).strip().lower()
        if not coin:
            continue

        try:
            payload, _from_cache = get_or_update(
                name=f"chart_{coin}.json",
                ttl_seconds=settings.MARKET_HISTORY_TTL,
                fetch_fn=lambda c=coin: {
                    "prices": [
                        list(point)
                        for point in fetch_market_chart(
                            c, vs_currency=vs_currency, days=horizon, session=session
                        )
                    ]
                },
                signature=make_signature(
                    {"id": coin, "days": horizon, "vs": vs_currency}
                ),
            )
        except MarketHistoryError:
            continue

        series = [
            (float(entry[0]), float(entry[1]))
            for entry in (payload or {}).get("prices") or []
            if isinstance(entry, (list, tuple)) and len(entry) >= 2
        ]
        if series:
            out[coin] = series

    return out


def _value_at(series: Sequence[Point], timestamp: float) -> Optional[float]:
    """Último preço conhecido em ou antes de `timestamp` (LOCF)."""
    found: Optional[float] = None
    for t, price in series:
        if t <= timestamp:
            found = price
        else:
            break
    return found


def portfolio_value_series(
    portfolio: Dict[str, Dict[str, object]],
    price_history: PriceHistory,
) -> List[Point]:
    """Reconstrói ``V(t)`` aplicando as quantidades **atuais** aos preços passados.

    Só considera instantes em que **todos** os ativos já têm preço — antes disso
    a soma seria parcial e apareceria como uma subida artificial no começo da
    série (o mesmo defeito que contaminava o ``history.csv`` gravado em sessão).

    Returns:
        ``[(epoch_s, valor_usd)]``, vazio se faltar dado para algum ativo.
    """
    holdings = {
        symbol: float((data or {}).get("quantity") or 0.0)
        for symbol, data in (portfolio or {}).items()
    }
    holdings = {s: q for s, q in holdings.items() if q > 0 and s in price_history}
    if not holdings:
        return []

    # A série só começa quando o ativo mais "novo" já tem cotação.
    start = max(price_history[symbol][0][0] for symbol in holdings)

    timestamps = sorted(
        {t for symbol in holdings for t, _ in price_history[symbol] if t >= start}
    )

    out: List[Point] = []
    for timestamp in timestamps:
        total = 0.0
        complete = True
        for symbol, quantity in holdings.items():
            price = _value_at(price_history[symbol], timestamp)
            if price is None:
                complete = False
                break
            total += quantity * price
        if complete and total > 0:
            out.append((timestamp, total))

    return out


def asset_value_series(
    portfolio: Dict[str, Dict[str, object]],
    price_history: PriceHistory,
) -> PriceHistory:
    """Série de valor por ativo (quantidade atual × preço histórico).

    Formato compatível com :func:`metrics_quant.covariance_matrix_from_history`,
    para a matriz de covariância sair de preço real em vez de snapshots.
    """
    out: PriceHistory = {}
    for symbol, data in (portfolio or {}).items():
        quantity = float((data or {}).get("quantity") or 0.0)
        series = price_history.get(symbol)
        if quantity <= 0 or not series:
            continue
        out[symbol] = [(t, quantity * price) for t, price in series]
    return out
