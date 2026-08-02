"""Testes do motor quant."""
from __future__ import annotations

import math

import numpy as np
import pytest

from config import settings
from src import metrics_quant as mq


# -----------------------------------------------------------------------------
# Entropia / HHI
# -----------------------------------------------------------------------------
class TestEntropy:
    def test_carteira_equilibrada_atinge_ln_n(self):
        assert mq.entropy({"a": 1.0, "b": 1.0}) == pytest.approx(math.log(2))
        assert mq.entropy({"a": 1, "b": 1, "c": 1, "d": 1}) == pytest.approx(math.log(4))

    def test_ativo_unico_tem_entropia_zero(self):
        assert mq.entropy({"bitcoin": 1000.0}) == pytest.approx(0.0)

    def test_carteira_vazia_ou_zerada(self):
        assert mq.entropy({}) == 0.0
        assert mq.entropy({"a": 0.0, "b": 0.0}) == 0.0

    def test_valores_negativos_sao_tratados_como_zero(self):
        # Uma posição negativa não deve gerar log de número negativo.
        assert mq.entropy({"a": 100.0, "b": -50.0}) == pytest.approx(0.0)

    def test_entropia_normalizada_fica_entre_0_e_1(self, sample_values):
        assert 0.0 <= mq.normalized_entropy(sample_values) <= 1.0

    def test_normalizada_e_1_quando_pesos_sao_iguais(self):
        assert mq.normalized_entropy({"a": 1, "b": 1, "c": 1}) == pytest.approx(1.0)

    def test_normalizada_permite_comparar_carteiras_de_tamanhos_diferentes(self):
        # A entropia crua cresce com o nº de ativos mesmo com a mesma "qualidade"
        # de alocação; a normalizada não.
        tres = {"a": 1, "b": 1, "c": 1}
        dez = {chr(97 + i): 1 for i in range(10)}
        assert mq.entropy(dez) > mq.entropy(tres)
        assert mq.normalized_entropy(dez) == pytest.approx(mq.normalized_entropy(tres))


class TestHHI:
    def test_ativo_unico_da_1(self):
        assert mq.hhi({"bitcoin": 42.0}) == pytest.approx(1.0)

    def test_n_ativos_iguais_da_1_sobre_n(self):
        assert mq.hhi({"a": 1, "b": 1, "c": 1, "d": 1}) == pytest.approx(0.25)

    def test_valor_conhecido(self, sample_values):
        # 0.5² + 0.3² + 0.2² = 0.38
        assert mq.hhi(sample_values) == pytest.approx(0.38)

    def test_numero_efetivo_de_ativos(self):
        assert mq.effective_assets({"a": 1, "b": 1, "c": 1, "d": 1}) == pytest.approx(4.0)

    def test_numero_efetivo_expoe_concentracao_disfarcada(self):
        # 5 ativos no papel, mas 96% em um só.
        quase_um_ativo = {"btc": 960.0, "a": 10.0, "b": 10.0, "c": 10.0, "d": 10.0}
        assert len(quase_um_ativo) == 5
        assert mq.effective_assets(quase_um_ativo) < 1.2


