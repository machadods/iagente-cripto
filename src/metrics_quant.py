"""metrics_quant.py — métricas quantitativas do portfólio.

Matemática de verdade, isolada da UI. Duas famílias:

**Estrutura da carteira** (fotografia de agora)
  - Entropia de Shannon    ``H = -Σ w_i ln w_i``   -> diversificação
  - HHI                    ``Σ w_i²``              -> concentração
  - Nº efetivo de ativos   ``1 / HHI``
  - Variância              ``σ² = wᵀ Σ w``

**Comportamento no tempo** (a partir do histórico)
  - Velocidade ``dV/dt``
  - Volatilidade realizada (anualizada)
  - Máximo drawdown, Sharpe, Sortino, Calmar
  - VaR e CVaR históricos

Convenções importantes:

* Amostragem irregular. O app grava pontos quando o usuário interage, então o
  Δt entre amostras varia de segundos a horas. Todo cálculo de retorno é
  normalizado por ``√Δt`` antes de virar volatilidade — sem isso o número muda
  conforme o usuário mexe no app, não conforme o mercado.
* Cripto negocia 24/7, então a anualização usa 365 dias (``settings``).
* Toda função devolve ``None`` quando não há dados suficientes. ``None`` é um
  resultado legítimo e diferente de ``0.0``.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from config import settings

Point = Tuple[float, float]

_MIN_POINTS = 2


# =============================================================================
# Estrutura da carteira
# =============================================================================
def _safe_weights(values_by_asset: Dict[str, float]) -> Dict[str, float]:
    """Pesos normalizados (soma 1), tratando valores negativos como zero."""
    cleaned = {
        asset: max(0.0, float(value))
        for asset, value in (values_by_asset or {}).items()
        if isinstance(value, (int, float)) and math.isfinite(float(value))
    }
    total = sum(cleaned.values())
    if total <= 0:
        return {asset: 0.0 for asset in cleaned}
    return {asset: value / total for asset, value in cleaned.items()}


def entropy(values_by_asset: Dict[str, float]) -> float:
    """Entropia de Shannon em nats. Maior = mais distribuída."""
    weights = _safe_weights(values_by_asset)
    return float(-sum(w * math.log(w) for w in weights.values() if w > 0))


def normalized_entropy(values_by_asset: Dict[str, float]) -> float:
    """Entropia em ``[0, 1]``, dividida por ``ln(n)``.

    A entropia crua não é comparável entre carteiras de tamanhos diferentes:
    3 ativos equilibrados dão H≈1,10 e 10 ativos equilibrados dão H≈2,30, mas
    ambas estão igualmente diversificadas *para o seu tamanho*.
    """
    weights = {a: w for a, w in _safe_weights(values_by_asset).items() if w > 0}
    n = len(weights)
    if n <= 1:
        return 0.0
    return float(entropy(values_by_asset) / math.log(n))


def hhi(values_by_asset: Dict[str, float]) -> float:
    """Índice de Herfindahl-Hirschman. 1.0 = tudo em um ativo."""
    return float(sum(w * w for w in _safe_weights(values_by_asset).values()))


def effective_assets(values_by_asset: Dict[str, float]) -> float:
    """Número efetivo de ativos (``1/HHI``).

    Mais intuitivo que o HHI: uma carteira com 5 ativos mas 90% em BTC tem
    número efetivo ≈ 1,2 — ou seja, na prática é uma carteira de um ativo só.
    """
    concentration = hhi(values_by_asset)
    return float(1.0 / concentration) if concentration > 0 else 0.0


def portfolio_variance(
    values_by_asset: Dict[str, float],
    vol_by_asset: Optional[Dict[str, float]] = None,
    cov_matrix: Optional[np.ndarray] = None,
) -> float:
    """Variância do portfólio ``σ² = wᵀ Σ w``.

    Args:
        vol_by_asset: volatilidade individual σ_i. Sem ela, Σ vira a identidade
            e ``σ²`` colapsa em ``Σ w_i²``, que é **exatamente o HHI** — era o que
            acontecia antes, e a UI exibia "Variância" e "HHI" como duas métricas
            distintas mostrando sempre o mesmo número.
        cov_matrix: matriz de covariância completa (tem prioridade sobre
            ``vol_by_asset``). É o único caminho que captura correlação entre
            ativos; use :func:`covariance_matrix_from_history`.

    A ordem das linhas/colunas de ``cov_matrix`` deve seguir a ordem das chaves
    de ``values_by_asset``.
    """
    weights_map = _safe_weights(values_by_asset)
    if not weights_map:
        return 0.0

    assets = list(weights_map.keys())
    weights = np.array([weights_map[a] for a in assets], dtype=float)
    if weights.sum() <= 0:
        return 0.0

    if cov_matrix is not None:
        sigma = np.asarray(cov_matrix, dtype=float)
        if sigma.shape != (len(assets), len(assets)):
            raise ValueError(
                f"cov_matrix {sigma.shape} incompatível com {len(assets)} ativos"
            )
    else:
        if vol_by_asset is None:
            vols = np.ones(len(assets))
        else:
            vols = np.array(
                [float(vol_by_asset.get(a, 1.0) or 0.0) for a in assets], dtype=float
            )
        sigma = np.diag(vols**2)

    return float(weights.T @ sigma @ weights)


# =============================================================================
# Retornos a partir do histórico
# =============================================================================
def _clean_series(history: Sequence[Point]) -> List[Point]:
    """Ordena por tempo e mantém apenas pontos com V > 0 e t finito.

    Filtrar ponto a ponto (em vez de abortar) importa: uma única leitura zerada
    — API fora do ar, carteira momentaneamente vazia — fazia a versão anterior
    devolver ``None`` e apagar a volatilidade de todo o histórico.
    """
    cleaned = [
        (float(t), float(v))
        for t, v in (history or [])
        if math.isfinite(float(t)) and math.isfinite(float(v)) and float(v) > 0
    ]
    cleaned.sort(key=lambda point: point[0])
    return cleaned


def log_returns_with_dt(history: Sequence[Point]) -> List[Tuple[float, float]]:
    """Devolve ``[(retorno_log, Δt_segundos), ...]`` para amostras consecutivas.

    Pares com Δt <= 0 são descartados (relógio para trás ou timestamp repetido).
    """
    series = _clean_series(history)
    out: List[Tuple[float, float]] = []
    for (t0, v0), (t1, v1) in zip(series, series[1:]):
        dt = t1 - t0
        if dt <= 0:
            continue
        out.append((math.log(v1 / v0), dt))
    return out


def effective_resample_interval(
    history: Sequence[Point], interval_seconds: Optional[float] = None
) -> float:
    """Escolhe o passo da grade: nunca mais fino que a amostragem real.

    Reamostrar para **mais grosso** é agregação, e é legítimo. Reamostrar para
    **mais fino** inventa dados: o LOCF preenche os vãos repetindo o último
    valor, e cada repetição vira um retorno zero.

    Isso não é teórico — foi medido. Uma série amostrada uma vez por dia,
    forçada numa grade de 1 hora, gera 23 retornos zero para cada retorno real.
    O percentil 5% cai em cima dos zeros e o VaR sai **0,00%**, isto é, "risco
    nenhum" para uma carteira que oscilou 25%. Subestimar risco em silêncio é
    pior que não calcular.

    A mediana (e não a média) dos Δt é usada de propósito: as rajadas de reruns
    do Streamlit são outliers e não devem definir o passo.
    """
    requested = (
        settings.RETURNS_RESAMPLE_SECONDS if interval_seconds is None else interval_seconds
    )
    if requested <= 0:
        raise ValueError("interval_seconds deve ser > 0")

    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return float(requested)

    gaps = [t1 - t0 for (t0, _), (t1, _) in zip(series, series[1:]) if t1 > t0]
    if not gaps:
        return float(requested)

    return float(max(requested, float(np.median(gaps))))


def resample_series(
    history: Sequence[Point], interval_seconds: Optional[float] = None
) -> List[Point]:
    """Reamostra a série numa grade regular (último valor conhecido por balde).

    Por que isto é necessário, e não um refinamento opcional:

    O app grava um ponto quando o usuário interage. No histórico real do projeto
    havia 83 pares separados por menos de 60 s e o menor Δt era 0,5 ms. Só que o
    preço de origem só muda a cada ``MARKET_CACHE_TTL`` (5 min) — então uma
    variação observada em 18 s não é difusão de 18 s, é o cache tendo expirado
    naquele instante. Escalar esse retorno por ``√Δt`` produzia +10.209% ao dia
    a partir de um movimento perfeitamente comum.

    Numa grade regular todos os Δt são iguais e conhecidos, então a conversão
    para volatilidade anualizada vira uma multiplicação simples, sem premissa
    frágil sobre intervalos curtos.

    LOCF (*last observation carried forward*) é a escolha correta aqui: o valor
    da carteira é uma função escada que só muda quando chega cotação nova.

    Args:
        interval_seconds: passo exato da grade. Com ``None`` (o padrão), o passo
            é escolhido por :func:`effective_resample_interval`, que impede uma
            grade mais fina que os próprios dados.
    """
    if interval_seconds is None:
        interval = effective_resample_interval(history)
    else:
        interval = float(interval_seconds)
        if interval <= 0:
            raise ValueError("interval_seconds deve ser > 0")

    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return series

    start, end = series[0][0], series[-1][0]
    if end - start < interval:
        # Janela menor que um passo: só as pontas são representáveis.
        return [series[0], series[-1]]

    out: List[Point] = []
    index = 0
    last_value = series[0][1]
    grid_time = start
    while grid_time <= end + 1e-9:
        while index < len(series) and series[index][0] <= grid_time + 1e-9:
            last_value = series[index][1]
            index += 1
        out.append((grid_time, last_value))
        grid_time += interval
    return out


def uniform_log_returns(
    history: Sequence[Point], interval_seconds: Optional[float] = None
) -> Tuple[np.ndarray, float]:
    """Retornos log sobre a grade regular. Devolve ``(retornos, intervalo)``."""
    interval = effective_resample_interval(history, interval_seconds)
    grid = resample_series(history, interval)
    if len(grid) < _MIN_POINTS:
        return np.empty(0), interval

    values = np.array([v for _, v in grid], dtype=float)
    if np.any(values <= 0):
        return np.empty(0), interval

    # Com menos de dois passos de grade, o intervalo efetivo é o vão real.
    if len(grid) == 2 and (grid[1][0] - grid[0][0]) > 0:
        interval = grid[1][0] - grid[0][0]

    return np.log(values[1:] / values[:-1]), float(interval)


def velocity(
    history: Sequence[Point], min_dt_seconds: Optional[float] = None
) -> Optional[float]:
    """Derivada discreta ``dV/dt`` em USD/segundo.

    Args:
        min_dt_seconds: janela mínima entre os dois pontos comparados.

    Por que a janela mínima: o Streamlit reexecuta o script a cada clique, e o
    histórico real do projeto tinha pares separados por 0,4 s. Dividir uma
    variação de centavos por 0,4 s produzia dezenas de USD/s — a velocidade
    virava ruído amplificado e dominava o score do signal engine.

    Caminha para trás no histórico até achar um ponto suficientemente antigo;
    devolve ``None`` se nem o ponto mais antigo satisfaz a janela.
    """
    threshold = (
        settings.VELOCITY_MIN_DT_SECONDS if min_dt_seconds is None else min_dt_seconds
    )
    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return None

    t_last, v_last = series[-1]
    for t_prev, v_prev in reversed(series[:-1]):
        dt = t_last - t_prev
        if dt >= threshold and dt > 0:
            return float((v_last - v_prev) / dt)

    # Nenhum par atinge a janela: usa o par mais afastado disponível, desde que
    # exista intervalo real. Melhor uma estimativa grosseira do que nenhuma.
    t_first, v_first = series[0]
    dt = t_last - t_first
    if dt <= 0:
        return None
    return float((v_last - v_first) / dt)


def velocity_ols(
    history: Sequence[Point], window_seconds: float = 3600.0
) -> Optional[float]:
    """``dV/dt`` por mínimos quadrados na janela mais recente.

    Mais estável que a diferença de dois pontos porque usa todas as amostras da
    janela. Devolve USD/segundo ou ``None`` com menos de 2 pontos na janela.
    """
    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return None

    t_end = series[-1][0]
    window = [(t, v) for t, v in series if t >= t_end - window_seconds]
    if len(window) < _MIN_POINTS:
        window = series[-_MIN_POINTS:]

    times = np.array([t for t, _ in window], dtype=float)
    values = np.array([v for _, v in window], dtype=float)
    if float(np.ptp(times)) <= 0:
        return None

    slope, _intercept = np.polyfit(times - times[0], values, 1)
    return float(slope)


# =============================================================================
# Volatilidade
# =============================================================================
def portfolio_volatility_from_history(
    history: Sequence[Point], ddof: int = 0
) -> Optional[float]:
    """Desvio padrão dos retornos logarítmicos, **por amostra**.

    Mantida com a semântica original (número adimensional, dependente da
    frequência de amostragem). Para um número comparável no tempo use
    :func:`annualized_volatility`.
    """
    returns = [r for r, _ in log_returns_with_dt(history)]
    if len(returns) < 1:
        return None
    if len(returns) <= ddof:
        return None
    return float(np.std(np.array(returns, dtype=float), ddof=ddof))


def volatility_per_second(history: Sequence[Point]) -> Optional[float]:
    """Volatilidade em unidades de ``1/√segundo``, medida na grade regular.

    Sob movimento browniano geométrico ``Var(r) ∝ Δt``, então dividir por
    ``√Δt`` produz uma taxa por segundo. A conta é feita **depois** da
    reamostragem: aplicá-la ponto a ponto sobre amostras irregulares amplificava
    os intervalos curtos em vez de normalizá-los (ver :func:`resample_series`).
    """
    returns, interval = uniform_log_returns(history)
    if returns.size < 1 or interval <= 0:
        return None
    return float(np.std(returns) / math.sqrt(interval))


def annualized_volatility(history: Sequence[Point]) -> Optional[float]:
    """Volatilidade anualizada (fração; 0.8 = 80% a.a.), base 365 dias."""
    per_second = volatility_per_second(history)
    if per_second is None:
        return None
    return float(per_second * math.sqrt(settings.SECONDS_PER_YEAR))


def volatility_by_asset(
    asset_history: Dict[str, Sequence[Point]], annualize: bool = True
) -> Dict[str, float]:
    """Volatilidade individual de cada ativo a partir do histórico por ativo.

    É o insumo que faltava para ``portfolio_variance`` deixar de ser um clone
    do HHI. Ativos com histórico curto demais ficam de fora do resultado.
    """
    out: Dict[str, float] = {}
    for asset, series in (asset_history or {}).items():
        vol = (
            annualized_volatility(series) if annualize else volatility_per_second(series)
        )
        if vol is not None and math.isfinite(vol):
            out[asset] = float(vol)
    return out


def aligned_asset_returns(
    asset_history: Dict[str, Sequence[Point]], assets: Optional[Sequence[str]] = None
) -> Tuple[List[str], np.ndarray]:
    """Matriz ``(T, N)`` de retornos log alinhados no tempo.

    Os snapshots são gravados para todos os ativos no mesmo instante, então o
    alinhamento é feito pelo conjunto de timestamps comuns. Devolve
    ``(nomes, matriz)``; matriz vazia se não houver instantes suficientes.
    """
    history = asset_history or {}
    names = [a for a in (assets if assets is not None else sorted(history)) if a in history]
    if len(names) < 1:
        return [], np.empty((0, 0))

    common: Optional[set] = None
    for asset in names:
        stamps = {t for t, v in _clean_series(history[asset])}
        common = stamps if common is None else (common & stamps)
    if not common or len(common) < _MIN_POINTS:
        return names, np.empty((0, len(names)))

    ordered = sorted(common)
    columns: List[np.ndarray] = []
    for asset in names:
        by_time = {t: v for t, v in _clean_series(history[asset])}
        values = np.array([by_time[t] for t in ordered], dtype=float)
        columns.append(np.log(values[1:] / values[:-1]))

    return names, np.column_stack(columns)


def covariance_matrix_from_history(
    asset_history: Dict[str, Sequence[Point]], assets: Optional[Sequence[str]] = None
) -> Tuple[List[str], Optional[np.ndarray]]:
    """Matriz de covariância dos retornos por ativo.

    Devolve ``(nomes, matriz)`` ou ``(nomes, None)`` se faltarem observações.
    Precisa de ao menos 3 instantes comuns (2 retornos) para a covariância
    amostral não ser degenerada.
    """
    names, returns = aligned_asset_returns(asset_history, assets)
    if returns.size == 0 or returns.shape[0] < _MIN_POINTS:
        return names, None
    cov = np.cov(returns, rowvar=False)
    return names, np.atleast_2d(cov)


def correlation_matrix_from_history(
    asset_history: Dict[str, Sequence[Point]], assets: Optional[Sequence[str]] = None
) -> Tuple[List[str], Optional[np.ndarray]]:
    """Matriz de correlação dos retornos por ativo.

    Cripto é notoriamente correlacionada: uma carteira com HHI baixo pode ter
    diversificação praticamente nula se todos os ativos andam juntos.
    """
    names, returns = aligned_asset_returns(asset_history, assets)
    if returns.size == 0 or returns.shape[0] < _MIN_POINTS:
        return names, None
    # Colunas praticamente constantes gerariam divisão por ~0 em np.corrcoef e
    # devolveriam um coeficiente dominado por erro de arredondamento. Comparar
    # com zero exato não basta: uma série geométrica limpa tem desvio da ordem
    # de 1e-17, não 0.
    if np.any(np.std(returns, axis=0) < 1e-12):
        return names, None
    corr = np.corrcoef(returns, rowvar=False)
    return names, np.atleast_2d(corr)


def compute_covariance_matrix(return_matrix: np.ndarray) -> np.ndarray:
    """Covariância de uma matriz de retornos ``(T, N)``."""
    return np.atleast_2d(np.cov(np.asarray(return_matrix, dtype=float), rowvar=False))


def portfolio_variance_from_cov(weights: np.ndarray, cov_matrix: np.ndarray) -> float:
    """``σ² = wᵀ Σ w`` com pesos e covariância já prontos."""
    w = np.asarray(weights, dtype=float)
    sigma = np.asarray(cov_matrix, dtype=float)
    return float(w.T @ sigma @ w)


# =============================================================================
# Retorno e risco de cauda
# =============================================================================
def total_return_pct(history: Sequence[Point]) -> Optional[float]:
    """Retorno percentual entre o primeiro e o último ponto da série."""
    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return None
    return float((series[-1][1] / series[0][1] - 1.0) * 100.0)


def annualized_return(history: Sequence[Point]) -> Optional[float]:
    """CAGR implícito na série (fração; 0.5 = +50% a.a.).

    Cuidado ao interpretar: em uma janela de poucas horas, extrapolar para um
    ano gera números absurdos. Serve para compor Sharpe/Calmar, não para
    prometer retorno.
    """
    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return None
    elapsed = series[-1][0] - series[0][0]
    if elapsed <= 0:
        return None
    growth = series[-1][1] / series[0][1]
    return float(growth ** (settings.SECONDS_PER_YEAR / elapsed) - 1.0)


def max_drawdown(history: Sequence[Point]) -> Optional[float]:
    """Maior queda do pico ao vale, como fração negativa (-0.35 = -35%).

    A literatura de portfólio cripto trata o drawdown como medida obrigatória:
    volatilidade não distingue oscilação para cima de perda real, drawdown sim.
    """
    series = _clean_series(history)
    if len(series) < _MIN_POINTS:
        return None

    peak = series[0][1]
    worst = 0.0
    for _, value in series:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return float(worst)


def drawdown_series(history: Sequence[Point]) -> List[Point]:
    """Série ``(t, drawdown)`` para plotar a curva submarina."""
    series = _clean_series(history)
    out: List[Point] = []
    peak = None
    for t, value in series:
        peak = value if peak is None else max(peak, value)
        out.append((t, float(value / peak - 1.0) if peak > 0 else 0.0))
    return out


def _daily_returns(history: Sequence[Point]) -> np.ndarray:
    """Retornos log reescalados para um horizonte de 1 dia.

    Calculado sobre a grade regular: como todos os passos têm a mesma duração,
    a conversão é um único fator ``√(86400 / intervalo)`` — e não um fator
    diferente por amostra, que era o que distorcia VaR e CVaR (o CVaR chegou a
    -840% nos dados reais, uma perda maior que o patrimônio inteiro).
    """
    returns, interval = uniform_log_returns(history)
    if returns.size < 1 or interval <= 0:
        return np.empty(0)
    return returns * math.sqrt(86400.0 / interval)


def sharpe_ratio(
    history: Sequence[Point], risk_free_annual: Optional[float] = None
) -> Optional[float]:
    """Sharpe anualizado: excesso de retorno por unidade de volatilidade total."""
    rf = settings.RISK_FREE_RATE_ANNUAL if risk_free_annual is None else risk_free_annual
    ret = annualized_return(history)
    vol = annualized_volatility(history)
    if ret is None or vol is None or vol <= 0:
        return None
    return float((ret - rf) / vol)


def downside_deviation(
    history: Sequence[Point], target_daily: float = 0.0
) -> Optional[float]:
    """Desvio padrão apenas dos retornos abaixo do alvo, anualizado."""
    returns = _daily_returns(history)
    if returns.size < 1:
        return None
    shortfall = np.minimum(returns - target_daily, 0.0)
    downside_daily = float(np.sqrt(np.mean(shortfall**2)))
    if downside_daily <= 0:
        return None
    return float(downside_daily * math.sqrt(settings.TRADING_DAYS_PER_YEAR))


def sortino_ratio(
    history: Sequence[Point], risk_free_annual: Optional[float] = None
) -> Optional[float]:
    """Sortino anualizado: como o Sharpe, mas punindo só a volatilidade de baixa.

    Para cripto costuma ser mais informativo que o Sharpe — oscilar para cima
    não é risco, e o Sharpe penaliza os dois lados igualmente.
    """
    rf = settings.RISK_FREE_RATE_ANNUAL if risk_free_annual is None else risk_free_annual
    ret = annualized_return(history)
    downside = downside_deviation(history)
    if ret is None or downside is None or downside <= 0:
        return None
    return float((ret - rf) / downside)


def calmar_ratio(history: Sequence[Point]) -> Optional[float]:
    """Calmar: retorno anualizado dividido pelo módulo do máximo drawdown."""
    ret = annualized_return(history)
    drawdown = max_drawdown(history)
    if ret is None or drawdown is None or drawdown >= 0:
        return None
    return float(ret / abs(drawdown))


def historical_var(
    history: Sequence[Point], confidence: Optional[float] = None
) -> Optional[float]:
    """VaR histórico de 1 dia, como fração negativa (-0.08 = perder 8%).

    Sem premissa de normalidade: é apenas o percentil empírico dos retornos
    diários observados. Retornos de cripto têm caudas gordas, e o VaR
    paramétrico subestimaria o risco justamente nos dias que importam.
    """
    level = settings.VAR_CONFIDENCE if confidence is None else confidence
    if not 0 < level < 1:
        raise ValueError("confidence deve estar entre 0 e 1")

    returns = _daily_returns(history)
    if returns.size < 2:
        return None
    return float(np.percentile(returns, (1.0 - level) * 100.0))


def conditional_var(
    history: Sequence[Point], confidence: Optional[float] = None
) -> Optional[float]:
    """CVaR / Expected Shortfall: perda média **dado** que o VaR foi rompido."""
    var = historical_var(history, confidence)
    if var is None:
        return None
    returns = _daily_returns(history)
    tail = returns[returns <= var]
    if tail.size < 1:
        return float(var)
    return float(np.mean(tail))


def detect_anomalies(
    history: Sequence[Point], max_step: float = 0.5
) -> List[Dict[str, float]]:
    """Aponta pontos que parecem artefato de coleta, não movimento de mercado.

    Regra de despiking clássica: um ponto é suspeito quando difere de **ambos**
    os vizinhos em mais de ``max_step`` (em módulo) e **na mesma direção** — ou
    seja, um pico ou vale isolado que reverte imediatamente. Mercado costuma
    andar; falha de coleta costuma pular e voltar.

    Isso existe porque o histórico real do projeto contém a sequência
    ``1.295 -> 906 -> 259 -> 1.286`` em cerca de 80 segundos. Não foi queda: foi
    a API respondendo parcialmente e o app somando só os ativos que voltaram.
    O efeito na tela era um drawdown máximo de -80%, inteiramente fictício.

    Args:
        max_step: variação relativa mínima, contra os dois vizinhos, para
            considerar o ponto suspeito (0.5 = 50%).

    Returns:
        Lista de ``{"index", "t", "value", "drop_pct"}``, do pior para o melhor.
        Atenção: ``index`` é a posição na série **saneada** (sem valores <= 0 e
        já ordenada), não na lista recebida. Para remover pontos do arquivo
        original, case por ``t`` — ou use :func:`drop_anomalies`.
    """
    series = _clean_series(history)
    if len(series) < 3:
        return []

    flagged: List[Dict[str, float]] = []
    for i in range(1, len(series) - 1):
        previous = series[i - 1][1]
        current = series[i][1]
        following = series[i + 1][1]
        if previous <= 0 or following <= 0:
            continue

        to_prev = current / previous - 1.0
        to_next = current / following - 1.0
        # Mesmo sinal nos dois lados = pico/vale isolado.
        if to_prev * to_next <= 0:
            continue
        if abs(to_prev) < max_step or abs(to_next) < max_step:
            continue

        flagged.append(
            {
                "index": float(i),
                "t": float(series[i][0]),
                "value": float(current),
                "drop_pct": float(min(to_prev, to_next) * 100.0),
            }
        )

    flagged.sort(key=lambda item: abs(item["drop_pct"]), reverse=True)
    return flagged


def drop_anomalies(
    history: Sequence[Point], max_step: float = 0.5, max_passes: int = 10
) -> Tuple[List[Point], List[Dict[str, float]]]:
    """Remove os artefatos detectados. Devolve ``(série_limpa, removidos)``.

    Roda em passes sucessivos porque as falhas de coleta aparecem em rajada: no
    histórico real, ``1.295 -> 906 -> 259 -> 1.286`` tem dois pontos ruins
    seguidos, e o despiking só enxerga o mais extremo enquanto o vizinho
    também estiver corrompido. Removido o 259, o 906 vira um vale isolado e é
    detectado no passe seguinte.

    Casa por ``t`` (não por índice), então funciona sobre a lista original.
    """
    current = list(history or [])
    removed: List[Dict[str, float]] = []

    for _ in range(max(1, max_passes)):
        found = detect_anomalies(current, max_step=max_step)
        if not found:
            break
        stamps = {item["t"] for item in found}
        current = [point for point in current if point[0] not in stamps]
        removed.extend(found)

    removed.sort(key=lambda item: item["t"])
    return current, removed


def risk_report(
    history: Sequence[Point], risk_free_annual: Optional[float] = None
) -> Dict[str, Optional[float]]:
    """Consolida as métricas temporais em um dicionário.

    Valores ``None`` significam "histórico insuficiente", nunca "risco zero".
    """
    return {
        "points": float(len(_clean_series(history))),
        "total_return_pct": total_return_pct(history),
        "annualized_return": annualized_return(history),
        "annualized_volatility": annualized_volatility(history),
        "max_drawdown": max_drawdown(history),
        "sharpe": sharpe_ratio(history, risk_free_annual),
        "sortino": sortino_ratio(history, risk_free_annual),
        "calmar": calmar_ratio(history),
        "var_95": historical_var(history),
        "cvar_95": conditional_var(history),
    }


# =============================================================================
# Simulação
# =============================================================================
def simulate_gbm_paths(
    S0: float,
    mu: float,
    sigma: float,
    T: float = 1.0,
    steps: int = 252,
    n_sims: int = 100,
    seed: Optional[int] = None,
) -> np.ndarray:
    """Movimento browniano geométrico. Devolve matriz ``(steps + 1, n_sims)``.

    A versão anterior alocava ``(steps, n_sims)`` e preenchia de 1 a ``steps-1``,
    entregando um passo a menos que o pedido. Agora a linha 0 é ``S0`` e existem
    exatamente ``steps`` incrementos.
    """
    if steps < 1 or n_sims < 1:
        raise ValueError("steps e n_sims devem ser >= 1")
    if T <= 0:
        raise ValueError("T deve ser > 0")

    rng = np.random.default_rng(seed)
    dt = T / steps
    paths = np.zeros((steps + 1, n_sims), dtype=float)
    paths[0] = float(S0)

    drift = (mu - 0.5 * sigma**2) * dt
    diffusion = sigma * math.sqrt(dt)
    for step in range(1, steps + 1):
        shocks = rng.standard_normal(n_sims)
        paths[step] = paths[step - 1] * np.exp(drift + diffusion * shocks)

    return paths
