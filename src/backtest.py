"""backtest.py — avaliação walk-forward do signal engine.

Motivo
------
O score do ``signal_engine`` combina quatro estatísticas com pesos
(0,4 / 0,2 / 0,3 / 0,1) e limiares (±2) que nunca foram justificados por nada.
Enquanto isso não for medido, chamar a saída de "oportunidade" é uma afirmação
sem lastro.

Este módulo mede. Para cada instante do histórico, calcula o sinal **usando só
dados até aquele instante** e observa o retorno realizado no horizonte seguinte.
Nenhuma informação do futuro entra no cálculo do sinal — é isso que "walk
forward" significa, e é o que separa avaliação de ilusão.

Limitações que o resultado carrega (e que a UI precisa repetir)
---------------------------------------------------------------
* **Uma carteira, um período.** Não é uma amostra estatística de estratégias; é
  uma observação. Não generaliza.
* **Alocação fixa.** A entropia e o HHI não variam ao longo da janela, então o
  componente de diversificação é uma constante e não é testado aqui.
* **PnL aproximado.** O app usa o preço de entrada cadastrado, que não existe
  historicamente. Aqui usa-se o retorno acumulado da janela de lookback, que é
  o análogo mais próximo que se pode calcular sem inventar dado.
* **Sem custos.** Spread, taxa e slippage não entram. Qualquer edge marginal
  encontrado aqui seria menor na prática.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from src import metrics_quant as mq
from src.signal_engine import compute_signal_breakdown

Point = Tuple[float, float]

DAY_SECONDS = 86400.0


def _lookback_window(
    series: Sequence[Point], index: int, lookback_seconds: float
) -> List[Point]:
    """Pontos da janela que termina em `index` (inclusive)."""
    cutoff = series[index][0] - lookback_seconds
    return [point for point in series[: index + 1] if point[0] >= cutoff]


def _forward_return(
    series: Sequence[Point], index: int, horizon_seconds: float
) -> Optional[float]:
    """Retorno simples entre `index` e o primeiro ponto após o horizonte."""
    target = series[index][0] + horizon_seconds
    for t, value in series[index + 1 :]:
        if t >= target:
            start = series[index][1]
            return (value / start - 1.0) if start > 0 else None
    return None


def evaluate_signal(
    value_series: Sequence[Point],
    horizon_days: float = 7.0,
    lookback_days: float = 30.0,
    min_points: int = 10,
    entropy: float = 0.0,
    hhi: float = 0.0,
    n_assets: int = 0,
) -> Dict[str, object]:
    """Roda a avaliação walk-forward e devolve as estatísticas por estado.

    Args:
        value_series: ``[(epoch_s, valor)]`` — use o histórico de preço **real**
            (``market_history``), não os snapshots de sessão.
        horizon_days: quanto tempo à frente medir o retorno realizado.
        lookback_days: janela usada para calcular volatilidade, dV/dt e PnL.
        entropy, hhi, n_assets: estrutura da carteira (constantes na janela).

    Returns:
        Dicionário com ``samples``, ``by_state``, ``correlation``,
        ``baseline`` e ``verdict``. ``by_state`` traz, por estado,
        ``count`` / ``mean_forward_return`` / ``median`` / ``hit_rate``.
    """
    series = sorted(
        (
            (float(t), float(v))
            for t, v in (value_series or [])
            if math.isfinite(float(t)) and math.isfinite(float(v)) and float(v) > 0
        ),
        key=lambda point: point[0],
    )

    horizon = horizon_days * DAY_SECONDS
    lookback = lookback_days * DAY_SECONDS

    samples: List[Dict[str, float]] = []

    for index in range(len(series)):
        window = _lookback_window(series, index, lookback)
        if len(window) < min_points:
            continue

        forward = _forward_return(series, index, horizon)
        if forward is None:
            continue

        # PnL aproximado: retorno acumulado dentro da janela de lookback.
        start_value = window[0][1]
        current_value = window[-1][1]
        pnl_pct = (current_value / start_value - 1.0) * 100.0 if start_value > 0 else 0.0

        breakdown = compute_signal_breakdown(
            pnl_pct=pnl_pct,
            vdot=mq.velocity(window),
            volatility=mq.annualized_volatility(window),
            entropy=entropy,
            hhi=hhi,
            v_usd=current_value,
            n_assets=n_assets,
        )

        samples.append(
            {
                "t": series[index][0],
                "score": breakdown.score,
                "state": breakdown.state,
                "forward_return": forward,
            }
        )

    return _summarize(samples, horizon_days)


def _summarize(samples: List[Dict[str, float]], horizon_days: float) -> Dict[str, object]:
    if not samples:
        return {
            "samples": 0,
            "horizon_days": horizon_days,
            "by_state": {},
            "correlation": None,
            "baseline": None,
            "verdict": "Histórico insuficiente para avaliar o sinal.",
        }

    forwards = np.array([s["forward_return"] for s in samples], dtype=float)
    scores = np.array([s["score"] for s in samples], dtype=float)

    by_state: Dict[str, Dict[str, float]] = {}
    for state in ("bearish", "normal", "opportunity"):
        subset = np.array(
            [s["forward_return"] for s in samples if s["state"] == state], dtype=float
        )
        if subset.size == 0:
            by_state[state] = {"count": 0}
            continue
        by_state[state] = {
            "count": int(subset.size),
            "mean_forward_return": float(np.mean(subset)),
            "median_forward_return": float(np.median(subset)),
            "hit_rate": float(np.mean(subset > 0)),
        }

    # Correlação entre score e retorno futuro. Spearman (via ranks) porque a
    # relação não precisa ser linear para ser útil, e retornos têm caudas gordas.
    correlation = None
    if scores.size >= 3 and np.std(scores) > 0 and np.std(forwards) > 0:
        rank_scores = np.argsort(np.argsort(scores)).astype(float)
        rank_forwards = np.argsort(np.argsort(forwards)).astype(float)
        if np.std(rank_scores) > 0 and np.std(rank_forwards) > 0:
            correlation = float(np.corrcoef(rank_scores, rank_forwards)[0, 1])

    baseline = float(np.mean(forwards))

    return {
        "samples": len(samples),
        "horizon_days": horizon_days,
        "by_state": by_state,
        "correlation": correlation,
        "baseline": baseline,
        "verdict": _verdict(by_state, correlation, baseline, len(samples)),
    }


def _verdict(
    by_state: Dict[str, Dict[str, float]],
    correlation: Optional[float],
    baseline: float,
    n_samples: int,
) -> str:
    """Conclusão em uma frase, deliberadamente cética.

    O limiar de |ρ| >= 0.2 não é mágico; é apenas alto o bastante para não
    celebrar ruído. Com uma carteira e um período, mesmo um ρ alto seria
    evidência fraca — a mensagem diz isso.
    """
    if n_samples < 30:
        return (
            f"Amostra pequena demais ({n_samples} observações) para qualquer "
            "conclusão sobre o sinal."
        )

    opportunity = by_state.get("opportunity", {})
    bearish = by_state.get("bearish", {})

    if not opportunity.get("count") and not bearish.get("count"):
        return (
            "O sinal nunca saiu do estado neutro nesta janela — não há o que "
            "avaliar. Na prática, os limiares ±2 não foram atingidos."
        )

    if correlation is None:
        return "Não foi possível medir correlação entre score e retorno futuro."

    if abs(correlation) < 0.2:
        return (
            f"Sem poder preditivo detectável (correlação de postos {correlation:+.2f} "
            f"entre score e retorno em {int(n_samples)} observações). "
            "Trate o score como descrição do estado atual, não como previsão."
        )

    direction = "positiva" if correlation > 0 else "NEGATIVA (o sinal aponta ao contrário)"
    return (
        f"Correlação de postos {correlation:+.2f} ({direction}) em {int(n_samples)} "
        "observações de uma única carteira e um único período. Isso é indício, "
        "não validação: sem custos de transação e sem teste fora da amostra."
    )


def format_report(result: Dict[str, object]) -> str:
    """Versão em texto do resultado, para CLI e prompts de IA."""
    lines = [
        f"Avaliação walk-forward — horizonte de {result.get('horizon_days')} dias",
        f"Observações: {result.get('samples')}",
    ]

    baseline = result.get("baseline")
    if baseline is not None:
        lines.append(f"Retorno médio no horizonte (todas as observações): {baseline * 100:+.2f}%")

    lines.append("")
    for state, stats in (result.get("by_state") or {}).items():
        if not stats.get("count"):
            lines.append(f"  {state:12s} — nunca ocorreu")
            continue
        lines.append(
            f"  {state:12s} — n={stats['count']:<4d} "
            f"média={stats['mean_forward_return'] * 100:+.2f}%  "
            f"mediana={stats['median_forward_return'] * 100:+.2f}%  "
            f"acerto={stats['hit_rate'] * 100:.0f}%"
        )

    lines.append("")
    lines.append(str(result.get("verdict")))
    return "\n".join(lines)