# -----------------------------------------------------------------------------
# Variância — a regressão mais importante deste módulo
# -----------------------------------------------------------------------------
class TestPortfolioVariance:
    def test_sem_volatilidades_ainda_coincide_com_hhi(self, sample_values):
        # Comportamento matematicamente correto (Σ = identidade), documentado.
        # O bug não era a fórmula: era a UI mostrar isso como métrica separada.
        assert mq.portfolio_variance(sample_values) == pytest.approx(
            mq.hhi(sample_values)
        )

    def test_com_volatilidades_individuais_difere_do_hhi(self, sample_values):
        vols = {"bitcoin": 0.6, "ethereum": 0.9, "solana": 1.4}
        variance = mq.portfolio_variance(sample_values, vol_by_asset=vols)
        assert variance != pytest.approx(mq.hhi(sample_values))
        # 0.5²·0.6² + 0.3²·0.9² + 0.2²·1.4²
        assert variance == pytest.approx(0.25 * 0.36 + 0.09 * 0.81 + 0.04 * 1.96)

    def test_valores_negativos_sao_clampados_como_no_hhi(self):
        # Antes, portfolio_variance somava o valor negativo no total e devolvia
        # 5.0 para um caso em que o HHI dava 1.0.
        carteira = {"a": 100.0, "b": -50.0}
        assert mq.portfolio_variance(carteira) == pytest.approx(mq.hhi(carteira))

    def test_matriz_de_covariancia_completa_captura_correlacao(self):
        valores = {"a": 500.0, "b": 500.0}
        # Mesmas variâncias; a correlação é o que muda.
        cov_positiva = np.array([[0.04, 0.04], [0.04, 0.04]])
        cov_negativa = np.array([[0.04, -0.04], [-0.04, 0.04]])
        assert mq.portfolio_variance(valores, cov_matrix=cov_positiva) == pytest.approx(0.04)
        # Hedge perfeito zera o risco — impossível de enxergar com Σ diagonal.
        assert mq.portfolio_variance(valores, cov_matrix=cov_negativa) == pytest.approx(0.0)

    def test_matriz_com_shape_errado_levanta(self, sample_values):
        with pytest.raises(ValueError, match="incompatível"):
            mq.portfolio_variance(sample_values, cov_matrix=np.eye(2))

    def test_carteira_vazia(self):
        assert mq.portfolio_variance({}) == 0.0


# -----------------------------------------------------------------------------
# Velocidade
# -----------------------------------------------------------------------------
class TestVelocity:
    def test_calculo_basico(self):
        history = [(0.0, 1000.0), (100.0, 1100.0)]
        assert mq.velocity(history, min_dt_seconds=10) == pytest.approx(1.0)

    def test_poucos_pontos(self):
        assert mq.velocity([]) is None
        assert mq.velocity([(0.0, 100.0)]) is None

    def test_ignora_par_com_dt_minusculo(self):
        # Regressão: dois reruns do Streamlit a 0,4s produziam 1,25 USD/s.
        history = [(0.0, 1000.0), (3600.0, 1010.0), (3600.4, 1010.5)]
        rapido = (1010.5 - 1010.0) / 0.4
        assert rapido == pytest.approx(1.25)

        resultado = mq.velocity(history, min_dt_seconds=60)
        assert abs(resultado) < 0.01
        # Compara o último ponto com o de 3600s antes, não com o de 0,4s antes.
        assert resultado == pytest.approx((1010.5 - 1000.0) / 3600.4)

    def test_sem_par_valido_usa_o_intervalo_completo(self):
        history = [(0.0, 1000.0), (1.0, 1002.0)]
        assert mq.velocity(history, min_dt_seconds=600) == pytest.approx(2.0)

    def test_timestamps_fora_de_ordem_sao_ordenados(self):
        # O history.csv real tinha Δt negativo, o que devolvia None.
        bagunçado = [(200.0, 1200.0), (0.0, 1000.0), (100.0, 1100.0)]
        assert mq.velocity(bagunçado, min_dt_seconds=10) == pytest.approx(1.0)

    def test_ols_e_mais_estavel_que_dois_pontos(self):
        # Tendência limpa de 1 USD/s com um outlier no fim.
        history = [(float(i * 60), 1000.0 + i * 60.0) for i in range(30)]
        history.append((history[-1][0] + 60.0, history[-1][1] + 600.0))
        assert mq.velocity_ols(history, window_seconds=3600) == pytest.approx(1.0, abs=0.35)


