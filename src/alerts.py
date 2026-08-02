"""alerts.py — avisos descritivos sobre o estado da carteira.

O que substituiu, e por quê
---------------------------
Este módulo entrou no lugar do ``signal_engine``, que combinava quatro
estatísticas com pesos arbitrários e classificava a carteira em
bearish / normal / oportunidade.

Ele foi medido antes de ser removido. Avaliação walk-forward sobre 349
observações de um ano de preço real:

* horizonte de 7 dias  -> correlação de postos -0,09
* horizonte de 14 dias -> -0,11
* horizonte de 30 dias -> **-0,24**, ou seja, negativa
* o estado "oportunidade" **nunca ocorreu**: o limiar era inatingível

Um indicador anti-preditivo, ocupando uma aba inteira e mudando a cor da tela,
é passivo — por mais avisos que tenham em volta, alguém olha e age.

A diferença de filosofia aqui é deliberada: **nenhuma regra abaixo tenta
antecipar preço.** Todas afirmam algo verificável sobre o estado atual, do tipo
que você conferiria manualmente se tivesse tempo. "Um ativo é 58% da carteira"
é fato; "é hora de comprar" não é.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from config import settings

Point = Tuple[float, float]

# Níveis, em ordem crescente de atenção.
INFO = "info"
WARNING = "warning"
CRITICAL = "critical"

_SEVERITY_ORDER = {CRITICAL: 0, WARNING: 1, INFO: 2}


@dataclass(frozen=True)
class Alert:
    """Um aviso sobre o estado atual da carteira."""

    code: str
    severity: str
    title: str
    detail: str
    value: Optional[float] = None

    def as_dict(self) -> Dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "value": self.value,
        }


def _finite(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def check_concentration(
    values_usd: Dict[str, float],
    single_asset_limit: Optional[float] = None,
    hhi_limit: Optional[float] = None,
) -> List[Alert]:
    """Concentração: peso do maior ativo e HHI.

    Concentração não é erro — é uma escolha. O alerta existe porque ela costuma
    acontecer por omissão: um ativo sobe muito, ninguém rebalanceia, e a
    carteira vira uma aposta única sem que ninguém tenha decidido isso.
    """
    limit = settings.ALERT_SINGLE_ASSET_LIMIT if single_asset_limit is None else single_asset_limit
    hhi_max = settings.ALERT_HHI_LIMIT if hhi_limit is None else hhi_limit

    positive = {a: float(v) for a, v in (values_usd or {}).items() if _finite(v) and float(v) > 0}
    total = sum(positive.values())
    if total <= 0:
        return []

    out: List[Alert] = []

    asset, value = max(positive.items(), key=lambda item: item[1])
    weight = value / total
    if weight >= limit:
        out.append(
            Alert(
                code="single_asset_concentration",
                severity=CRITICAL if weight >= 0.75 else WARNING,
                title=f"{asset.upper()} é {weight * 100:.0f}% da carteira",
                detail=(
                    f"Acima do limite de {limit * 100:.0f}%. O resultado da carteira "
                    "passa a ser essencialmente o resultado desse ativo."
                ),
                value=weight,
            )
        )

    hhi = sum((v / total) ** 2 for v in positive.values())
    if hhi >= hhi_max:
        effective = 1.0 / hhi if hhi > 0 else 0.0
        out.append(
            Alert(
                code="hhi_concentration",
                severity=WARNING,
                title=f"HHI em {hhi:.2f} — equivale a {effective:.1f} ativos",
                detail=(
                    f"São {len(positive)} ativos no papel, mas a concentração faz a "
                    f"carteira se comportar como se tivesse {effective:.1f}."
                ),
                value=hhi,
            )
        )

    return out


def check_drawdown(
    current_drawdown: Optional[float], limit: Optional[float] = None
) -> List[Alert]:
    """Distância do pico histórico."""
    threshold = settings.ALERT_DRAWDOWN_LIMIT if limit is None else limit
    value = _finite(current_drawdown)
    if value is None or value >= threshold:
        return []

    return [
        Alert(
            code="drawdown",
            severity=CRITICAL if value <= threshold * 1.5 else WARNING,
            title=f"Queda de {abs(value) * 100:.0f}% desde o pico",
            detail=(
                f"Para voltar ao topo anterior seria preciso subir "
                f"{(1 / (1 + value) - 1) * 100:.0f}%. "
                "Recuperar exige mais do que a queda em pontos percentuais."
            ),
            value=value,
        )
    ]


def check_volatility(
    annualized_volatility: Optional[float], limit: Optional[float] = None
) -> List[Alert]:
    """Volatilidade anualizada acima do patamar configurado."""
    threshold = settings.ALERT_VOLATILITY_LIMIT if limit is None else limit
    value = _finite(annualized_volatility)
    if value is None or value < threshold:
        return []

    return [
        Alert(
            code="volatility",
            severity=WARNING,
            title=f"Volatilidade de {value * 100:.0f}% ao ano",
            detail=(
                f"Acima do limite de {threshold * 100:.0f}%. Oscilações diárias de "
                f"aproximadamente {value / math.sqrt(365) * 100:.1f}% são esperadas."
            ),
            value=value,
        )
    ]


def check_correlation(
    assets: Sequence[str], correlation_matrix, limit: Optional[float] = None
) -> List[Alert]:
    """Correlação média entre os ativos.

    O alerta mais útil da lista: um HHI baixo dá a sensação de diversificação,
    mas se tudo anda junto a proteção é ilusória.
    """
    threshold = settings.ALERT_CORRELATION_LIMIT if limit is None else limit
    if correlation_matrix is None or len(assets) < 2:
        return []

    pairs: List[float] = []
    for i in range(len(assets)):
        for j in range(i + 1, len(assets)):
            try:
                value = _finite(correlation_matrix[i][j])
            except (IndexError, TypeError):
                value = None
            if value is not None:
                pairs.append(value)

    if not pairs:
        return []

    average = sum(pairs) / len(pairs)
    if average < threshold:
        return []

    return [
        Alert(
            code="correlation",
            severity=WARNING,
            title=f"Correlação média de {average:.2f} entre os ativos",
            detail=(
                "Os ativos se movem quase juntos, então a diversificação protege "
                "menos do que o número de ativos sugere."
            ),
            value=average,
        )
    ]


def check_missing_prices(missing: Sequence[str]) -> List[Alert]:
    """Ativos sem cotação — geralmente ID errado."""
    if not missing:
        return []
    return [
        Alert(
            code="missing_prices",
            severity=CRITICAL,
            title=f"Sem cotação para {len(missing)} ativo(s)",
            detail=(
                ", ".join(s.upper() for s in missing)
                + ". A CoinGecko omite IDs inexistentes em silêncio, então o valor "
                "total da carteira está subestimado."
            ),
            value=float(len(missing)),
        )
    ]


def check_stale_data(age_seconds: Optional[float], ttl: Optional[int] = None) -> List[Alert]:
    """Cache de preços muito mais velho que o TTL."""
    limit = settings.MARKET_CACHE_TTL if ttl is None else ttl
    value = _finite(age_seconds)
    if value is None or value <= limit * 3:
        return []

    return [
        Alert(
            code="stale_prices",
            severity=WARNING,
            title=f"Preços de {value / 3600:.1f}h atrás",
            detail="A CoinGecko não respondeu nas últimas tentativas; os valores podem estar defasados.",
            value=value,
        )
    ]


def check_no_cost_basis(has_ledger: bool, assets_without_basis: Sequence[str]) -> List[Alert]:
    """Falta de base de custo — impede PnL."""
    if has_ledger or not assets_without_basis:
        return []
    return [
        Alert(
            code="no_cost_basis",
            severity=INFO,
            title="Sem base de custo cadastrada",
            detail=(
                "Registre suas compras na aba Transações para habilitar PnL "
                "realizado, preço médio e retorno ponderado."
            ),
            value=float(len(assets_without_basis)),
        )
    ]


def collect(
    values_usd: Dict[str, float],
    current_drawdown: Optional[float] = None,
    annualized_volatility: Optional[float] = None,
    correlation_assets: Sequence[str] = (),
    correlation_matrix=None,
    missing_prices: Sequence[str] = (),
    cache_age_seconds: Optional[float] = None,
    has_ledger: bool = False,
    assets_without_basis: Sequence[str] = (),
) -> List[Alert]:
    """Roda todas as regras e devolve os alertas do mais grave para o menos.

    Devolver lista vazia é um resultado válido e comum: significa que nada
    ultrapassou os limites configurados, não que a carteira seja boa.
    """
    alerts: List[Alert] = []
    alerts += check_missing_prices(missing_prices)
    alerts += check_concentration(values_usd)
    alerts += check_drawdown(current_drawdown)
    alerts += check_volatility(annualized_volatility)
    alerts += check_correlation(correlation_assets, correlation_matrix)
    alerts += check_stale_data(cache_age_seconds)
    alerts += check_no_cost_basis(has_ledger, assets_without_basis)

    alerts.sort(key=lambda a: _SEVERITY_ORDER.get(a.severity, 99))
    return alerts
