"""ledger.py — livro-razão de transações.

Por que este módulo existe
--------------------------
Até aqui a carteira era uma foto: ``{ativo: quantidade}`` digitada à mão. Com
isso o app não conseguia responder nada sobre o passado — quanto você pagou,
qual o ganho já realizado, quanto rendeu a carteira versus quanto renderam as
suas decisões de aporte. O ``entry_price_usd`` era um remendo: um preço único
por ativo, sobrescrito a cada edição, e que no arquivo real do projeto nem
existia.

O livro-razão inverte a relação: **as posições passam a ser derivadas das
transações**, não digitadas. Isso destrava custo médio real, PnL realizado, e a
série histórica de valor verdadeira (as posições que você de fato tinha em cada
data, e não a alocação de hoje projetada para trás).

Método de custo
---------------
Custo médio ponderado — o mesmo que a Receita Federal exige no Brasil para
apuração de ganho de capital. Cada compra dilui o preço médio; cada venda
realiza lucro contra esse médio e reduz o custo proporcionalmente.

FIFO daria um resultado diferente e é o padrão em outros países; se um dia
precisar, o ponto de troca é :func:`build_holdings`.

Formato do arquivo (``data/transactions.csv``)::

    timestamp,asset,kind,quantity,price_usd,fee_usd,note
    1735689600,bitcoin,buy,0.01,95000.0,2.5,aporte inicial
    1738368000,bitcoin,sell,0.004,102000.0,2.0,realizacao parcial
"""
from __future__ import annotations

import csv
import io
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

from config import settings
from src.storage import atomic_write_text

PathLike = Union[str, Path]
Point = Tuple[float, float]

FIELDS = ("timestamp", "asset", "kind", "quantity", "price_usd", "fee_usd", "note")

BUY = "buy"
SELL = "sell"
VALID_KINDS = (BUY, SELL)

SECONDS_PER_YEAR = 365.0 * 24 * 3600


class LedgerError(ValueError):
    """Transação inválida."""


@dataclass(frozen=True)
class Transaction:
    """Uma compra ou venda. Preço e taxa sempre em USD."""

    timestamp: float
    asset: str
    kind: str
    quantity: float
    price_usd: float
    fee_usd: float = 0.0
    note: str = ""

    @property
    def gross_usd(self) -> float:
        return self.quantity * self.price_usd

    @property
    def cash_flow_usd(self) -> float:
        """Fluxo de caixa do ponto de vista do investidor.

        Compra é saída (negativo), venda é entrada (positivo). Taxas sempre
        pioram o fluxo, nos dois sentidos.
        """
        if self.kind == BUY:
            return -(self.gross_usd + self.fee_usd)
        return self.gross_usd - self.fee_usd


@dataclass
class Holding:
    """Posição consolidada de um ativo."""

    asset: str
    quantity: float = 0.0
    cost_basis_usd: float = 0.0  # custo do que ainda está em carteira
    realized_pnl_usd: float = 0.0
    fees_usd: float = 0.0

    @property
    def avg_price_usd(self) -> Optional[float]:
        """Preço médio de aquisição do que resta. ``None`` se zerado."""
        if self.quantity <= 0:
            return None
        return self.cost_basis_usd / self.quantity

    def unrealized_pnl_usd(self, price_usd: Optional[float]) -> Optional[float]:
        if price_usd is None or self.quantity <= 0:
            return None
        return self.quantity * float(price_usd) - self.cost_basis_usd