# -----------------------------------------------------------------------------
# Volatilidade
# -----------------------------------------------------------------------------
class TestResample:
    def test_grade_e_regular(self):
        history = [(0.0, 100.0), (900.0, 110.0), (5000.0, 120.0), (7200.0, 130.0)]
        grid = mq.resample_series(history, interval_seconds=3600)
        tempos = [t for t, _ in grid]
        assert tempos == [0.0, 3600.0, 7200.0]

    def test_locf_carrega_o_ultimo_valor_conhecido(self):
        history = [(0.0, 100.0), (100.0, 150.0), (7200.0, 130.0)]
        grid = mq.resample_series(history, interval_seconds=3600)
        # Em t=3600 nada novo chegou desde t=100: o valor é 150.
        assert grid[1] == (3600.0, 150.0)

    def test_janela_menor_que_um_passo(self):
        history = [(0.0, 100.0), (60.0, 105.0)]
        assert mq.resample_series(history, interval_seconds=3600) == [(0.0, 100.0), (60.0, 105.0)]

    def test_serie_curta_passa_direto(self):
        assert mq.resample_series([(0.0, 100.0)], 3600) == [(0.0, 100.0)]
        assert mq.resample_series([], 3600) == []

    def test_intervalo_invalido_levanta(self):
        with pytest.raises(ValueError):
            mq.resample_series([(0.0, 1.0), (1.0, 2.0)], interval_seconds=0)

    def test_retornos_uniformes_devolvem_o_intervalo(self):
        history = [(float(i * 600), 100.0 + i) for i in range(40)]
        returns, interval = mq.uniform_log_returns(history, interval_seconds=3600)
        assert interval == 3600
        assert returns.size == len(mq.resample_series(history, 3600)) - 1

    def test_intervalo_nunca_fica_abaixo_do_ttl_do_cache(self):
        # O valor da carteira não pode mudar mais rápido que o cache de preços,
        # então medir retorno abaixo do TTL é medir artefato de amostragem.
        from config import settings

        assert settings.RETURNS_RESAMPLE_SECONDS >= settings.MARKET_CACHE_TTL


