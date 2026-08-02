"""signal_engine.py — classificação do estado da carteira.

Combina quatro sinais num score único e o traduz em ``bearish`` /
``normal`` / ``opportunity``.

Por que a fórmula mudou
-----------------------
A versão anterior somava grandezas cruas::

    score = 0.4·(dV/dt · 100) + 0.2·(-σ · 10) + 0.3·PnL% + 0.1·(H - HHI)

Três consequências medidas no histórico real do projeto:

* ``dV/dt`` sem limite. Um par de amostras separadas por 0,4 s produzia
  1,25 USD/s, e só esse termo já valia 50 pontos num score cuja fronteira era
  ±2. O estado ficava preso em "opportunity".
* ``PnL%`` entrava cru, então qualquer retorno acima de +6,7% classificava a
  carteira como oportunidade — independentemente de risco ou momentum.
* ``dV/dt`` em USD/s é absoluto, não relativo: uma carteira de US$ 1 milhão
  ganha sempre "mais por segundo" que uma de US$ 100, sem estar melhor.

Agora cada componente é normalizado (relativo ao tamanho da carteira, ao
horizonte de tempo ou ao número de ativos) e achatado com ``tanh`` para o
intervalo ``[-1, 1]``. O score final vive em ``[-10, 10]``, os pesos somam 1 e
nenhum termo consegue sozinho dominar o resultado.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional

from config import settings

# Escalas de referência: valor do componente que satura ~76% do intervalo.
# Escolhidas para representar "movimento claramente relevante" em cada eixo.
MOMENTUM_SCALE_PCT_PER_HOUR = 1.0   # ±1%/h de deriva do capital
VOLATILITY_SCALE_ANNUAL = 1.0       # 100% a.a. é o normal de cripto
PNL_SCALE_PCT = 20.0                # ±20% de retorno acumulado

DEFAULT_WEIGHTS: Dict[str, float] = {
    "momentum": 0.4,
    "volatility": 0.2,
    "pnl": 0.3,
    "diversification": 0.1,
}

SCORE_RANGE = 10.0


@dataclass
class SignalBreakdown:
    """Score final e a contribuição de cada componente.

    Existe para a UI conseguir explicar *por que* o estado é o que é, em vez de
    mostrar um número mágico.
    """

    score: float
    state: str
    components: Dict[str, float] = field(default_factory=dict)
    contributions: Dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        return {
            "score": self.score,
            "state": self.state,
            "components": dict(self.components),
            "contributions": dict(self.contributions),
        }


def _squash(value: Optional[float], scale: float) -> float:
    """Achata um valor para ``[-1, 1]`` com ``tanh(value / scale)``.

    ``tanh`` é preferível a um corte duro porque é suave: continua
    diferenciando 0,5 de 0,8 perto do centro e satura sem descontinuidade.
    """
    if value is None or not math.isfinite(value) or scale <= 0:
        return 0.0
    return float(math.tanh(value / scale))


def momentum_component(
    vdot: Optional[float], v_usd: Optional[float] = None
) -> float:
    """Deriva do capital, relativa ao tamanho da carteira.

    ``dV/dt`` em USD/s vira %/hora do próprio patrimônio, o que torna o sinal
    comparável entre carteiras de tamanhos diferentes. Sem ``v_usd`` (ou com
    carteira zerada) o componente é neutro.
    """
    if vdot is None or v_usd is None or v_usd <= 0:
        return 0.0
    pct_per_hour = (vdot * 3600.0 / v_usd) * 100.0
    return _squash(pct_per_hour, MOMENTUM_SCALE_PCT_PER_HOUR)


def volatility_component(annualized_vol: Optional[float]) -> float:
    """Risco de flutuação, com sinal invertido (mais volátil = pior).

    Espera volatilidade **anualizada** (0.8 = 80% a.a.). Sempre ``<= 0``.
    """
    if annualized_vol is None or not math.isfinite(annualized_vol):
        return 0.0
    return -_squash(abs(annualized_vol), VOLATILITY_SCALE_ANNUAL)


def pnl_component(pnl_pct: Optional[float]) -> float:
    """Retorno acumulado sobre a base de custo.

    ``None`` (sem ``entry_price_usd`` cadastrado) é neutro, não zero-lucro: não
    saber o preço de entrada é diferente de estar no zero a zero.
    """
    return _squash(pnl_pct, PNL_SCALE_PCT)


def diversification_component(
    entropy: Optional[float], hhi: Optional[float], n_assets: Optional[int] = None
) -> float:
    """Qualidade da alocação, em ``[-1, 1]``.

    Usa entropia **normalizada** (H/ln n) menos o HHI. A entropia crua não podia
    ser subtraída do HHI diretamente: uma cresce com ``ln n`` sem limite e a
    outra vive em ``[0, 1]``, então o termo aumentava só por haver mais ativos.
    """
    if entropy is None or hhi is None:
        return 0.0

    if n_assets and n_assets > 1:
        normalized = entropy / math.log(n_assets)
    else:
        normalized = 0.0

    return float(max(-1.0, min(1.0, normalized - hhi)))


def compute_signal_breakdown(
    pnl_pct: Optional[float],
    vdot: Optional[float],
    volatility: Optional[float],
    entropy: Optional[float],
    hhi: Optional[float],
    v_usd: Optional[float] = None,
    n_assets: Optional[int] = None,
    weights: Optional[Dict[str, float]] = None,
    bearish_threshold: Optional[float] = None,
    opportunity_threshold: Optional[float] = None,
) -> SignalBreakdown:
    """Calcula o score e devolve também a decomposição.

    Args:
        volatility: volatilidade **anualizada** em fração.
        v_usd: valor total da carteira, usado para relativizar o momentum.
        n_assets: nº de ativos com peso > 0, usado para normalizar a entropia.
    """
    active_weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    total_weight = sum(active_weights.values())
    if total_weight <= 0:
        raise ValueError("a soma dos pesos deve ser > 0")

    components = {
        "momentum": momentum_component(vdot, v_usd),
        "volatility": volatility_component(volatility),
        "pnl": pnl_component(pnl_pct),
        "diversification": diversification_component(entropy, hhi, n_assets),
    }

    contributions = {
        name: SCORE_RANGE * (active_weights.get(name, 0.0) / total_weight) * value
        for name, value in components.items()
    }
    score = float(sum(contributions.values()))

    state = classify_signal(
        score,
        bearish_threshold=bearish_threshold,
        opportunity_threshold=opportunity_threshold,
    )
    return SignalBreakdown(
        score=score, state=state, components=components, contributions=contributions
    )


def compute_signal_score(
    pnl_pct: Optional[float],
    vdot: Optional[float],
    volatility: Optional[float],
    entropy: Optional[float],
    hhi: Optional[float],
    v_usd: Optional[float] = None,
    n_assets: Optional[int] = None,
    weights: Optional[Dict[str, float]] = None,
) -> float:
    """Score em ``[-10, 10]``. Assinatura compatível com a versão anterior."""
    return compute_signal_breakdown(
        pnl_pct=pnl_pct,
        vdot=vdot,
        volatility=volatility,
        entropy=entropy,
        hhi=hhi,
        v_usd=v_usd,
        n_assets=n_assets,
        weights=weights,
    ).score


def classify_signal(
    score: float,
    bearish_threshold: Optional[float] = None,
    opportunity_threshold: Optional[float] = None,
) -> str:
    """Traduz o score em ``bearish`` / ``normal`` / ``opportunity``."""
    low = (
        settings.SIGNAL_BEARISH_THRESHOLD
        if bearish_threshold is None
        else bearish_threshold
    )
    high = (
        settings.SIGNAL_OPPORTUNITY_THRESHOLD
        if opportunity_threshold is None
        else opportunity_threshold
    )
    if low > high:
        raise ValueError("bearish_threshold não pode ser maior que opportunity_threshold")

    if not math.isfinite(score):
        return "normal"
    if score < low:
        return "bearish"
    if score > high:
        return "opportunity"
    return "normal"


def explain_signal(breakdown: SignalBreakdown, limit: int = 2) -> str:
    """Frase curta com os componentes que mais pesaram no score."""
    if not breakdown.contributions:
        return "Sem dados suficientes para explicar o sinal."

    labels = {
        "momentum": "momentum do capital",
        "volatility": "volatilidade",
        "pnl": "retorno acumulado",
        "diversification": "diversificação",
    }
    ranked = sorted(
        breakdown.contributions.items(), key=lambda item: abs(item[1]), reverse=True
    )
    parts = [
        f"{labels.get(name, name)} ({value:+.2f})"
        for name, value in ranked[:limit]
        if abs(value) > 1e-9
    ]
    if not parts:
        return "Todos os componentes estão neutros."
    return f"Score {breakdown.score:+.2f} puxado por: " + ", ".join(parts) + "."
