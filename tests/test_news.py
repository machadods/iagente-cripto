"""Testes do coletor de notícias RSS."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
import requests

from src import news

RSS_VALIDO = """<?xml version="1.0"?>
<rss version="2.0"><channel>
  <item><title>Bitcoin sobe 5% no dia</title></item>
  <item><title>ETF de Ethereum aprovado</title></item>
  <item><title>Solana bate recorde de TPS</title></item>
</channel></rss>"""


class FakeSession:
    def __init__(self, resultado):
        self.resultado = resultado
        self.chamadas = []

    def get(self, url, timeout=None, headers=None):
        self.chamadas.append({"url": url, "timeout": timeout, "headers": headers})
        if isinstance(self.resultado, Exception):
            raise self.resultado
        return self.resultado


class RespostaRSS:
    def __init__(self, texto=RSS_VALIDO, status_code=200):
        self.status_code = status_code
        self.content = texto.encode("utf-8")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class TestTermoDeBusca:
    def test_id_com_sufixo_numerico_vira_nome_legivel(self):
        # Buscar "avalanche-2" no Google News não retorna notícia de mercado.
        assert news.search_term("avalanche-2") == "Avalanche AVAX"

    def test_matic_network(self):
        assert news.search_term("matic-network") == "Polygon MATIC"

    def test_id_desconhecido_troca_hifen_por_espaco(self):
        assert news.search_term("meu-token-novo") == "meu token novo"

    def test_id_simples(self):
        assert news.search_term("bitcoin") == "bitcoin"

    def test_vazio(self):
        assert news.search_term("") == ""
        assert news.search_term(None) == ""


class TestUrl:
    def test_query_e_escapada(self):
        # Regressão: o termo ia cru na URL, e espaços quebravam a busca.
        url = news.build_feed_url("Avalanche AVAX")
        assert " " not in url
        assert parse_qs(urlparse(url).query)["q"] == ["Avalanche AVAX"]

    def test_caracteres_especiais(self):
        url = news.build_feed_url("bitcoin & ethereum")
        assert parse_qs(urlparse(url).query)["q"] == ["bitcoin & ethereum"]

    def test_inclui_idioma_e_pais(self):
        params = parse_qs(urlparse(news.build_feed_url("bitcoin")).query)
        assert params["hl"] == ["pt-BR"]
        assert params["gl"] == ["BR"]


class TestColeta:
    def test_manchetes(self):
        sessao = FakeSession(RespostaRSS())
        assert news.get_news_headlines("bitcoin", limit=3, session=sessao) == [
            "Bitcoin sobe 5% no dia",
            "ETF de Ethereum aprovado",
            "Solana bate recorde de TPS",
        ]

    def test_respeita_o_limite(self):
        sessao = FakeSession(RespostaRSS())
        assert len(news.get_news_headlines("bitcoin", limit=2, session=sessao)) == 2

    def test_limite_zero(self):
        sessao = FakeSession(RespostaRSS())
        assert news.get_news_headlines("bitcoin", limit=0, session=sessao) == []

    def test_deduplica(self):
        rss = """<?xml version="1.0"?><rss version="2.0"><channel>
        <item><title>Mesma manchete</title></item>
        <item><title>Mesma manchete</title></item>
        </channel></rss>"""
        sessao = FakeSession(RespostaRSS(rss))
        assert news.get_news_headlines("bitcoin", limit=5, session=sessao) == ["Mesma manchete"]

    def test_feed_vazio(self):
        rss = '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
        assert news.get_news_headlines("bitcoin", session=FakeSession(RespostaRSS(rss))) == []

    def test_xml_invalido_nao_levanta(self):
        assert news.get_news_headlines("bitcoin", session=FakeSession(RespostaRSS("nada disso"))) == []

    def test_termo_vazio_nao_faz_requisicao(self):
        sessao = FakeSession(RespostaRSS())
        assert news.get_news_headlines("", session=sessao) == []
        assert sessao.chamadas == []


class TestResiliencia:
    def test_timeout_e_passado_para_o_requests(self):
        # Regressão: feedparser.parse(url) baixava sozinho, sem timeout, e a
        # aba de notícias travava o app quando o Google demorava.
        sessao = FakeSession(RespostaRSS())
        news.get_news_headlines("bitcoin", timeout=3.0, session=sessao)
        assert sessao.chamadas[0]["timeout"] == 3.0

    @pytest.mark.parametrize(
        "erro",
        [requests.Timeout("lento"), requests.ConnectionError("sem rede"), requests.HTTPError("500")],
    )
    def test_falha_de_rede_devolve_lista_vazia(self, erro):
        # Notícia é um extra: nunca pode derrubar a página.
        assert news.get_news_headlines("bitcoin", session=FakeSession(erro)) == []

    def test_status_de_erro_devolve_lista_vazia(self):
        assert news.get_news_headlines("bitcoin", session=FakeSession(RespostaRSS(status_code=503))) == []

    def test_envia_user_agent(self):
        sessao = FakeSession(RespostaRSS())
        news.get_news_headlines("bitcoin", session=sessao)
        assert "IACrypto" in sessao.chamadas[0]["headers"]["User-Agent"]
