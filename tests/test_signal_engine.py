"""Testes do signal engine.

O foco aqui é a regressão que motivou a reescrita: nenhum componente sozinho
pode dominar o score.
"""
from __future__ import annotations

import math

import pytest

from src import signal_engine as se


class TestClassify:
    @pytest.mark.parametrize(
        "score,esperado",
        [
            (-10.0, "bearish"),
            (-2.01, "bearish"),
            (-2.0, "normal"),  # fronteira inclusiva
            (0.0, "normal"),
            (2.0, "normal"),
            (2.01, "opportunity"),
            (10.0, "opportunity"),
        ],
    )
    def test_fronteiras(self, score, esperado):
        assert se.classify_signal(score) == esperado

    def test_thresholds_customizados(self):
        assert se.classify_signal(1.0, bearish_threshold=-0.5, opportunity_threshold=0.5) == (
            "opportunity"
        )

    def test_thresholds_invertidos_levantam(self):
        with pytest.raises(ValueError):
            se.classify_signal(0.0, bearish_threshold=5.0, opportunity_threshold=-5.0)

    def test_nan_vira_normal(self):
        assert se.classify_signal(float("nan")) == "normal"


class TestComponentes:
    def test_todos_ficam_no_intervalo_unitario(self):
        extremos = [
            se.momentum_component(1e9, 1000.0),
            se.momentum_component(-1e9, 1000.0),
            se.volatility_component(1e6),
            se.pnl_component(1e9),
            se.pnl_component(-1e9),
            se.diversification_component(10.0, 0.0, 100),
            se.diversification_component(0.0, 1.0, 1),
        ]
        assert all(-1.0 <= value <= 1.0 for value in extremos)

    def test_momentum_e_relativo_ao_tamanho_da_carteira(self):
        # Mesma velocidade absoluta, carteiras de tamanhos diferentes: a
        # carteira pequena está se movendo muito mais, proporcionalmente.
        pequena = se.momentum_component(vdot=0.1, v_usd=1_000.0)
        grande = se.momentum_component(vdot=0.1, v_usd=10_000_000.0)
        # +0,1 USD/s em 1.000 USD é +36%/h; em 10 milhões é ruído de arredondamento.
        assert pequena > 0.99
        assert grande == pytest.approx(0.0, abs=0.01)

    def test_momentum_neutro_sem_valor_de_carteira(self):
        assert se.momentum_component(0.5, None) == 0.0
        assert se.momentum_component(0.5, 0.0) == 0.0
        assert se.momentum_component(None, 1000.0) == 0.0

    def test_volatilidade_nunca_e_positiva(self):
        for vol in (0.0, 0.3, 1.0, 5.0):
            assert se.volatility_component(vol) <= 0.0

    def test_volatilidade_maior_penaliza_mais(self):
        assert se.volatility_component(2.0) < se.volatility_component(0.2)

    def test_pnl_desconhecido_e_neutro(self):
        # None (sem entry_price cadastrado) != 0% de retorno.
        assert se.pnl_component(None) == 0.0
        assert se.pnl_component(0.0) == 0.0

    def test_pnl_satura(self):
        # tanh comprime: dobrar o retorno não dobra a contribuição.
        assert se.pnl_component(20.0) == pytest.approx(math.tanh(1.0))
        assert se.pnl_component(40.0) < 2 * se.pnl_component(20.0)
        assert se.pnl_component(500.0) == pytest.approx(1.0)
        assert se.pnl_component(1e9) <= 1.0

    def test_diversificacao_usa_entropia_normalizada(self):
        # Regressão: entropia crua cresce com ln(n) e o termo aumentava só por
        # haver mais ativos, mesmo com a mesma qualidade de alocação.
        tres = se.diversification_component(entropy=math.log(3), hhi=1 / 3, n_assets=3)
        dez = se.diversification_component(entropy=math.log(10), hhi=1 / 10, n_assets=10)
        assert tres == pytest.approx(1 - 1 / 3)
        assert dez == pytest.approx(1 - 1 / 10)
        assert tres <= 1.0 and dez <= 1.0

    def test_diversificacao_de_ativo_unico(self):
        assert se.diversification_component(0.0, 1.0, 1) == pytest.approx(-1.0)

    def test_diversificacao_sem_dados(self):
        assert se.diversification_component(None, None) == 0.0


