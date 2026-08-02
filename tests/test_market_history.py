"""Testes da série histórica de preços. Nenhum teste faz requisição real."""
from __future__ import annotations

import pytest
import requests

from src import market_history as mh


class FakeSession:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.chamadas.append({"url": url, "params": params, "timeout": timeout})
        resultado = self.respostas.pop(0)
        if isinstance(resultado, Exception):
            raise resultado
        return resultado


def chart(pontos):
    """Payload no formato da CoinGecko: timestamps em MILISSEGUNDOS."""
    return {"prices": [[t * 1000, p] for t, p in pontos]}


@pytest.fixture
def sem_dormir(monkeypatch):
    dormidas = []
    monkeypatch.setattr(mh.time, "sleep", dormidas.append)
    return dormidas


class TestParse:
    def test_converte_milissegundos_para_segundos(self, fake_response):
        sessao = FakeSession([fake_response(200, chart([(1700000000, 42000.0)]))])
        série = mh.fetch_market_chart("bitcoin", session=sessao)
        assert série == [(1700000000.0, 42000.0)]

    def test_ordena_por_tempo(self, fake_response):
        payload = chart([(300, 3.0), (100, 1.0), (200, 2.0)])
        sessao = FakeSession([fake_response(200, payload)])
        assert [t for t, _ in mh.fetch_market_chart("x", session=sessao)] == [100, 200, 300]

    def test_descarta_entradas_invalidas(self, fake_response):
        payload = {
            "prices": [
                [1000000, 10.0],
                ["lixo", "abc"],
                [2000000],          # curto demais
                [3000000, -5.0],    # preço negativo
                [4000000, 20.0],
            ]
        }
        sessao = FakeSession([fake_response(200, payload)])
        assert [p for _, p in mh.fetch_market_chart("x", session=sessao)] == [10.0, 20.0]

    def test_payload_sem_prices(self, fake_response):
        sessao = FakeSession([fake_response(200, {"market_caps": []})])
        with pytest.raises(mh.MarketHistoryError, match="sem a chave"):
            mh.fetch_market_chart("x", session=sessao)

    def test_payload_nao_dict(self, fake_response):
        sessao = FakeSession([fake_response(200, [1, 2, 3])])
        with pytest.raises(mh.MarketHistoryError, match="inesperada"):
            mh.fetch_market_chart("x", session=sessao)

    def test_id_vazio_nao_faz_requisicao(self):
        sessao = FakeSession([])
        assert mh.fetch_market_chart("", session=sessao) == []
        assert sessao.chamadas == []

    def test_parametros_enviados(self, fake_response):
        sessao = FakeSession([fake_response(200, chart([(1, 1.0)]))])
        mh.fetch_market_chart("bitcoin", vs_currency="BRL", days=90, session=sessao)
        params = sessao.chamadas[0]["params"]
        assert params == {"vs_currency": "brl", "days": "90"}
        # `interval` é rejeitado no plano gratuito, então não deve ser enviado.
        assert "interval" not in params


class TestErros:
    def test_404_devolve_vazio(self, fake_response):
        # ID inexistente não é motivo para derrubar a análise inteira.
        sessao = FakeSession([fake_response(404, text="not found")])
        assert mh.fetch_market_chart("moeda-inexistente", session=sessao) == []

    def test_429_e_reprocessado(self, fake_response, sem_dormir):
        sessao = FakeSession(
            [fake_response(429), fake_response(200, chart([(1, 1.0)]))]
        )
        assert mh.fetch_market_chart("x", session=sessao, retries=2)
        assert len(sessao.chamadas) == 2

    def test_erro_de_rede_vira_market_history_error(self, sem_dormir):
        sessao = FakeSession([requests.ConnectionError("sem rede")])
        with pytest.raises(mh.MarketHistoryError, match="erro de rede"):
            mh.fetch_market_chart("x", session=sessao, retries=1)

    def test_400_levanta(self, fake_response):
        sessao = FakeSession([fake_response(400)])
        with pytest.raises(mh.MarketHistoryError, match="HTTP 400"):
            mh.fetch_market_chart("x", session=sessao, retries=1)