def _path(path: Optional[PathLike] = None) -> Path:
    if path is not None:
        return Path(path)
    return settings.data_path(settings.TRANSACTIONS_FILENAME)


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def make_transaction(
    asset: str,
    kind: str,
    quantity: float,
    price_usd: float,
    fee_usd: float = 0.0,
    timestamp: Optional[float] = None,
    note: str = "",
) -> Transaction:
    """Valida e constrói uma transação.

    Raises:
        LedgerError: ativo vazio, tipo desconhecido, quantidade não positiva ou
            preço negativo.
    """
    symbol = str(asset or "").strip().lower()
    if not symbol:
        raise LedgerError("ativo vazio")

    operation = str(kind or "").strip().lower()
    if operation not in VALID_KINDS:
        raise LedgerError(f"tipo inválido: {kind!r} (use 'buy' ou 'sell')")

    qty = _to_float(quantity, 0.0)
    if qty <= 0:
        raise LedgerError("quantidade deve ser > 0")

    price = _to_float(price_usd, -1.0)
    if price < 0:
        raise LedgerError("preço não pode ser negativo")

    return Transaction(
        timestamp=float(time.time() if timestamp is None else timestamp),
        asset=symbol,
        kind=operation,
        quantity=qty,
        price_usd=price,
        fee_usd=max(0.0, _to_float(fee_usd, 0.0)),
        note=str(note or "").strip(),
    )


