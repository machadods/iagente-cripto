"""history.py — série temporal do valor do portfólio.

Dois arquivos:
  - ``history.csv``       -> ``t,V``            (valor total em USD)
  - ``asset_history.csv`` -> ``t,asset,value``  (valor por ativo em USD)

O segundo é novo e existe para viabilizar volatilidade e correlação **por
ativo** — sem ele, a "variância do portfólio" degenerava para o próprio HHI.

Sobre o Streamlit: o script inteiro roda de novo a cada interação, então gravar
sem controle enche o CSV de linhas redundantes. A regra de gravação é:

    grava se (passou o cooldown) OU (o valor mudou mais que epsilon)

Além disso o arquivo é mantido **monotônico em t**: o histórico real do projeto
tinha pares com Δt negativo, e isso fazia ``velocity()`` devolver ``None``.
"""
from __future__ import annotations

import csv
import io
import math
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

from config import settings
from src.storage import atomic_write_text, read_last_lines

PathLike = Union[str, Path]

Point = Tuple[float, float]
AssetPoint = Tuple[float, str, float]

# Mantido para compatibilidade com imports antigos.
HISTORY_PATH = settings.data_path(settings.HISTORY_FILENAME)

_FIELDS = ("t", "V")
_ASSET_FIELDS = ("t", "asset", "value")


def _history_path(path: Optional[PathLike] = None) -> Path:
    return Path(path) if path is not None else settings.data_path(settings.HISTORY_FILENAME)


def _asset_history_path(path: Optional[PathLike] = None) -> Path:
    return (
        Path(path)
        if path is not None
        else settings.data_path(settings.ASSET_HISTORY_FILENAME)
    )


def _finite(value: str) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


# -----------------------------------------------------------------------------
# Série do valor total
# -----------------------------------------------------------------------------
def read_history(
    limit: Optional[int] = None, path: Optional[PathLike] = None
) -> List[Point]:
    """Lê a série ``(t, V)`` já saneada.

    Saneamento aplicado:
      - descarta linhas com número inválido/NaN/infinito
      - descarta valores negativos (não existe portfólio de valor negativo)
      - ordena por ``t`` — o CSV real tinha timestamps fora de ordem, o que
        produzia Δt negativo e zerava a velocidade
    """
    target = _history_path(path)
    if not target.exists():
        return []

    rows: List[Point] = []
    with target.open("r", newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            t = _finite(record.get("t", ""))
            v = _finite(record.get("V", ""))
            if t is None or v is None or v < 0:
                continue
            rows.append((t, v))

    rows.sort(key=lambda point: point[0])

    if limit is not None and limit >= 0 and len(rows) > limit:
        return rows[-limit:]
    return rows


def last_point(path: Optional[PathLike] = None) -> Optional[Point]:
    """Último ponto gravado, lendo só o fim do arquivo.

    A versão anterior chamava ``read_history(limit=1)``, que percorria o CSV
    inteiro a cada rerun só para olhar uma linha.
    """
    target = _history_path(path)
    for line in reversed(read_last_lines(target, 5)):
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        t, v = _finite(parts[0]), _finite(parts[1])
        if t is not None and v is not None:
            return (t, v)
    return None


def append_value(
    value_usd: float,
    cooldown_seconds: Optional[int] = None,
    epsilon: Optional[float] = None,
    path: Optional[PathLike] = None,
    now: Optional[float] = None,
    max_rows: Optional[int] = None,
) -> bool:
    """Acrescenta um ponto se valer a pena. Devolve True se gravou.

    Args:
        now: injetável para testes (default: ``time.time()``).
        max_rows: poda o arquivo quando ele passa desse tamanho.

    O timestamp gravado nunca é menor ou igual ao anterior: se o relógio do
    sistema voltar (NTP, horário de verão), o ponto é deslocado 1 ms à frente
    para manter a série monotônica.
    """
    if not math.isfinite(value_usd) or value_usd < 0:
        return False

    cooldown = (
        settings.HISTORY_COOLDOWN_SECONDS if cooldown_seconds is None else cooldown_seconds
    )
    eps = settings.HISTORY_EPSILON if epsilon is None else epsilon
    limit = settings.HISTORY_MAX_ROWS if max_rows is None else max_rows

    timestamp = time.time() if now is None else float(now)
    target = _history_path(path)
    previous = last_point(target)

    if previous is not None:
        t_last, v_last = previous
        within_cooldown = (timestamp - t_last) < cooldown
        unchanged = abs(value_usd - v_last) <= eps
        if within_cooldown and unchanged:
            return False
        if timestamp <= t_last:
            timestamp = t_last + 0.001

    target.parent.mkdir(parents=True, exist_ok=True)
    is_new = not target.exists() or target.stat().st_size == 0

    with target.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=_FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow({"t": f"{timestamp:.6f}", "V": f"{value_usd:.6f}"})

    if limit > 0:
        prune_history(limit, path=target)
    return True


def prune_history(
    max_rows: Optional[int] = None, path: Optional[PathLike] = None
) -> int:
    """Mantém apenas as últimas `max_rows` linhas. Devolve quantas removeu.

    Sem isso o CSV cresce indefinidamente — o app grava a cada rerun e nada
    nunca era removido.
    """
    limit = settings.HISTORY_MAX_ROWS if max_rows is None else max_rows
    if limit <= 0:
        return 0

    target = _history_path(path)
    rows = read_history(path=target)
    if len(rows) <= limit:
        return 0

    kept = rows[-limit:]
    _write_all(target, kept)
    return len(rows) - len(kept)


def _write_all(target: Path, rows: Sequence[Point]) -> None:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_FIELDS, lineterminator="\r\n")
    writer.writeheader()
    for t, v in rows:
        writer.writerow({"t": f"{t:.6f}", "V": f"{v:.6f}"})
    atomic_write_text(target, buffer.getvalue())