class TestRegressaoDadosReais:
    """Regressões extraídas do `data/history.csv` de produção."""

    @staticmethod
    def _serie_com_rajada():
        # Reproduz o padrão real: série calma de hora em hora, com uma rajada de
        # amostras a poucos segundos de distância no meio (reruns do Streamlit).
        pontos = [(float(i * 3600), 1200.0 + i) for i in range(24)]
        base_t, base_v = pontos[12]
        pontos += [(base_t + 18.75, base_v * 4.5), (base_t + 40.0, base_v)]
        return sorted(pontos)

    def test_rajada_de_amostras_nao_explode_a_volatilidade(self):
        # Antes: um r=+1.50 em 18,75 s virava +10.209%/dia (fator 68x), e a
        # volatilidade anualizada saía em 16.867%.
        vol = mq.annualized_volatility(self._serie_com_rajada())
        assert vol is not None
        assert vol < 20.0, f"volatilidade anualizada implausível: {vol * 100:.0f}%"

    def test_cvar_nao_passa_de_uma_perda_total(self):
        # Antes: CVaR 95% = -840,87%, ou seja, perder 8x o patrimônio em um dia.
        cvar = mq.conditional_var(self._serie_com_rajada())
        assert cvar is not None
        assert cvar > -1.0, f"CVaR implausível: {cvar * 100:.0f}%"

    def test_var_tambem_fica_plausivel(self):
        # A série da rajada só sobe, então um percentil 5% positivo é o
        # resultado correto — o que importa é o valor ficar numa faixa sã.
        var = mq.historical_var(self._serie_com_rajada())
        assert var is not None
        assert -1.0 < var < 0.5, f"VaR implausível: {var * 100:.0f}%"

    def test_var_fica_negativo_quando_a_serie_cai(self):
        # Série que oscila de hora em hora (então existem retornos negativos na
        # grade), com a mesma rajada de reruns no meio.
        pontos = [
            (float(i * 3600), 1200.0 * (1.03 if i % 2 else 0.97)) for i in range(24)
        ]
        base_t, base_v = pontos[12]
        pontos += [(base_t + 18.75, base_v * 4.5), (base_t + 40.0, base_v)]

        var = mq.historical_var(sorted(pontos))
        assert var is not None
        assert -1.0 < var < 0.0

    def test_valores_zerados_nao_viram_queda_real(self):
        # A API falhando gravava V = 0,00; a série limpa tem de ignorá-los em vez
        # de registrar -100% e depois +infinito.
        com_zeros = [
            (0.0, 1000.0),
            (3600.0, 0.0),
            (7200.0, 1010.0),
            (10800.0, 0.0),
            (14400.0, 1020.0),
        ]
        limpo = [(0.0, 1000.0), (7200.0, 1010.0), (14400.0, 1020.0)]
        assert mq.max_drawdown(com_zeros) == pytest.approx(mq.max_drawdown(limpo))
        assert mq.max_drawdown(com_zeros) == pytest.approx(0.0)

    def test_detecta_a_leitura_parcial_do_historico_real(self):
        # Padrão exato do data/history.csv de produção: 1295 -> 906 -> 259 e de
        # volta a 1286 em ~80 s. Nenhum mercado faz isso; a API respondeu pela
        # metade e o app somou só os ativos que voltaram.
        real = [
            (1771879000.0, 1295.62),
            (1771879050.0, 906.93),
            (1771879079.0, 259.12),
            (1771879160.0, 1286.66),
            (1771882760.0, 1290.00),
        ]
        anomalias = mq.detect_anomalies(real)
        assert anomalias, "a queda fictícia de -80% não foi detectada"
        assert any(a["value"] == pytest.approx(259.12) for a in anomalias)

    def test_limpar_os_artefatos_corrige_o_drawdown(self):
        real = [
            (0.0, 1295.62),
            (50.0, 906.93),
            (79.0, 259.12),
            (160.0, 1286.66),
            (3760.0, 1290.00),
        ]
        assert mq.max_drawdown(real) == pytest.approx(-0.80, abs=0.01)

        limpo, removidos = mq.drop_anomalies(real)
        assert removidos
        assert abs(mq.max_drawdown(limpo)) < 0.35

    def test_drop_anomalies_casa_por_timestamp_e_nao_por_indice(self):
        # Regressão do tools/clean_history.py: detect_anomalies indexa a série
        # saneada, então filtrar a lista original por índice removia a linha
        # errada e o drawdown não mudava.
        com_zeros = [
            (0.0, 1000.0),
            (10.0, 0.0),      # descartado pelo saneamento -> desloca os índices
            (20.0, 1000.0),
            (30.0, 50.0),     # o artefato de verdade
            (40.0, 1000.0),
        ]
        limpo, removidos = mq.drop_anomalies(com_zeros)
        assert [item["value"] for item in removidos] == [50.0]
        assert (30.0, 50.0) not in limpo
        assert (0.0, 1000.0) in limpo

    def test_drop_anomalies_faz_passes_sucessivos(self):
        # Dois artefatos seguidos: enquanto o vizinho também estiver corrompido,
        # o despiking só enxerga o mais extremo.
        rajada = [(0.0, 1000.0), (10.0, 600.0), (20.0, 100.0), (30.0, 1000.0), (40.0, 1010.0)]
        _limpo, removidos = mq.drop_anomalies(rajada, max_step=0.35)
        assert {item["value"] for item in removidos} == {600.0, 100.0}

    def test_drop_anomalies_e_no_op_em_serie_limpa(self, rising_history):
        limpo, removidos = mq.drop_anomalies(rising_history)
        assert removidos == []
        assert limpo == list(rising_history)

    def test_drop_anomalies_respeita_o_limite_de_passes(self):
        rajada = [(0.0, 1000.0), (10.0, 600.0), (20.0, 100.0), (30.0, 1000.0), (40.0, 1010.0)]
        _limpo, removidos = mq.drop_anomalies(rajada, max_step=0.35, max_passes=1)
        assert len(removidos) == 1

    def test_nao_marca_tendencia_legitima(self):
        # Uma queda real e sustentada não pode ser confundida com artefato.
        queda = [(float(i * 3600), 1000.0 * (0.9**i)) for i in range(12)]
        assert mq.detect_anomalies(queda) == []

    def test_nao_marca_oscilacao_pequena(self):
        calmo = [(float(i * 3600), 1000.0 + (i % 3) * 5) for i in range(20)]
        assert mq.detect_anomalies(calmo) == []

    def test_serie_curta_nao_tem_o_que_marcar(self):
        assert mq.detect_anomalies([(0.0, 100.0), (1.0, 5.0)]) == []
        assert mq.detect_anomalies([]) == []

    def test_limiar_e_configuravel(self):
        pico = [(0.0, 100.0), (3600.0, 140.0), (7200.0, 100.0)]
        assert mq.detect_anomalies(pico, max_step=0.5) == []
        assert mq.detect_anomalies(pico, max_step=0.3) != []

    def test_metricas_permanecem_finitas_com_dados_sujos(self):
        sujo = [
            (0.0, 1000.0),
            (0.0005, 1000.0),   # Δt sub-milissegundo
            (18.75, 4500.0),    # salto absurdo em segundos
            (60.0, 259.12),     # leitura parcial
            (3600.0, 1010.0),
            (7200.0, 1005.0),
            (25444.0, 1015.0),  # buraco longo
        ]
        relatorio = mq.risk_report(sujo)
        for chave, valor in relatorio.items():
            assert valor is None or math.isfinite(valor), f"{chave} = {valor}"


