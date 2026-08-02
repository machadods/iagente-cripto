"""analytics.py — agregação da carteira e gráfico de alocação.

Camada fina entre a carteira crua e a UI: converte posições + cotações em
valores, alocações e um gráfico de pizza.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

import matplotlib

# Backend sem GUI: o Streamlit roda em servidor e o backend interativo padrão
# tenta abrir janela, o que trava ou emite warning dependendo do ambiente.
matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from config import settings  # noqa: E402

TEXT_COLOR = "#d7ffe9"
EDGE_COLOR = "#04120c"


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def calculate_metrics(
    portfolio: Dict[str, Dict[str, Any]],
    prices: Dict[str, Dict[str, float]],
    currency: str = settings.BASE_CURRENCY,
) -> Dict[str, Any]:
    """Calcula valor e alocação por ativo numa moeda de referência.

    Usa acesso tolerante a chave ausente: a versão anterior fazia
    ``data["quantity"]`` e levantava ``KeyError`` se a carteira tivesse sido
    editada à mão sem esse campo.

    Cada ativo ganha também ``has_price``, para a UI distinguir "vale zero" de
    "não veio cotação" — antes os dois casos apareciam como 0,00.
    """
    unit = (currency or settings.BASE_CURRENCY).lower()
    total = 0.0
    details: Dict[str, Dict[str, Any]] = {}

    for symbol, data in (portfolio or {}).items():
        quantity = _to_float((data or {}).get("quantity"))
        quote = (prices or {}).get(symbol) or {}
        raw_price = quote.get(unit)
        price = _to_float(raw_price)
        value = quantity * price

        details[symbol] = {
            "quantity": quantity,
            "price": price,
            "value": value,
            "has_price": raw_price is not None,
        }
        total += value

    for entry in details.values():
        entry["allocation"] = (entry["value"] / total) if total > 0 else 0.0

    return {
        "total_value": total,
        "currency": unit,
        "assets": details,
        "missing_prices": sorted(
            symbol for symbol, entry in details.items() if not entry["has_price"]
        ),
    }


def values_by_asset(metrics: Dict[str, Any]) -> Dict[str, float]:
    """Extrai ``{ativo: valor}`` — formato esperado por ``metrics_quant``."""
    return {
        symbol: _to_float(entry.get("value"))
        for symbol, entry in (metrics.get("assets") or {}).items()
    }


def format_portfolio(metrics: Dict[str, Any], currency: Optional[str] = None) -> str:
    """Resumo textual da carteira (usado em prompts e export)."""
    unit = (currency or metrics.get("currency") or settings.BASE_CURRENCY).upper()
    total_value = _to_float(metrics.get("total_value"))
    assets = metrics.get("assets") or {}

    lines = [f"Valor Total da Carteira: {unit} {total_value:,.2f}", "", "Ativos:"]
    for symbol, data in assets.items():
        quantity = _to_float(data.get("quantity"))
        price = _to_float(data.get("price"))
        value = _to_float(data.get("value"))
        allocation = _to_float(data.get("allocation")) * 100.0
        suffix = "" if data.get("has_price", True) else "  [sem cotação]"
        lines.append(
            f"- {symbol.upper()}: {quantity:g} unidades, "
            f"preço {unit} {price:,.2f}, valor {unit} {value:,.2f}, "
            f"alocação {allocation:.1f}%{suffix}"
        )
    return "\n".join(lines)


def plot_portfolio(metrics: Dict[str, Any]):
    """Pizza de alocação. Devolve a Figure ou ``None`` se não houver dados.

    Quem chama é responsável por fechar a figura (``plt.close(fig)`` ou
    ``st.pyplot(fig, clear_figure=True)``): sem isso, o Streamlit acumula uma
    figura por rerun e o matplotlib acaba emitindo o aviso de vazamento.
    """
    assets = metrics.get("assets") or {}

    labels = []
    sizes = []
    for symbol, data in assets.items():
        allocation = _to_float(data.get("allocation"))
        if allocation > 0:
            labels.append(symbol.upper())
            sizes.append(allocation)

    if not sizes:
        return None

    sizes_array = np.array(sizes, dtype=float)
    max_value = float(sizes_array.max())

    # Explode proporcional: fatias menores ficam mais afastadas do centro.
    if max_value > 0:
        explode = (max_value - sizes_array) / max_value * 0.041
    else:
        explode = np.zeros_like(sizes_array)

    fig, ax = plt.subplots(figsize=(6, 6))
    fig.patch.set_alpha(0)
    ax.set_facecolor("none")

    wedges, _ = ax.pie(
        sizes_array,
        labels=None,
        startangle=90,
        explode=explode,
        radius=0.85,
        wedgeprops={"linewidth": 1.5, "edgecolor": EDGE_COLOR},
    )

    legend = ax.legend(
        wedges,
        [f"{label} — {size * 100:.1f}%" for label, size in zip(labels, sizes_array)],
        title="Ativos",
        loc="center left",
        bbox_to_anchor=(1, 0.5),
        frameon=False,
        fontsize=12,
        title_fontsize=14,
    )
    plt.setp(legend.get_texts(), color=TEXT_COLOR)
    legend.get_title().set_color(TEXT_COLOR)

    ax.set_title(
        "Alocação da Carteira",
        loc="left",
        fontsize=18,
        pad=20,
        weight="bold",
        color=TEXT_COLOR,
    )
    ax.axis("equal")
    return fig
