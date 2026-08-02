"""Testes da agregação da carteira e do gráfico."""
from __future__ import annotations

import matplotlib.pyplot as plt
import pytest

from src import analytics


@pytest.fixture
def carteira():
    return {
        "bitcoin": {"quantity": 0.5, "currency": "usd"},
        "ethereum": {"quantity": 2.0, "currency": "usd"},
    }


@pytest.fixture
def cotacoes():
    return {
        "bitcoin": {"usd": 60000.0, "brl": 300000.0},
        "ethereum": {"usd": 3000.0, "brl": 15000.0},
    }


class TestCalculateMetrics:
    def test_valores_e_total(self, carteira, cotacoes):
        m = analytics.calculate_metrics(carteira, cotacoes, "usd")
        assert m["total_value"] == pytest.approx(36000.0)
        assert m["assets"]["bitcoin"]["value"] == pytest.approx(30000.0)

    def test_alocacoes_somam_um(self, carteira, cotacoes):
        m = analytics.calculate_metrics(carteira, cotacoes, "usd")
        assert sum(a["allocation"] for a in m["assets"].values()) == pytest.approx(1.0)

    def test_moeda_alternativa(self, carteira, cotacoes):
        m = analytics.calculate_metrics(carteira, cotacoes, "brl")
        assert m["total_value"] == pytest.approx(0.5 * 300000 + 2 * 15000)
        assert m["currency"] == "brl"

    def test_moeda_e_case_insensitive(self, carteira, cotacoes):
        assert analytics.calculate_metrics(carteira, cotacoes, "USD")["total_value"] == (
            analytics.calculate_metrics(carteira, cotacoes, "usd")["total_value"]
        )

    def test_quantidade_ausente_nao_levanta(self, cotacoes):
        # Regressão: a versão anterior usava data["quantity"] e explodia com
        # KeyError num JSON editado à mão.
        m = analytics.calculate_metrics({"bitcoin": {}}, cotacoes, "usd")
        assert m["assets"]["bitcoin"]["quantity"] == 0.0

    def test_posicao_none_nao_levanta(self, cotacoes):
        assert analytics.calculate_metrics({"bitcoin": None}, cotacoes, "usd")["total_value"] == 0.0

    def test_distingue_sem_cotacao_de_valor_zero(self, carteira):
        # Antes, os dois casos apareciam como 0,00 e o usuário não sabia se o
        # ID estava errado ou se o ativo realmente valia nada.
        m = analytics.calculate_metrics(carteira, {"bitcoin": {"usd": 60000.0}}, "usd")
        assert m["assets"]["bitcoin"]["has_price"] is True
        assert m["assets"]["ethereum"]["has_price"] is False
        assert m["missing_prices"] == ["ethereum"]

    def test_moeda_ausente_na_cotacao(self, carteira):
        m = analytics.calculate_metrics(carteira, {"bitcoin": {"usd": 1.0}}, "eur")
        assert m["missing_prices"] == ["bitcoin", "ethereum"]

    def test_carteira_vazia(self):
        m = analytics.calculate_metrics({}, {}, "usd")
        assert m["total_value"] == 0.0
        assert m["assets"] == {}

    def test_total_zero_nao_divide_por_zero(self, carteira):
        m = analytics.calculate_metrics(carteira, {}, "usd")
        assert all(a["allocation"] == 0.0 for a in m["assets"].values())

    def test_values_by_asset(self, carteira, cotacoes):
        valores = analytics.values_by_asset(analytics.calculate_metrics(carteira, cotacoes, "usd"))
        assert valores == {"bitcoin": 30000.0, "ethereum": 6000.0}


class TestFormatPortfolio:
    def test_contem_ativos_e_total(self, carteira, cotacoes):
        texto = analytics.format_portfolio(analytics.calculate_metrics(carteira, cotacoes, "usd"))
        assert "BITCOIN" in texto and "36,000.00" in texto

    def test_marca_ativo_sem_cotacao(self, carteira):
        texto = analytics.format_portfolio(
            analytics.calculate_metrics(carteira, {"bitcoin": {"usd": 1.0}}, "usd")
        )
        assert "[sem cotação]" in texto

    def test_carteira_vazia_nao_levanta(self):
        assert "0.00" in analytics.format_portfolio(analytics.calculate_metrics({}, {}, "usd"))


class TestPlot:
    def test_gera_figura(self, carteira, cotacoes):
        fig = analytics.plot_portfolio(analytics.calculate_metrics(carteira, cotacoes, "usd"))
        assert fig is not None
        plt.close(fig)

    def test_sem_alocacao_devolve_none(self):
        assert analytics.plot_portfolio(analytics.calculate_metrics({}, {}, "usd")) is None

    def test_valores_zerados_devolvem_none(self, carteira):
        assert analytics.plot_portfolio(analytics.calculate_metrics(carteira, {}, "usd")) is None

    def test_ativo_unico(self):
        m = analytics.calculate_metrics(
            {"bitcoin": {"quantity": 1.0, "currency": "usd"}}, {"bitcoin": {"usd": 100.0}}, "usd"
        )
        fig = analytics.plot_portfolio(m)
        assert fig is not None
        plt.close(fig)

    def test_usa_backend_sem_gui(self):
        # Streamlit roda em servidor: um backend interativo trava ou avisa.
        import matplotlib

        assert matplotlib.get_backend().lower() == "agg"