class TestVolatility:
    def test_serie_constante_tem_vol_zero(self, flat_history):
        assert mq.portfolio_volatility_from_history(flat_history) == pytest.approx(0.0)
        assert mq.annualized_volatility(flat_history) == pytest.approx(0.0)

    def test_historico_curto_devolve_none(self):
        assert mq.portfolio_volatility_from_history([(0.0, 100.0)]) is None
        assert mq.annualized_volatility([]) is None

    def test_um_zero_no_meio_nao_apaga_a_volatilidade(self):
        # Regressão: `if np.any(values <= 0): return None` descartava a série toda.
        limpo = [(0.0, 100.0), (3600.0, 101.0), (7200.0, 99.0), (10800.0, 102.0)]
        com_zero = [(0.0, 100.0), (1800.0, 0.0), (3600.0, 101.0), (7200.0, 99.0), (10800.0, 102.0)]
        assert mq.portfolio_volatility_from_history(com_zero) is not None
        assert mq.portfolio_volatility_from_history(com_zero) == pytest.approx(
            mq.portfolio_volatility_from_history(limpo)
        )

    def test_normalizacao_por_sqrt_dt_torna_a_estimativa_estavel(self):
        # Um único processo real, observado em duas frequências diferentes.
        # A volatilidade anualizada tem de bater: é isso que faz o número medir
        # mercado em vez de medir com que frequência o usuário abre o app.
        rng = np.random.default_rng(7)
        passo = 60.0  # 1 minuto por incremento
        values = [100.0]
        for shock in rng.normal(0, 0.002, 20_000):
            values.append(values[-1] * math.exp(shock))
        caminho = [(float(i * passo), v) for i, v in enumerate(values)]

        denso = mq.annualized_volatility(caminho)       # a cada 1 min
        esparso = mq.annualized_volatility(caminho[::30])  # a cada 30 min

        assert denso == pytest.approx(esparso, rel=0.10)

    def test_sem_normalizacao_a_estimativa_bruta_se_desloca(self):
        # Contraprova do teste acima: a métrica bruta (sem √Δt) muda de escala
        # só por mudar a frequência de amostragem.
        rng = np.random.default_rng(7)
        values = [100.0]
        for shock in rng.normal(0, 0.002, 20_000):
            values.append(values[-1] * math.exp(shock))
        caminho = [(float(i * 60.0), v) for i, v in enumerate(values)]

        bruta_densa = mq.portfolio_volatility_from_history(caminho)
        bruta_esparsa = mq.portfolio_volatility_from_history(caminho[::30])
        # Cresce ~√30 ≈ 5,5x ao amostrar 30x mais espaçado.
        assert bruta_esparsa == pytest.approx(bruta_densa * math.sqrt(30), rel=0.15)

    def test_volatilidade_bruta_depende_da_amostragem(self, rising_history):
        # Documenta por que a versão anualizada existe.
        bruta = mq.portfolio_volatility_from_history(rising_history)
        anualizada = mq.annualized_volatility(rising_history)
        assert bruta is not None and anualizada is not None
        assert anualizada > bruta

    def test_por_ativo(self):
        historico = {
            "bitcoin": [(float(i * 3600), 100.0 * (1.001**i)) for i in range(20)],
            "solana": [(float(i * 3600), 10.0 * (1.05 if i % 2 else 0.95) ** i) for i in range(20)],
        }
        vols = mq.volatility_by_asset(historico)
        assert set(vols) == {"bitcoin", "solana"}
        assert vols["solana"] > vols["bitcoin"]

    def test_por_ativo_ignora_serie_curta(self):
        assert mq.volatility_by_asset({"btc": [(0.0, 1.0)]}) == {}