# -----------------------------------------------------------------------------
# Série por ativo (base para volatilidade e correlação individuais)
# -----------------------------------------------------------------------------
def append_asset_values(
    values_by_asset: Dict[str, float],
    cooldown_seconds: Optional[int] = None,
    path: Optional[PathLike] = None,
    now: Optional[float] = None,
) -> bool:
    """Grava um snapshot ``(t, ativo, valor_usd)`` por ativo.

    Respeita o mesmo cooldown da série total para não inflar o arquivo.
    """
    if not values_by_asset:
        return False

    cooldown = (
        settings.HISTORY_COOLDOWN_SECONDS if cooldown_seconds is None else cooldown_seconds
    )
    timestamp = time.time() if now is None else float(now)
    target = _asset_history_path(path)

    last = _last_asset_timestamp(target)
    if last is not None:
        if (timestamp - last) < cooldown:
            return False
        if timestamp <= last:
            timestamp = last + 0.001

    target.parent.mkdir(parents=True, exist_ok=True)
    is_new = not target.exists() or target.stat().st_size == 0

    with target.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=_ASSET_FIELDS)
        if is_new:
            writer.writeheader()
        for asset, value in values_by_asset.items():
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(numeric) or numeric < 0:
                continue
            writer.writerow(
                {"t": f"{timestamp:.6f}", "asset": str(asset), "value": f"{numeric:.6f}"}
            )
    return True


def _last_asset_timestamp(target: Path) -> Optional[float]:
    for line in reversed(read_last_lines(target, 5)):
        parts = line.strip().split(",")
        if not parts:
            continue
        t = _finite(parts[0])
        if t is not None:
            return t
    return None


def read_asset_history(
    limit_snapshots: Optional[int] = None, path: Optional[PathLike] = None
) -> Dict[str, List[Point]]:
    """Devolve ``{ativo: [(t, valor_usd), ...]}`` ordenado por tempo.

    ``limit_snapshots`` limita quantos instantes distintos são considerados
    (não quantas linhas), já que cada instante gera uma linha por ativo.
    """
    target = _asset_history_path(path)
    if not target.exists():
        return {}

    raw: List[AssetPoint] = []
    with target.open("r", newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            t = _finite(record.get("t", ""))
            value = _finite(record.get("value", ""))
            asset = (record.get("asset") or "").strip().lower()
            if t is None or value is None or not asset or value < 0:
                continue
            raw.append((t, asset, value))

    if not raw:
        return {}

    if limit_snapshots is not None and limit_snapshots > 0:
        timestamps = sorted({t for t, _, _ in raw})
        if len(timestamps) > limit_snapshots:
            cutoff = timestamps[-limit_snapshots]
            raw = [row for row in raw if row[0] >= cutoff]

    series: Dict[str, List[Point]] = {}
    for t, asset, value in raw:
        series.setdefault(asset, []).append((t, value))
    for points in series.values():
        points.sort(key=lambda point: point[0])
    return series
