"""portfolio.py — leitura e gravação da carteira (JSON).

Schema de cada posição::

    "bitcoin": {
        "quantity": 0.015,           # float >= 0
        "currency": "brl",           # moeda de exibição
        "entry_price_usd": 42000.0   # opcional: base de custo para PnL
    }

O módulo normaliza tudo na entrada e na saída, então o resto do app pode
assumir os tipos sem ficar espalhando ``float(x or 0)`` por toda parte.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional, Union

from config import settings
from src.storage import atomic_write_text, read_json

PathLike = Union[str, Path]

Position = Dict[str, Any]
Portfolio = Dict[str, Position]

# Mantido para compatibilidade com imports antigos (`from src.portfolio import
# DEFAULT_PORTFOLIO_FILE`). Prefira `settings.data_path(...)` em código novo.
DEFAULT_PORTFOLIO_FILE = settings.DEFAULT_PORTFOLIO_FILE


def _resolve(path: Optional[PathLike] = None) -> Path:
    if path is not None:
        return Path(path)
    return settings.data_path(settings.PORTFOLIO_FILENAME)


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    # NaN/inf vindos de um JSON manipulado à mão contaminariam todas as métricas.
    if out != out or out in (float("inf"), float("-inf")):
        return default
    return out


def normalize_position(data: Any) -> Position:
    """Devolve uma posição com tipos garantidos.

    - ``quantity`` vira float e nunca fica negativa (posição vendida não é
      suportada e um valor negativo quebraria os pesos do portfólio).
    - ``currency`` vira minúscula, com fallback para a moeda base.
    - ``entry_price_usd`` só é mantido se for um número positivo; ausente
      significa "sem base de custo conhecida", e o PnL ignora o ativo.
    """
    src = data if isinstance(data, dict) else {}

    quantity = max(0.0, _to_float(src.get("quantity"), 0.0))
    currency = str(src.get("currency") or settings.BASE_CURRENCY).strip().lower()

    position: Position = {
        "quantity": quantity,
        "currency": currency or settings.BASE_CURRENCY,
    }

    entry = _to_float(src.get("entry_price_usd"), 0.0)
    if entry > 0:
        position["entry_price_usd"] = entry

    return position


def normalize_portfolio(raw: Any) -> Portfolio:
    """Normaliza chaves (símbolos) e valores (posições) da carteira inteira."""
    if not isinstance(raw, dict):
        return {}
    out: Portfolio = {}
    for symbol, data in raw.items():
        key = str(symbol).strip().lower()
        if not key:
            continue
        out[key] = normalize_position(data)
    return out


def load_portfolio(path: Optional[PathLike] = None) -> Portfolio:
    """Lê a carteira do disco.

    Arquivo ausente ou corrompido devolve ``{}`` em vez de explodir — o app
    precisa subir mesmo com o JSON quebrado, para o usuário poder recadastrar.
    """
    return normalize_portfolio(read_json(_resolve(path), default={}))


def save_portfolio(portfolio: Portfolio, path: Optional[PathLike] = None) -> None:
    """Grava a carteira normalizada, de forma atômica.

    Cria ``data/`` se necessário: antes, um clone limpo do repositório
    quebrava com ``FileNotFoundError`` no primeiro cadastro.
    """
    target = _resolve(path)
    clean = normalize_portfolio(portfolio)
    atomic_write_text(target, json.dumps(clean, ensure_ascii=False, indent=2))


def upsert_asset(
    portfolio: Portfolio,
    symbol: str,
    quantity: float,
    currency: str,
    entry_price_usd: Optional[float] = None,
    keep_existing_entry_price: bool = True,
) -> Portfolio:
    """Insere ou atualiza um ativo, devolvendo uma **nova** carteira.

    ``keep_existing_entry_price`` existe por causa de um bug real: o formulário
    regravava ``entry_price_usd`` com a cotação do momento a cada edição, então
    qualquer ajuste de quantidade zerava a base de custo e o PnL voltava para
    perto de 0%. Agora a base de custo só é definida quando ainda não existe ou
    quando o usuário informa uma explicitamente.
    """
    key = str(symbol).strip().lower()
    if not key:
        raise ValueError("symbol vazio")

    updated: Portfolio = dict(portfolio or {})
    previous = updated.get(key) or {}

    position = normalize_position(
        {"quantity": quantity, "currency": currency}
    )

    new_entry = _to_float(entry_price_usd, 0.0)
    old_entry = _to_float(previous.get("entry_price_usd"), 0.0)

    if new_entry > 0:
        position["entry_price_usd"] = new_entry
    elif keep_existing_entry_price and old_entry > 0:
        position["entry_price_usd"] = old_entry

    updated[key] = position
    return updated


def remove_asset(portfolio: Portfolio, symbol: str) -> Portfolio:
    """Remove um ativo, devolvendo uma nova carteira (no-op se não existir)."""
    key = str(symbol).strip().lower()
    return {k: v for k, v in (portfolio or {}).items() if k != key}


def invested_usd(portfolio: Portfolio) -> float:
    """Capital investido (base de custo) somando apenas posições que a têm.

    Ativos sem ``entry_price_usd`` são ignorados no denominador do PnL — antes
    eles entravam valendo 0 e mascaravam o retorno real.
    """
    total = 0.0
    for position in (portfolio or {}).values():
        entry = _to_float((position or {}).get("entry_price_usd"), 0.0)
        if entry <= 0:
            continue
        total += _to_float((position or {}).get("quantity"), 0.0) * entry
    return total


def covered_value_usd(portfolio: Portfolio, values_usd: Dict[str, float]) -> float:
    """Valor de mercado apenas dos ativos que têm base de custo.

    Comparar ``V_total`` com ``invested`` de um subconjunto inflaria o PnL, então
    o numerador precisa considerar exatamente o mesmo subconjunto.
    """
    total = 0.0
    for symbol, position in (portfolio or {}).items():
        if _to_float((position or {}).get("entry_price_usd"), 0.0) <= 0:
            continue
        total += _to_float((values_usd or {}).get(symbol), 0.0)
    return total


def pnl_pct(portfolio: Portfolio, values_usd: Dict[str, float]) -> Optional[float]:
    """PnL percentual sobre a base de custo, ou ``None`` se ela for desconhecida.

    ``None`` é deliberado: a versão anterior devolvia ``0.0`` quando não havia
    nenhum ``entry_price_usd`` — e como o arquivo real da carteira não tinha esse
    campo em nenhum ativo, o PnL exibido era sempre 0% e parecia um dado válido.
    """
    base = invested_usd(portfolio)
    if base <= 0:
        return None
    current = covered_value_usd(portfolio, values_usd)
    return (current - base) / base * 100.0