# -----------------------------------------------------------------------------
# Covariância / correlação
# -----------------------------------------------------------------------------
class TestCovariance:
    @staticmethod
    def _random_walk(seed=5, n=40, dt=3600.0, start=100.0):
        """Caminho com retornos que realmente variam.

        Série geométrica pura (100·1.01^i) tem retorno log constante e desvio
        zero — correlação nem existe nesse caso.
        """
        rng = np.random.default_rng(seed)
        values = [start]
        for shock in rng.normal(0, 0.02, n):
            values.append(values[-1] * math.exp(shock))
        return [(float(i * dt), v) for i, v in enumerate(values)]

    def test_correlacao_perfeita(self):
        base = self._random_walk()
        # Escalar o preço não muda o retorno log -> correlação exatamente 1.
        historico = {"a": base, "b": [(t, v * 3) for t, v in base]}
        names, corr = mq.correlation_matrix_from_history(historico)
        assert names == ["a", "b"]
        assert corr is not None
        assert corr[0][1] == pytest.approx(1.0, abs=1e-9)

    def test_correlacao_negativa(self):
        base = self._random_walk(seed=9)
        # Inverter o preço nega o retorno log -> correlação exatamente -1.
        espelho = [(t, 10_000.0 / v) for t, v in base]
        _names, corr = mq.correlation_matrix_from_history({"a": base, "b": espelho})
        assert corr is not None
        assert corr[0][1] == pytest.approx(-1.0, abs=1e-9)

    def test_series_com_retorno_constante_nao_geram_correlacao(self):
        # Regressão da guarda de desvio ~0: uma série geométrica limpa tem
        # std ≈ 1e-17, e comparar com zero exato deixava passar um coeficiente
        # que era puro erro de arredondamento.
        geometrica = [(float(i * 3600), 100.0 * (1.01**i)) for i in range(12)]
        outra = [(float(i * 3600), 50.0 * (1.02**i)) for i in range(12)]
        _names, corr = mq.correlation_matrix_from_history({"a": geometrica, "b": outra})
        assert corr is None

    def test_dados_insuficientes_devolve_none(self):
        _names, corr = mq.correlation_matrix_from_history({"a": [(0.0, 1.0)]})
        assert corr is None

    def test_serie_constante_nao_gera_correlacao(self, flat_history):
        _names, corr = mq.correlation_matrix_from_history(
            {"a": flat_history, "b": flat_history}
        )
        # std = 0 geraria divisão por zero no corrcoef.
        assert corr is None

    def test_alinhamento_usa_apenas_timestamps_comuns(self):
        a = [(0.0, 100.0), (3600.0, 101.0), (7200.0, 102.0)]
        b = [(0.0, 50.0), (7200.0, 52.0), (10800.0, 53.0)]
        names, returns = mq.aligned_asset_returns({"a": a, "b": b})
        assert names == ["a", "b"]
        assert returns.shape == (1, 2)  # 2 instantes comuns -> 1 retorno

    def test_covariancia_a_partir_do_historico(self):
        historico = {
            "a": [(float(i * 3600), 100.0 * (1.01**i)) for i in range(10)],
            "b": [(float(i * 3600), 50.0 * (1.02**i)) for i in range(10)],
        }
        names, cov = mq.covariance_matrix_from_history(historico)
        assert names == ["a", "b"]
        assert cov is not None and cov.shape == (2, 2)
        assert cov[0][1] == pytest.approx(cov[1][0])