class TestGetPriceHistory:
    def test_usa_cache_na_segunda_chamada(self, fake_response):
        sessao = FakeSession([fake_response(200, chart([(1000, 10.0), (2000, 11.0)]))])
        primeira = mh.get_price_history(["bitcoin"], days=30, session=sessao)
        segunda = mh.get_price_history(["bitcoin"], days=30, session=sessao)
        assert primeira == segunda
        assert len(sessao.chamadas) == 1  # a segunda veio do cache

    def test_ativo_que_falha_nao_derruba_os_outros(self, fake_response, sem_dormir, monkeypatch):
        from config import settings as cfg

        monkeypatch.setattr(cfg, "COINGECKO_RETRIES", 2)
        sessao = FakeSession(
            [
                fake_response(200, chart([(1000, 10.0)])),
                # O ativo quebrado esgota as tentativas antes de desistir.
                requests.ConnectionError("sem rede"),
                requests.ConnectionError("sem rede"),
            ]
        )
        resultado = mh.get_price_history(["bitcoin", "quebrado"], days=30, session=sessao)
        assert "bitcoin" in resultado
        assert "quebrado" not in resultado

    def test_ids_vazios(self):
        assert mh.get_price_history([], days=30) == {}


class TestPortfolioValueSeries:
    @staticmethod
    def _hist():
        return {
            "bitcoin": [(1000.0, 100.0), (2000.0, 110.0), (3000.0, 120.0)],
            "solana": [(1000.0, 10.0), (2000.0, 11.0), (3000.0, 9.0)],
        }

    def test_soma_quantidade_vezes_preco(self):
        carteira = {
            "bitcoin": {"quantity": 2.0},
            "solana": {"quantity": 10.0},
        }
        série = mh.portfolio_value_series(carteira, self._hist())
        assert série[0] == (1000.0, 2 * 100.0 + 10 * 10.0)
        assert série[-1] == (3000.0, 2 * 120.0 + 10 * 9.0)

    def test_ignora_ativo_sem_historico(self):
        carteira = {"bitcoin": {"quantity": 1.0}, "sem_dados": {"quantity": 5.0}}
        série = mh.portfolio_value_series(carteira, self._hist())
        assert série[0][1] == 100.0

    def test_ignora_quantidade_zero(self):
        carteira = {"bitcoin": {"quantity": 0.0}, "solana": {"quantity": 3.0}}
        série = mh.portfolio_value_series(carteira, self._hist())
        assert série[0][1] == 30.0

    def test_carteira_vazia(self):
        assert mh.portfolio_value_series({}, self._hist()) == []

    def test_serie_comeca_quando_todos_tem_preco(self):
        # Se um ativo só tem dado a partir de t=2000, somar antes disso produziria
        # uma subida artificial no começo da série.
        historico = {
            "antigo": [(1000.0, 10.0), (2000.0, 10.0), (3000.0, 10.0)],
            "novo": [(2000.0, 5.0), (3000.0, 5.0)],
        }
        carteira = {"antigo": {"quantity": 1.0}, "novo": {"quantity": 1.0}}
        série = mh.portfolio_value_series(carteira, historico)
        assert série[0][0] == 2000.0
        assert all(valor == 15.0 for _, valor in série)

    def test_locf_preenche_lacuna(self):
        historico = {
            "a": [(1000.0, 10.0), (3000.0, 20.0)],
            "b": [(1000.0, 1.0), (2000.0, 2.0), (3000.0, 3.0)],
        }
        carteira = {"a": {"quantity": 1.0}, "b": {"quantity": 1.0}}
        série = dict(mh.portfolio_value_series(carteira, historico))
        # Em t=2000, "a" não tem ponto novo: usa o último conhecido (10).
        assert série[2000.0] == 12.0


class TestAssetValueSeries:
    def test_multiplica_pela_quantidade(self):
        historico = {"bitcoin": [(1000.0, 100.0), (2000.0, 110.0)]}
        carteira = {"bitcoin": {"quantity": 3.0}}
        assert mh.asset_value_series(carteira, historico) == {
            "bitcoin": [(1000.0, 300.0), (2000.0, 330.0)]
        }

    def test_ignora_sem_historico_ou_quantidade(self):
        historico = {"bitcoin": [(1000.0, 100.0)]}
        carteira = {"bitcoin": {"quantity": 0.0}, "outro": {"quantity": 5.0}}
        assert mh.asset_value_series(carteira, historico) == {}

    def test_alimenta_a_matriz_de_covariancia(self):
        from src import metrics_quant as mq

        historico = {
            "a": [(float(i * 86400), 100.0 * (1.01**i)) for i in range(30)],
            "b": [(float(i * 86400), 50.0 * (0.99**i)) for i in range(30)],
        }
        carteira = {"a": {"quantity": 2.0}, "b": {"quantity": 4.0}}
        séries = mh.asset_value_series(carteira, historico)
        nomes, cov = mq.covariance_matrix_from_history(séries)
        assert nomes == ["a", "b"]
        assert cov is not None and cov.shape == (2, 2)
