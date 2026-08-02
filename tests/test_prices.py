"""Testes do cliente CoinGecko. Nenhum teste faz requisição real."""
from __future__ import annotations

import pytest
import requests

from config import settings
from src import prices


class FakeSession:
    """Dubla `requests.Session`, devolvendo respostas pré-programadas."""

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.chamadas.append({"url": url, "params": params, "timeout": timeout, "headers": headers})
        resultado = self.respostas.pop(0)
        if isinstance(resultado, Exception):
            raise resultado
        return resultado


@pytest.fixture
def sem_dormir(monkeypatch):
    """Evita que o backoff torne a suíte lenta."""
    dormidas = []
    monkeypatch.setattr(prices.time, "sleep", dormidas.append)
    return dormidas


class TestNormalizacaoDeEntrada:
    def test_lista_vira_csv(self, fake_response):
        sessao = FakeSession([fake_response(200, {"bitcoin": {"usd": 1}})])
        prices.get_prices(["bitcoin", "ethereum"], ["usd", "brl"], session=sessao)
        assert sessao.chamadas[0]["params"]["ids"] == "bitcoin,ethereum"
        assert sessao.chamadas[0]["params"]["vs_currencies"] == "usd,brl"

    def test_string_e_aceita(self, fake_response):
        sessao = FakeSession([fake_response(200, {"bitcoin": {"usd": 1}})])
        prices.get_prices("bitcoin", "usd", session=sessao)
        assert sessao.chamadas[0]["params"]["ids"] == "bitcoin"

    def test_duplicatas_e_vazios_sao_removidos(self, fake_response):
        sessao = FakeSession([fake_response(200, {"bitcoin": {"usd": 1}})])
        prices.get_prices(["BitCoin", "bitcoin", "", "  ", "ethereum"], "usd", session=sessao)
        assert sessao.chamadas[0]["params"]["ids"] == "bitcoin,ethereum"

    def test_lista_vazia_nao_faz_requisicao(self):
        sessao = FakeSession([])
        assert prices.get_prices([], "usd", session=sessao) == {}
        assert sessao.chamadas == []


class TestRespostas:
    def test_resposta_valida(self, fake_response):
        sessao = FakeSession(
            [fake_response(200, {"bitcoin": {"usd": 60000.0, "brl": 300000.0}})]
        )
        assert prices.get_prices(["bitcoin"], ["usd", "brl"], session=sessao) == {
            "bitcoin": {"usd": 60000.0, "brl": 300000.0}
        }

    def test_entradas_malformadas_sao_descartadas(self, fake_response):
        sessao = FakeSession(
            [
                fake_response(
                    200,
                    {
                        "bitcoin": {"usd": 60000.0},
                        "lixo": "nao_e_dict",
                        "vazio": {},
                        "com_texto": {"usd": "abc"},
                    },
                )
            ]
        )
        assert prices.get_prices(["bitcoin"], "usd", session=sessao) == {
            "bitcoin": {"usd": 60000.0}
        }

    def test_resposta_nao_dict_levanta(self, fake_response):
        sessao = FakeSession([fake_response(200, [1, 2, 3])])
        with pytest.raises(prices.PriceFetchError, match="inesperada"):
            prices.get_prices(["bitcoin"], "usd", session=sessao)

    def test_json_invalido_levanta(self, fake_response):
        sessao = FakeSession([fake_response(200, None)])
        with pytest.raises(prices.PriceFetchError, match="JSON inválido"):
            prices.get_prices(["bitcoin"], "usd", session=sessao)

    def test_id_inexistente_simplesmente_nao_aparece(self, fake_response):
        # Comportamento real da CoinGecko: ids inválidos são omitidos em
        # silêncio, sem erro. Foi assim que o alias "polygon" ficou quebrado
        # sem ninguém perceber.
        sessao = FakeSession([fake_response(200, {"bitcoin": {"usd": 1}})])
        resultado = prices.get_prices(["bitcoin", "polygon"], "usd", session=sessao)
        assert "polygon" not in resultado