# -----------------------------------------------------------------------------
# Métricas de risco
# -----------------------------------------------------------------------------
class TestDrawdown:
    def test_serie_sempre_subindo_nao_tem_drawdown(self, rising_history):
        assert mq.max_drawdown(rising_history) == pytest.approx(0.0)

    def test_queda_de_pico_a_vale(self, volatile_history):
        # Pico 130 -> vale 100 = -23,08%. Mas 120 -> 90 = -25% é pior.
        assert mq.max_drawdown(volatile_history) == pytest.approx(-0.25)

    def test_historico_curto(self):
        assert mq.max_drawdown([(0.0, 100.0)]) is None

    def test_curva_de_drawdown_e_sempre_nao_positiva(self, volatile_history):
        curva = mq.drawdown_series(volatile_history)
        assert len(curva) == len(volatile_history)
        assert all(value <= 1e-12 for _, value in curva)
        assert curva[0][1] == pytest.approx(0.0)


class TestRiskRatios:
    def test_sharpe_none_quando_nao_ha_volatilidade(self, flat_history):
        assert mq.sharpe_ratio(flat_history) is None

    def test_sharpe_positivo_em_serie_crescente(self, rising_history):
        assert mq.sharpe_ratio(rising_history) > 0

    def test_sortino_ignora_volatilidade_de_alta(self):
        # Série que só sobe, em saltos irregulares: sem retorno negativo,
        # o downside deviation é zero e o Sortino não é definido.
        so_sobe = [(float(i * 3600), 100.0 * (1.0 + 0.02 * (i % 3 + 1))) for i in range(12)]
        so_sobe = [(t, v) for t, v in sorted(so_sobe)]
        crescente = [(float(i * 3600), 100.0 * (1.03**i)) for i in range(12)]
        assert mq.downside_deviation(crescente) is None
        assert mq.sortino_ratio(crescente) is None

    def test_sortino_definido_quando_ha_quedas(self, volatile_history):
        assert mq.downside_deviation(volatile_history) is not None

    def test_sortino_maior_que_sharpe_quando_a_alta_domina(self):
        # Muita oscilação para cima, pouca para baixo: o Sharpe pune ambas,
        # o Sortino só a de baixo.
        valores = [100, 130, 125, 170, 165, 220, 215, 280]
        history = [(float(i * 86400), float(v)) for i, v in enumerate(valores)]
        sharpe = mq.sharpe_ratio(history)
        sortino = mq.sortino_ratio(history)
        assert sharpe is not None and sortino is not None
        assert sortino > sharpe

    def test_calmar_none_sem_drawdown(self, rising_history):
        assert mq.calmar_ratio(rising_history) is None

    def test_calmar_definido_com_drawdown(self, volatile_history):
        assert mq.calmar_ratio(volatile_history) is not None

    def test_retorno_anualizado_de_serie_constante_e_zero(self, flat_history):
        assert mq.annualized_return(flat_history) == pytest.approx(0.0)

    def test_retorno_total(self, volatile_history):
        # 100 -> 105
        assert mq.total_return_pct(volatile_history) == pytest.approx(5.0)


