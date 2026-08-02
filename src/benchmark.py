"""benchmark.py — comparação da carteira com referências.

Por que isto importa
--------------------
"A carteira caiu 47% no ano" é um número sem referência. A pergunta que decide
alguma coisa é: **caiu mais ou menos que a alternativa óbvia?** Se o mercado
inteiro caiu 60%, -47% foi defesa; se o Bitcoin subiu 10%, a seleção de ativos
destruiu valor.

Duas referências, ambas construídas a partir do mesmo histórico de preço já
baixado (nenhuma chamada de rede extra além do BTC):

* **Buy & hold de Bitcoin** — o custo de oportunidade mais direto em cripto:
  "e se eu tivesse simplesmente comprado BTC e não feito mais nada".
* **Cesta igualmente ponderada** dos mesmos ativos — isola *seleção* de
  *alocação*. Se a cesta igual vai melhor, o problema não foi escolher as
  moedas, foi o peso dado a cada uma.

Todas as séries são normalizadas para a mesma base (100) no primeiro instante
comum, senão a comparação seria entre patrimônios de tamanhos diferentes.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from src import metrics_quant as mq

Point = Tuple[float, float]
Series = List[Point]

BITCOIN_ID = "bitcoin"


def normalize(series: Sequence[Point], base: float = 100.0) -> Series:
    """Reescala a série para começar em `base`, preservando os retornos."""
    clean = [
        (float(t), float(v))
        for t, v in (series or [])
        if math.isfinite(float(t)) and math.isfinite(float(v)) and float(v) > 0
    ]
    clean.sort(key=lambda point: point[0])
    if not clean:
        return []
    first = clean[0][1]
    return [(t, v / first * base) for t, v in clean]


def align(series_map: Dict[str, Sequence[Point]]) -> Dict[str, Series]:
    """Recorta todas as séries para a janela de tempo que todas cobrem.

    Sem isso, uma série que começa antes das outras pareceria ter rendimento
    extra só por ter mais tempo de estrada.
    """
    usable = {name: list(s) for name, s in (series_map or {}).items() if s}
    if not usable:
        return {}

    start = max(min(t for t, _ in s) for s in usable.values())
    end = min(max(t for t, _ in s) for s in usable.values())
    if end <= start:
        return {}

    out: Dict[str, Series] = {}
    for name, series in usable.items():
        window = [(t, v) for t, v in sorted(series) if start <= t <= end]
        if len(window) >= 2:
            out[name] = window
    return out


def buy_and_hold_series(
    price_history: Dict[str, Sequence[Point]],
    asset: str = BITCOIN_ID,
    initial_usd: float = 100.0,
) -> Series:
    """Valor de um aporte único no ativo, mantido sem mexer."""
    series = price_history.get(asset)
    if not series:
        return []
    clean = sorted((t, p) for t, p in series if p > 0)
    if len(clean) < 2:
        return []
    quantity = initial_usd / clean[0][1]
    return [(t, quantity * p) for t, p in clean]


def equal_weight_series(
    price_history: Dict[str, Sequence[Point]],
    assets: Optional[Sequence[str]] = None,
    initial_usd: float = 100.0,
) -> Series:
    """Cesta igualmente ponderada, comprada no início e mantida.

    Note que é *equal weight na compra*, não rebalanceada: os pesos derivam com
    o tempo, exatamente como aconteceria na prática sem intervenção.
    """
    names = [
        a for a in (assets if assets is not None else sorted(price_history))
        if price_history.get(a)
    ]
    if not names:
        return []

    aligned = align({a: price_history[a] for a in names})
    if len(aligned) != len(names):
        names = list(aligned)
    if not names:
        return []

    per_asset = initial_usd / len(names)
    quantities: Dict[str, float] = {}
    for asset in names:
        first_price = aligned[asset][0][1]
        if first_price <= 0:
            return []
        quantities[asset] = per_asset / first_price

    timestamps = sorted({t for asset in names for t, _ in aligned[asset]})
    out: Series = []
    for stamp in timestamps:
        total = 0.0
        complete = True
        for asset in names:
            price = _price_at(aligned[asset], stamp)
            if price is None:
                complete = False
                break
            total += quantities[asset] * price
        if complete and total > 0:
            out.append((stamp, total))
    return out


def _price_at(series: Sequence[Point], stamp: float) -> Optional[float]:
    found: Optional[float] = None
    for t, price in series:
        if t <= stamp:
            found = price
        else:
            break
    return found


def describe(series: Sequence[Point]) -> Dict[str, Optional[float]]:
    """Resumo comparável de uma série: retorno, volatilidade, drawdown, Sharpe."""
    return {
        "total_return_pct": mq.total_return_pct(series),
        "annualized_volatility": mq.annualized_volatility(series),
        "max_drawdown": mq.max_drawdown(series),
        "sharpe": mq.sharpe_ratio(series),
    }


def compare(
    portfolio_series: Sequence[Point],
    price_history: Dict[str, Sequence[Point]],
    assets: Optional[Sequence[str]] = None,
    base: float = 100.0,
) -> Dict[str, object]:
    """Compara a carteira com Bitcoin e com a cesta igualmente ponderada.

    Returns:
        ``series`` (normalizadas, já alinhadas na janela comum),
        ``stats`` (por referência) e ``excess`` (carteira menos referência, em
        pontos percentuais de retorno total).

    Referências que não puderem ser construídas simplesmente não aparecem — é
    o caso do Bitcoin quando ele não está no histórico baixado.
    """
    candidates: Dict[str, Sequence[Point]] = {"Carteira": portfolio_series}

    btc = buy_and_hold_series(price_history, BITCOIN_ID, base)
    if btc:
        candidates["Bitcoin (buy & hold)"] = btc

    names = list(assets) if assets is not None else sorted(price_history)
    if len(names) >= 2:
        basket = equal_weight_series(price_history, names, base)
        if basket:
            candidates["Cesta igual"] = basket

    aligned = align(candidates)
    if "Carteira" not in aligned:
        return {"series": {}, "stats": {}, "excess": {}, "assets": names}

    normalized = {name: normalize(series, base) for name, series in aligned.items()}
    stats = {name: describe(series) for name, series in normalized.items()}

    portfolio_return = stats["Carteira"]["total_return_pct"]
    excess: Dict[str, Optional[float]] = {}
    for name, values in stats.items():
        if name == "Carteira":
            continue
        reference = values["total_return_pct"]
        excess[name] = (
            portfolio_return - reference
            if portfolio_return is not None and reference is not None
            else None
        )

    return {"series": normalized, "stats": stats, "excess": excess, "assets": names}


def verdict(comparison: Dict[str, object]) -> str:
    """Frase curta dizendo se a carteira bateu as referências.

    Deliberadamente sem projeção: descreve o passado observado e nada mais.
    """
    excess = comparison.get("excess") or {}
    if not excess:
        return "Sem referência disponível para comparar."

    parts = []
    for name, value in excess.items():
        if value is None:
            continue
        verb = "acima" if value >= 0 else "abaixo"
        parts.append(f"{abs(value):.1f} p.p. {verb} de {name}")

    if not parts:
        return "Sem referência disponível para comparar."

    horizon = ""
    series = (comparison.get("series") or {}).get("Carteira") or []
    if len(series) >= 2:
        days = (series[-1][0] - series[0][0]) / 86400.0
        horizon = f" nos últimos {days:.0f} dias"

    return "No período" + horizon + ", a carteira ficou " + " e ".join(parts) + "."