class TestErros:
    def test_erro_de_rede_vira_price_fetch_error(self, sem_dormir):
        sessao = FakeSession([requests.ConnectionError("sem rede")] * 3)
        with pytest.raises(prices.PriceFetchError, match="erro de rede"):
            prices.get_prices(["bitcoin"], "usd", session=sessao, retries=3)

    def test_nao_propaga_excecao_crua_do_requests(self, sem_dormir):
        # Regressão: a versão anterior deixava raise_for_status() subir até o
        # Streamlit, derrubando a página inteira com um traceback.
        sessao = FakeSession([requests.Timeout("timeout")])
        with pytest.raises(prices.PriceFetchError):
            prices.get_prices(["bitcoin"], "usd", session=sessao, retries=1)

    def test_erro_4xx_nao_transitorio_levanta_na_hora(self, fake_response):
        sessao = FakeSession([fake_response(400, text="bad request")])
        with pytest.raises(prices.PriceFetchError, match="HTTP 400"):
            prices.get_prices(["bitcoin"], "usd", session=sessao, retries=3)
        assert len(sessao.chamadas) == 1  # não tentou de novo

    def test_429_e_reprocessado(self, fake_response, sem_dormir):
        sessao = FakeSession(
            [
                fake_response(429, text="rate limited"),
                fake_response(200, {"bitcoin": {"usd": 60000.0}}),
            ]
        )
        assert prices.get_prices(["bitcoin"], "usd", session=sessao, retries=3) == {
            "bitcoin": {"usd": 60000.0}
        }
        assert len(sessao.chamadas) == 2

    @pytest.mark.parametrize("status", [500, 502, 503, 504])
    def test_5xx_e_reprocessado(self, fake_response, sem_dormir, status):
        sessao = FakeSession(
            [fake_response(status), fake_response(200, {"bitcoin": {"usd": 1}})]
        )
        assert prices.get_prices(["bitcoin"], "usd", session=sessao, retries=2)

    def test_desiste_apos_esgotar_as_tentativas(self, fake_response, sem_dormir):
        sessao = FakeSession([fake_response(429)] * 3)
        with pytest.raises(prices.PriceFetchError, match="HTTP 429"):
            prices.get_prices(["bitcoin"], "usd", session=sessao, retries=3)
        assert len(sessao.chamadas) == 3

    def test_respeita_o_header_retry_after(self, fake_response, sem_dormir):
        sessao = FakeSession(
            [
                fake_response(429, headers={"Retry-After": "7"}),
                fake_response(200, {"bitcoin": {"usd": 1}}),
            ]
        )
        prices.get_prices(["bitcoin"], "usd", session=sessao, retries=2)
        assert sem_dormir == [7.0]

    def test_backoff_exponencial_sem_retry_after(self, fake_response, sem_dormir):
        sessao = FakeSession([fake_response(503)] * 3)
        with pytest.raises(prices.PriceFetchError):
            prices.get_prices(["bitcoin"], "usd", session=sessao, retries=3)
        assert sem_dormir == [1.0, 2.0]

    def test_retry_after_ilegivel_cai_no_backoff(self, fake_response, sem_dormir):
        sessao = FakeSession(
            [fake_response(429, headers={"Retry-After": "amanhã"}), fake_response(200, {})]
        )
        prices.get_prices(["bitcoin"], "usd", session=sessao, retries=2)
        assert sem_dormir == [1.0]


class TestChaveDeApi:
    def test_sem_chave_nao_envia_header(self, fake_response, monkeypatch):
        monkeypatch.setattr(settings, "COINGECKO_API_KEY", "")
        sessao = FakeSession([fake_response(200, {"bitcoin": {"usd": 1}})])
        prices.get_prices(["bitcoin"], "usd", session=sessao)
        assert "x-cg-demo-api-key" not in sessao.chamadas[0]["headers"]

    def test_com_chave_envia_header(self, fake_response, monkeypatch):
        monkeypatch.setattr(settings, "COINGECKO_API_KEY", "CG-teste")
        sessao = FakeSession([fake_response(200, {"bitcoin": {"usd": 1}})])
        prices.get_prices(["bitcoin"], "usd", session=sessao)
        assert sessao.chamadas[0]["headers"]["x-cg-demo-api-key"] == "CG-teste"
