"""Testes da avaliação walk-forward.

O ponto mais importante aqui não é o número que sai, e sim a garantia de que
**nenhuma informação do futuro** entra no cálculo do sinal. Um backtest com
vazamento produz resultados excelentes e completamente falsos.
"""
from __future__ import annotations

import math

import pytest

from src import backtest as bt

DAY = 86400.0


def serie(valores, dt=DAY):
    return [(float(i * dt), float(v)) for i, v in enumerate(valores)]


class TestForwardReturn:
    def test_calculo_basico(self):
        s = serie([100, 110, 120, 130])
        assert bt._forward_return(s, 0, DAY) == pytest.approx(0.10)
        assert bt._forward_return(s, 0, 2 * DAY) == pytest.approx(0.20)

    def test_sem_ponto_futuro_devolve_none(self):
        s = serie([100, 110])
        assert bt._forward_return(s, 1, DAY) is None

    def test_horizonte_maior_que_a_serie(self):
        s = serie([100, 110, 120])
        assert bt._forward_return(s, 0, 100 * DAY) is None


class TestLookbackWindow:
    def test_respeita_a_janela(self):
        s = serie(list(range(1, 21)))
        janela = bt._lookback_window(s, 19, 5 * DAY)
        assert len(janela) == 6  # 5 dias atrás + o próprio ponto
        assert janela[-1] == s[19]

    def test_nao_inclui_o_futuro(self):
        # A garantia central do walk-forward.
        s = serie(list(range(1, 21)))
        janela = bt._lookback_window(s, 10, 30 * DAY)
        assert all(t <= s[10][0] for t, _ in janela)
        assert janela[-1] == s[10]


class TestEvaluateSignal:
    def test_serie_curta_devolve_veredito_de_amostra_insuficiente(self):
        resultado = bt.evaluate_signal(serie([100, 101, 102]))
        assert resultado["samples"] == 0
        assert "insuficiente" in resultado["verdict"]

    def test_produz_observacoes_em_serie_longa(self):
        import numpy as np

        rng = np.random.default_rng(3)
        valores = [1000.0]
        for shock in rng.normal(0, 0.02, 200):
            valores.append(valores[-1] * math.exp(shock))
        resultado = bt.evaluate_signal(serie(valores), horizon_days=7, lookback_days=30)
        assert resultado["samples"] > 50

    def test_contribuicoes_por_estado_somam_o_total(self):
        import numpy as np

        rng = np.random.default_rng(5)
        valores = [1000.0]
        for shock in rng.normal(0, 0.03, 200):
            valores.append(valores[-1] * math.exp(shock))
        resultado = bt.evaluate_signal(serie(valores))
        total = sum(
            stats.get("count", 0) for stats in resultado["by_state"].values()
        )
        assert total == resultado["samples"]

    def test_ruido_puro_nao_gera_correlacao_alta(self):
        # Passeio aleatório é imprevisível por construção. Se o backtest achasse
        # poder preditivo aqui, ele estaria vazando informação do futuro.
        import numpy as np

        rng = np.random.default_rng(11)
        valores = [1000.0]
        for shock in rng.normal(0, 0.02, 400):
            valores.append(valores[-1] * math.exp(shock))

        resultado = bt.evaluate_signal(serie(valores), horizon_days=7)
        assert resultado["correlation"] is not None
        assert abs(resultado["correlation"]) < 0.35, (
            f"correlação {resultado['correlation']:.2f} em ruído puro sugere "
            "vazamento de informação futura"
        )

    def test_serie_monotonica_nunca_vira_bearish(self):
        valores = [1000.0 * (1.01**i) for i in range(200)]
        resultado = bt.evaluate_signal(serie(valores), horizon_days=7)
        assert resultado["by_state"]["bearish"].get("count", 0) == 0

    def test_hit_rate_fica_entre_0_e_1(self):
        import numpy as np

        rng = np.random.default_rng(7)
        valores = [1000.0]
        for shock in rng.normal(0, 0.025, 250):
            valores.append(valores[-1] * math.exp(shock))
        resultado = bt.evaluate_signal(serie(valores))
        for stats in resultado["by_state"].values():
            if stats.get("count"):
                assert 0.0 <= stats["hit_rate"] <= 1.0

    def test_serie_vazia(self):
        resultado = bt.evaluate_signal([])
        assert resultado["samples"] == 0
        assert resultado["correlation"] is None

    def test_descarta_valores_invalidos(self):
        suja = serie([100, 0, -5, 110, 120]) + [(999.0, float("nan"))]
        # Não deve levantar.
        assert bt.evaluate_signal(suja)["samples"] >= 0


class TestVeredito:
    def test_amostra_pequena(self):
        veredito = bt._verdict({"opportunity": {"count": 2}}, 0.9, 0.0, 10)
        assert "pequena demais" in veredito

    def test_sem_correlacao_recomenda_tratar_como_descricao(self):
        veredito = bt._verdict(
            {"opportunity": {"count": 20}, "bearish": {"count": 20}}, 0.05, 0.0, 100
        )
        assert "Sem poder preditivo" in veredito
        assert "não como previsão" in veredito

    def test_correlacao_negativa_e_sinalizada_como_invertida(self):
        veredito = bt._verdict(
            {"opportunity": {"count": 20}, "bearish": {"count": 20}}, -0.4, 0.0, 100
        )
        assert "NEGATIVA" in veredito

    def test_correlacao_positiva_ainda_ressalva(self):
        veredito = bt._verdict(
            {"opportunity": {"count": 20}, "bearish": {"count": 20}}, 0.4, 0.0, 100
        )
        assert "indício, não validação" in veredito

    def test_estado_sempre_neutro_e_reportado(self):
        # Regressão do resultado real: "opportunity" nunca ocorreu em 349
        # observações de um ano — o limiar +2 era inatingível na prática.
        veredito = bt._verdict(
            {"opportunity": {"count": 0}, "bearish": {"count": 0}}, 0.5, 0.0, 100
        )
        assert "nunca saiu do estado neutro" in veredito


class TestFormatReport:
    def test_inclui_veredito_e_contagens(self):
        resultado = {
            "horizon_days": 7,
            "samples": 100,
            "baseline": -0.0125,
            "by_state": {
                "bearish": {
                    "count": 40,
                    "mean_forward_return": -0.012,
                    "median_forward_return": -0.007,
                    "hit_rate": 0.45,
                },
                "opportunity": {"count": 0},
            },
            "verdict": "Sem poder preditivo detectável.",
        }
        texto = bt.format_report(resultado)
        assert "Sem poder preditivo" in texto
        assert "nunca ocorreu" in texto
        assert "n=40" in texto