# -----------------------------------------------------------------------------
# Persistência
# -----------------------------------------------------------------------------
def read_transactions(path: Optional[PathLike] = None) -> List[Transaction]:
    """Lê o livro-razão, ordenado por data. Linhas inválidas são ignoradas.

    Nunca levanta: um CSV editado à mão com uma linha torta não pode impedir o
    app de subir.
    """
    target = _path(path)
    if not target.exists():
        return []

    out: List[Transaction] = []
    with target.open("r", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            try:
                out.append(
                    make_transaction(
                        asset=row.get("asset", ""),
                        kind=row.get("kind", ""),
                        quantity=row.get("quantity", 0),
                        price_usd=row.get("price_usd", 0),
                        fee_usd=row.get("fee_usd", 0),
                        timestamp=_to_float(row.get("timestamp"), -1.0),
                        note=row.get("note", ""),
                    )
                )
            except LedgerError:
                continue

    out.sort(key=lambda tx: tx.timestamp)
    return out


def write_transactions(
    transactions: Sequence[Transaction], path: Optional[PathLike] = None
) -> None:
    """Regrava o livro inteiro, de forma atômica."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\r\n")
    writer.writeheader()
    for tx in sorted(transactions, key=lambda t: t.timestamp):
        writer.writerow(
            {
                "timestamp": f"{tx.timestamp:.6f}",
                "asset": tx.asset,
                "kind": tx.kind,
                "quantity": f"{tx.quantity:.10f}",
                "price_usd": f"{tx.price_usd:.8f}",
                "fee_usd": f"{tx.fee_usd:.8f}",
                "note": tx.note,
            }
        )
    atomic_write_text(_path(path), buffer.getvalue())


def append_transaction(
    transaction: Transaction, path: Optional[PathLike] = None
) -> None:
    """Acrescenta uma transação, mantendo o arquivo ordenado por data.

    Reescreve o arquivo inteiro de propósito: lançamentos retroativos são o caso
    normal (você cadastra hoje uma compra de meses atrás), e um append cego
    deixaria o CSV fora de ordem.
    """
    write_transactions([*read_transactions(path), transaction], path)


def delete_transaction(index: int, path: Optional[PathLike] = None) -> bool:
    """Remove a transação na posição `index` (ordem cronológica)."""
    transactions = read_transactions(path)
    if not 0 <= index < len(transactions):
        return False
    del transactions[index]
    write_transactions(transactions, path)
    return True


# -----------------------------------------------------------------------------
# Consolidação
# -----------------------------------------------------------------------------
def build_holdings(
    transactions: Sequence[Transaction], until: Optional[float] = None
) -> Dict[str, Holding]:
    """Consolida as transações em posições, por custo médio ponderado.

    Args:
        until: considera apenas transações até este instante (para reconstruir
            a carteira em datas passadas).

    Venda maior que a posição é limitada ao que existe: o excedente é ignorado
    em vez de gerar quantidade negativa, que envenenaria todos os pesos do
    portfólio. É um erro de digitação provável, não uma posição vendida.
    """
    holdings: Dict[str, Holding] = {}

    for tx in sorted(transactions, key=lambda t: t.timestamp):
        if until is not None and tx.timestamp > until:
            break

        holding = holdings.setdefault(tx.asset, Holding(asset=tx.asset))
        holding.fees_usd += tx.fee_usd

        if tx.kind == BUY:
            holding.quantity += tx.quantity
            holding.cost_basis_usd += tx.gross_usd + tx.fee_usd
            continue

        # Venda
        sold = min(tx.quantity, holding.quantity)
        if sold <= 0:
            continue
        average = holding.cost_basis_usd / holding.quantity if holding.quantity > 0 else 0.0
        cost_removed = average * sold
        holding.realized_pnl_usd += sold * tx.price_usd - tx.fee_usd - cost_removed
        holding.quantity -= sold
        holding.cost_basis_usd -= cost_removed
        # Resíduo de ponto flutuante numa venda total.
        if holding.quantity <= 1e-12:
            holding.quantity = 0.0
            holding.cost_basis_usd = 0.0

    return holdings


def holdings_to_portfolio(
    holdings: Dict[str, Holding], currencies: Optional[Dict[str, str]] = None
) -> Dict[str, Dict[str, object]]:
    """Converte posições no formato de carteira usado pelo resto do app.

    Só inclui ativos com quantidade > 0: posições zeradas continuam no histórico
    de PnL realizado, mas não são mais patrimônio.
    """
    preferences = currencies or {}
    out: Dict[str, Dict[str, object]] = {}
    for asset, holding in holdings.items():
        if holding.quantity <= 0:
            continue
        position: Dict[str, object] = {
            "quantity": holding.quantity,
            "currency": preferences.get(asset, settings.BASE_CURRENCY),
        }
        average = holding.avg_price_usd
        if average and average > 0:
            position["entry_price_usd"] = average
        out[asset] = position
    return out


def realized_pnl_usd(holdings: Dict[str, Holding]) -> float:
    return float(sum(h.realized_pnl_usd for h in holdings.values()))


def unrealized_pnl_usd(
    holdings: Dict[str, Holding], prices_usd: Dict[str, float]
) -> Optional[float]:
    """PnL não realizado. ``None`` se faltar cotação para algum ativo em carteira."""
    total = 0.0
    for asset, holding in holdings.items():
        if holding.quantity <= 0:
            continue
        value = holding.unrealized_pnl_usd((prices_usd or {}).get(asset))
        if value is None:
            return None
        total += value
    return total


def total_invested_usd(holdings: Dict[str, Holding]) -> float:
    """Custo do que ainda está em carteira (base do PnL não realizado)."""
    return float(sum(h.cost_basis_usd for h in holdings.values()))


def total_fees_usd(holdings: Dict[str, Holding]) -> float:
    return float(sum(h.fees_usd for h in holdings.values()))


# -----------------------------------------------------------------------------
# Série histórica real
# -----------------------------------------------------------------------------
def historical_value_series(
    transactions: Sequence[Transaction],
    price_history: Dict[str, Sequence[Point]],
) -> List[Point]:
    """Valor da carteira ao longo do tempo, com as posições **de cada data**.

    Diferente de ``market_history.portfolio_value_series``, que aplica as
    quantidades de hoje aos preços passados. As duas respondem perguntas
    distintas e ambas são úteis:

    * esta        -> "quanto minha carteira valia de fato naquele dia"
    * a outra     -> "como a alocação de hoje teria se comportado"

    Para performance realizada, a resposta certa é esta. A série começa na
    primeira transação — antes disso não havia carteira.
    """
    ordered = sorted(transactions, key=lambda t: t.timestamp)
    if not ordered or not price_history:
        return []

    start = ordered[0].timestamp
    timestamps = sorted(
        {t for series in price_history.values() for t, _ in series if t >= start}
    )
    if not timestamps:
        return []

    out: List[Point] = []
    for stamp in timestamps:
        holdings = build_holdings(ordered, until=stamp)
        total = 0.0
        for asset, holding in holdings.items():
            if holding.quantity <= 0:
                continue
            price = _price_at(price_history.get(asset), stamp)
            if price is None:
                total = -1.0
                break
            total += holding.quantity * price
        if total >= 0:
            out.append((stamp, total))
    return out


def _price_at(series: Optional[Sequence[Point]], stamp: float) -> Optional[float]:
    """Último preço conhecido em ou antes de `stamp` (LOCF)."""
    if not series:
        return None
    found: Optional[float] = None
    for t, price in series:
        if t <= stamp:
            found = price
        else:
            break
    return found


# -----------------------------------------------------------------------------
# Retornos
# -----------------------------------------------------------------------------
def cash_flows(
    transactions: Sequence[Transaction],
    final_value_usd: Optional[float] = None,
    final_timestamp: Optional[float] = None,
) -> List[Point]:
    """Fluxos de caixa ``[(timestamp, valor)]`` para o cálculo de MWR.

    Compras são negativas, vendas positivas, e o valor atual da carteira entra
    como um resgate final hipotético.
    """
    flows = [(tx.timestamp, tx.cash_flow_usd) for tx in sorted(transactions, key=lambda t: t.timestamp)]
    if final_value_usd is not None and final_value_usd > 0:
        flows.append(
            (float(final_timestamp if final_timestamp is not None else time.time()), float(final_value_usd))
        )
    return flows


def _npv(rate: float, flows: Sequence[Point], t0: float) -> float:
    total = 0.0
    for stamp, amount in flows:
        years = (stamp - t0) / SECONDS_PER_YEAR
        total += amount / ((1.0 + rate) ** years)
    return total


def money_weighted_return(flows: Sequence[Point]) -> Optional[float]:
    """Retorno ponderado pelo dinheiro (XIRR), anualizado.

    Mede o desempenho **das suas decisões**: aportar antes de uma alta conta a
    favor, aportar antes de uma queda conta contra. É o retorno que o seu bolso
    sentiu.

    Resolvido por bisseção em vez de Newton: converge sempre dentro do intervalo
    testado, sem depender de chute inicial nem de derivada bem comportada.
    Devolve ``None`` se não houver troca de sinal nos fluxos (sem solução) ou se
    a taxa cair fora de ``[-99%, +10000%]``.
    """
    ordered = sorted(flows, key=lambda f: f[0])
    if len(ordered) < 2:
        return None

    amounts = [amount for _, amount in ordered]
    if not (any(a < 0 for a in amounts) and any(a > 0 for a in amounts)):
        return None

    t0 = ordered[0][0]
    if all(stamp == t0 for stamp, _ in ordered):
        return None

    low, high = -0.99, 100.0
    npv_low, npv_high = _npv(low, ordered, t0), _npv(high, ordered, t0)
    if npv_low * npv_high > 0:
        return None

    for _ in range(200):
        mid = (low + high) / 2.0
        npv_mid = _npv(mid, ordered, t0)
        if abs(npv_mid) < 1e-9:
            return float(mid)
        if npv_low * npv_mid < 0:
            high, npv_high = mid, npv_mid
        else:
            low, npv_low = mid, npv_mid

    return float((low + high) / 2.0)


def time_weighted_return(
    value_series: Sequence[Point], flows: Sequence[Point]
) -> Optional[float]:
    """Retorno ponderado pelo tempo (TWR), acumulado no período.

    Neutraliza o efeito de aportes e resgates: mede a performance **da carteira**,
    não das suas decisões de quando pôr dinheiro. É o número comparável com um
    benchmark — por isso fundos reportam TWR.

    A série é quebrada em subperíodos nas datas de fluxo; dentro de cada trecho
    o retorno é ``V_fim / (V_início + fluxo) - 1``, e o total é o produto.
    """
    series = sorted(
        ((float(t), float(v)) for t, v in (value_series or []) if math.isfinite(v)),
        key=lambda p: p[0],
    )
    if len(series) < 2:
        return None

    # Fluxos externos apenas (o resgate final sintético não conta).
    by_time: Dict[float, float] = {}
    for stamp, amount in flows or []:
        by_time[float(stamp)] = by_time.get(float(stamp), 0.0) + float(amount)

    compounded = 1.0
    previous_time, previous_value = series[0]

    for stamp, value in series[1:]:
        # Fluxo é aporte quando o caixa sai do bolso (cash flow negativo).
        injected = -sum(
            amount for t, amount in by_time.items() if previous_time < t <= stamp
        )
        base = previous_value + injected
        if base > 0:
            compounded *= value / base
        previous_time, previous_value = stamp, value

    return float(compounded - 1.0)


def summary(
    transactions: Sequence[Transaction],
    prices_usd: Dict[str, float],
    value_series: Optional[Sequence[Point]] = None,
) -> Dict[str, object]:
    """Consolida o livro-razão num dicionário para a UI e para prompts de IA."""
    holdings = build_holdings(transactions)
    current_value = 0.0
    complete = True
    for asset, holding in holdings.items():
        if holding.quantity <= 0:
            continue
        price = (prices_usd or {}).get(asset)
        if price is None:
            complete = False
            continue
        current_value += holding.quantity * float(price)

    realized = realized_pnl_usd(holdings)
    unrealized = unrealized_pnl_usd(holdings, prices_usd)
    invested = total_invested_usd(holdings)

    flows = cash_flows(transactions, current_value if complete else None)

    return {
        "transactions": len(transactions),
        "assets": len([h for h in holdings.values() if h.quantity > 0]),
        "current_value_usd": current_value if complete else None,
        "invested_usd": invested,
        "realized_pnl_usd": realized,
        "unrealized_pnl_usd": unrealized,
        "total_pnl_usd": (realized + unrealized) if unrealized is not None else None,
        "fees_usd": total_fees_usd(holdings),
        "unrealized_pnl_pct": (unrealized / invested * 100.0)
        if unrealized is not None and invested > 0
        else None,
        "money_weighted_return": money_weighted_return(flows),
        "time_weighted_return": time_weighted_return(value_series or [], flows)
        if value_series
        else None,
    }


def seed_from_portfolio(
    portfolio: Dict[str, Dict[str, object]],
    prices_usd: Dict[str, float],
    timestamp: Optional[float] = None,
) -> List[Transaction]:
    """Gera compras iniciais a partir de uma carteira digitada à mão.

    Ponte de migração para quem já tinha ``portfolio.json``. Usa
    ``entry_price_usd`` quando existe; senão, a cotação atual — e nesse caso o
    PnL nasce em zero, o que é honesto: a base de custo real é desconhecida.
    """
    when = float(time.time() if timestamp is None else timestamp)
    out: List[Transaction] = []
    for asset, data in (portfolio or {}).items():
        quantity = _to_float((data or {}).get("quantity"), 0.0)
        if quantity <= 0:
            continue
        price = _to_float((data or {}).get("entry_price_usd"), 0.0)
        if price <= 0:
            price = _to_float((prices_usd or {}).get(asset), 0.0)
        if price <= 0:
            continue
        out.append(
            make_transaction(
                asset=asset,
                kind=BUY,
                quantity=quantity,
                price_usd=price,
                timestamp=when,
                note="migrado de portfolio.json",
            )
        )
    return out


def assets_in(transactions: Iterable[Transaction]) -> List[str]:
    """Todos os ativos que já apareceram no livro, mesmo os zerados."""
    return sorted({tx.asset for tx in transactions or []})