class TestVaR:
    def test_var_none_com_poucos_pontos(self):
        assert mq.historical_var([(0.0, 100.0), (3600.0, 101.0)]) is None

    def test_var_e_negativo_em_serie_volatil(self, volatile_history):
        assert mq.historical_var(volatile_history) < 0

    def test_cvar_e_pior_ou_igual_ao_var(self, volatile_history):
        var = mq.historical_var(volatile_history)
        cvar = mq.conditional_var(volatile_history)
        assert cvar <= var

    def test_confianca_invalida_levanta(self, volatile_history):
        with pytest.raises(ValueError):
            mq.historical_var(volatile_history, confidence=1.5)

    def test_confianca_maior_da_var_mais_severo(self):
        rng = np.random.default_rng(11)
        values = [100.0]
        for shock in rng.normal(0, 0.03, 500):
            values.append(values[-1] * math.exp(shock))
        history = [(float(i * 86400), v) for i, v in enumerate(values)]
        assert mq.historical_var(history, 0.99) < mq.historical_var(history, 0.90)


class TestRiskReport:
    def test_contem_todas_as_chaves(self, volatile_history):
        report = mq.risk_report(volatile_history)
        for key in (
            "points",
            "total_return_pct",
            "annualized_return",
            "annualized_volatility",
            "max_drawdown",
            "sharpe",
            "sortino",
            "calmar",
            "var_95",
            "cvar_95",
        ):
            assert key in report

    def test_historico_vazio_nao_levanta_e_devolve_none(self):
        report = mq.risk_report([])
        assert report["points"] == 0.0
        assert report["sharpe"] is None
        assert report["max_drawdown"] is None


# -----------------------------------------------------------------------------
# Retornos e simulação
# -----------------------------------------------------------------------------
class TestLogReturns:
    def test_descarta_dt_nao_positivo(self):
        history = [(0.0, 100.0), (0.0, 101.0), (3600.0, 102.0)]
        pairs = mq.log_returns_with_dt(history)
        assert all(dt > 0 for _, dt in pairs)

    def test_descarta_valores_nao_positivos(self):
        history = [(0.0, 100.0), (3600.0, -5.0), (7200.0, 110.0)]
        pairs = mq.log_returns_with_dt(history)
        assert len(pairs) == 1
        assert pairs[0][0] == pytest.approx(math.log(1.1))


class TestGBM:
    def test_shape_inclui_o_ponto_inicial(self):
        # Regressão: a versão anterior devolvia (steps, n_sims) e entregava um
        # incremento a menos que o solicitado.
        paths = mq.simulate_gbm_paths(100.0, 0.1, 0.2, steps=50, n_sims=7, seed=1)
        assert paths.shape == (51, 7)

    def test_comeca_em_s0(self):
        paths = mq.simulate_gbm_paths(250.0, 0.0, 0.3, steps=10, n_sims=3, seed=2)
        assert np.allclose(paths[0], 250.0)

    def test_seed_torna_reprodutivel(self):
        a = mq.simulate_gbm_paths(100.0, 0.05, 0.4, steps=20, n_sims=5, seed=42)
        b = mq.simulate_gbm_paths(100.0, 0.05, 0.4, steps=20, n_sims=5, seed=42)
        assert np.allclose(a, b)

    def test_vol_zero_gera_crescimento_deterministico(self):
        paths = mq.simulate_gbm_paths(100.0, 0.2, 0.0, T=1.0, steps=100, n_sims=4, seed=3)
        assert np.allclose(paths[-1], 100.0 * math.exp(0.2), rtol=1e-9)

    @pytest.mark.parametrize("steps,n_sims", [(0, 10), (10, 0), (-1, 5)])
    def test_parametros_invalidos(self, steps, n_sims):
        with pytest.raises(ValueError):
            mq.simulate_gbm_paths(100.0, 0.1, 0.2, steps=steps, n_sims=n_sims)

    def test_T_invalido(self):
        with pytest.raises(ValueError):
            mq.simulate_gbm_paths(100.0, 0.1, 0.2, T=0)


def test_anualizacao_usa_365_dias_por_ser_cripto():
    # Cripto negocia 24/7; usar 252 dias úteis subestimaria a escala.
    assert settings.TRADING_DAYS_PER_YEAR == 365
    assert settings.SECONDS_PER_YEAR == 365 * 24 * 3600