class TestScore:
    def test_permanece_no_intervalo_mesmo_com_entradas_absurdas(self):
        score = se.compute_signal_score(
            pnl_pct=1e12,
            vdot=1e12,
            volatility=1e12,
            entropy=1e12,
            hhi=1e12,
            v_usd=1.0,
            n_assets=3,
        )
        assert -se.SCORE_RANGE <= score <= se.SCORE_RANGE

    def test_regressao_velocidade_ruidosa_nao_estoura_o_score(self):
        # Cenário medido no histórico real: dV/dt = 1,25 USD/s numa carteira de
        # ~1.200 USD. A fórmula antiga (0.4·vdot·100) dava 50 pontos num score
        # cuja fronteira era ±2, prendendo o estado em "opportunity".
        score = se.compute_signal_score(
            pnl_pct=0.0,
            vdot=1.25,
            volatility=0.5,
            entropy=1.0,
            hhi=0.35,
            v_usd=1200.0,
            n_assets=5,
        )
        assert abs(score) <= se.SCORE_RANGE
        # O momentum contribui no máximo 40% de 10 pontos.
        contribuicao = se.compute_signal_breakdown(
            pnl_pct=0.0, vdot=1.25, volatility=0.5, entropy=1.0, hhi=0.35,
            v_usd=1200.0, n_assets=5,
        ).contributions["momentum"]
        assert abs(contribuicao) <= 4.0 + 1e-9

    def test_regressao_pnl_nao_decide_sozinho_o_estado(self):
        # Antes, +7% de PnL já classificava como "opportunity" independentemente
        # de risco ou momentum.
        estado = se.compute_signal_breakdown(
            pnl_pct=7.0, vdot=0.0, volatility=0.5, entropy=1.0, hhi=0.35,
            v_usd=1000.0, n_assets=3,
        ).state
        assert estado == "normal"

    def test_pnl_extremo_com_tudo_neutro_ainda_nao_basta(self):
        # 30% do range = 3 pontos no máximo, contra volatilidade e diversificação.
        contribuicao = se.compute_signal_breakdown(
            pnl_pct=1e6, vdot=None, volatility=None, entropy=None, hhi=None,
        ).contributions["pnl"]
        assert contribuicao == pytest.approx(3.0, abs=1e-6)

    def test_cenario_construtivo_gera_oportunidade(self):
        breakdown = se.compute_signal_breakdown(
            pnl_pct=60.0,       # bom retorno
            vdot=0.05,          # subindo
            volatility=0.15,    # calmo para cripto
            entropy=math.log(5),
            hhi=0.2,            # bem distribuída
            v_usd=10_000.0,
            n_assets=5,
        )
        assert breakdown.state == "opportunity"

    def test_cenario_adverso_gera_bearish(self):
        breakdown = se.compute_signal_breakdown(
            pnl_pct=-60.0,
            vdot=-0.5,
            volatility=3.0,
            entropy=0.0,
            hhi=1.0,
            v_usd=1_000.0,
            n_assets=1,
        )
        assert breakdown.state == "bearish"

    def test_entradas_totalmente_ausentes_ficam_neutras(self):
        breakdown = se.compute_signal_breakdown(None, None, None, None, None)
        assert breakdown.score == pytest.approx(0.0)
        assert breakdown.state == "normal"

    def test_contribuicoes_somam_o_score(self):
        breakdown = se.compute_signal_breakdown(
            pnl_pct=12.0, vdot=0.01, volatility=0.8, entropy=1.2, hhi=0.3,
            v_usd=5000.0, n_assets=4,
        )
        assert sum(breakdown.contributions.values()) == pytest.approx(breakdown.score)

    def test_pesos_customizados_sao_renormalizados(self):
        so_pnl = se.compute_signal_breakdown(
            pnl_pct=1e6, vdot=1.0, volatility=1.0, entropy=1.0, hhi=0.5,
            v_usd=100.0, n_assets=2,
            weights={"momentum": 0, "volatility": 0, "pnl": 1, "diversification": 0},
        )
        assert so_pnl.score == pytest.approx(se.SCORE_RANGE, abs=1e-6)

    def test_pesos_zerados_levantam(self):
        with pytest.raises(ValueError):
            se.compute_signal_score(
                0.0, 0.0, 0.0, 0.0, 0.0,
                weights={"momentum": 0, "volatility": 0, "pnl": 0, "diversification": 0},
            )

    def test_monotonicidade_no_pnl(self):
        def score(pnl):
            return se.compute_signal_score(
                pnl_pct=pnl, vdot=0.0, volatility=0.5, entropy=1.0, hhi=0.3,
                v_usd=1000.0, n_assets=3,
            )

        valores = [score(p) for p in (-50, -10, 0, 10, 50)]
        assert valores == sorted(valores)


class TestBreakdown:
    def test_as_dict_e_serializavel(self):
        import json

        breakdown = se.compute_signal_breakdown(
            5.0, 0.01, 0.5, 1.0, 0.3, v_usd=1000.0, n_assets=3
        )
        assert json.loads(json.dumps(breakdown.as_dict()))["state"] == breakdown.state

    def test_explicacao_cita_o_componente_dominante(self):
        breakdown = se.compute_signal_breakdown(
            pnl_pct=1e6, vdot=None, volatility=None, entropy=None, hhi=None
        )
        assert "retorno acumulado" in se.explain_signal(breakdown)

    def test_explicacao_com_tudo_neutro(self):
        breakdown = se.compute_signal_breakdown(None, None, None, None, None)
        assert "neutros" in se.explain_signal(breakdown)
