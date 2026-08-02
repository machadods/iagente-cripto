"""Teste de fumaça do app Streamlit.

Executa `streamlit_app.py` de ponta a ponta com o `AppTest` oficial, sem tocar
a rede e sem tocar a pasta `data/` real. Cobre a classe de bug que os testes
unitários não pegam: exceção não tratada durante o render, que no Streamlit
aparece como página vermelha.
"""
from __future__ import annotations

import json

import pytest

from config import settings
from src import market_history as market_history_module
from src import prices as prices_module

AppTest = pytest.importorskip(
    "streamlit.testing.v1", reason="streamlit não instalado"
).AppTest

APP = str(settings.ROOT_DIR / "streamlit_app.py")

COTACOES = {
    "bitcoin": {"usd": 60000.0, "brl": 300000.0},
    "ethereum": {"usd": 3000.0, "brl": 15000.0},
    "avalanche-2": {"usd": 8.33, "brl": 43.03},
}


def _historico_falso(ids, **kwargs):
    """Um ano de dados diários sintéticos, para o app não sair à rede.

    O app busca `/market_chart` por ativo; sem este mock, cada teste de fumaça
    faria 5 chamadas HTTP reais e a suíte passaria de minutos.
    """
    return {
        coin: [(float(i * 86400), 100.0 * (1.0 + 0.01 * ((i % 7) - 3))) for i in range(120)]
        for coin in ids
    }


@pytest.fixture(autouse=True)
def sem_historico_de_rede(monkeypatch):
    """Autouse: nenhum teste deste módulo pode buscar /market_chart de verdade.

    `streamlit_app` faz `from src.market_history import get_price_history`, e o
    AppTest reimporta o script a cada execução — então trocar o atributo no
    módulo de origem antes do run já é suficiente.
    """
    monkeypatch.setattr(market_history_module, "get_price_history", _historico_falso)


@pytest.fixture
def sem_rede(monkeypatch):
    """Bloqueia o restante da saída de rede do app."""
    monkeypatch.setattr(prices_module, "get_prices", lambda *a, **k: COTACOES)
    monkeypatch.setattr("src.news.get_news_headlines", lambda *a, **k: ["Manchete de teste"])
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")


@pytest.fixture
def com_carteira(isolated_data_dir):
    (isolated_data_dir / "portfolio.json").write_text(
        json.dumps(
            {
                "bitcoin": {"quantity": 0.015, "currency": "brl", "entry_price_usd": 40000.0},
                "ethereum": {"quantity": 0.0666, "currency": "brl"},
                "avalanche-2": {"quantity": 3.5975, "currency": "brl"},
            }
        ),
        encoding="utf-8",
    )
    return isolated_data_dir


def run(timeout=60):
    app = AppTest.from_file(APP, default_timeout=timeout)
    app.run()
    return app


class TestRender:
    def test_sobe_com_carteira_populada(self, sem_rede, com_carteira):
        app = run()
        assert not app.exception, [str(e) for e in app.exception]

    def test_sobe_com_carteira_vazia(self, sem_rede, isolated_data_dir):
        # Divisão por zero em alocação/entropia é o risco óbvio aqui.
        app = run()
        assert not app.exception, [str(e) for e in app.exception]

    def test_sobe_com_portfolio_json_corrompido(self, sem_rede, isolated_data_dir):
        (isolated_data_dir / "portfolio.json").write_text("{ não é json", encoding="utf-8")
        app = run()
        assert not app.exception, [str(e) for e in app.exception]

    def test_sobe_sem_a_pasta_data(self, sem_rede, tmp_path, monkeypatch):
        monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "inexistente")
        app = run()
        assert not app.exception, [str(e) for e in app.exception]

    def test_renderiza_as_abas(self, sem_rede, com_carteira):
        app = run()
        rotulos = [t.label for t in app.tabs]
        # A aba "Sinal" (ex-"Oportunidades") saiu: o backtest walk-forward
        # mediu o score como anti-preditivo. Entraram Transacoes e Comparacao.
        assert rotulos == [
            "Carteira", "Transações", "Risco", "Comparação", "Notícias", "Chat"
        ]
        assert "Sinal" not in rotulos
        assert "Oportunidades" not in rotulos

    def test_titulo(self, sem_rede, com_carteira):
        assert "IACrypto" in run().title[0].value


class TestFalhaDeRede:
    def test_api_fora_do_ar_nao_derruba_o_app(self, monkeypatch, com_carteira):
        # Regressão principal: raise_for_status() subia até o Streamlit e a
        # página inteira virava traceback.
        def explode(*args, **kwargs):
            raise prices_module.PriceFetchError("CoinGecko fora do ar")

        monkeypatch.setattr(prices_module, "get_prices", explode)
        monkeypatch.setattr("src.news.get_news_headlines", lambda *a, **k: [])
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

        app = run()
        assert not app.exception, [str(e) for e in app.exception]
        assert any("Não foi possível obter cotações" in e.value for e in app.error)

    def test_rss_fora_do_ar_nao_derruba_o_app(self, monkeypatch, com_carteira):
        monkeypatch.setattr(prices_module, "get_prices", lambda *a, **k: COTACOES)
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

        def explode(*args, **kwargs):
            raise RuntimeError("google fora do ar")

        monkeypatch.setattr("src.news.get_news_headlines", explode)
        app = run()
        assert not app.exception, [str(e) for e in app.exception]


class TestIntegridadeDosDados:
    def test_avisa_quando_falta_cotacao(self, monkeypatch, com_carteira):
        # ID inexistente é omitido em silêncio pela CoinGecko; o app tem de dizer.
        monkeypatch.setattr(
            prices_module, "get_prices", lambda *a, **k: {"bitcoin": {"usd": 60000.0, "brl": 1.0}}
        )
        monkeypatch.setattr("src.news.get_news_headlines", lambda *a, **k: [])
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

        app = run()
        # Virou alerta de severidade crítica (antes era um st.warning solto).
        assert any("Sem cotação para" in e.value for e in app.error)

    def test_grava_o_historico_ao_rodar(self, sem_rede, com_carteira):
        run()
        assert (com_carteira / "history.csv").exists()
        assert (com_carteira / "asset_history.csv").exists()

    def test_moedas_disponiveis_nao_dependem_da_carteira(self, sem_rede, isolated_data_dir):
        # Regressão: as opções vinham das moedas já cadastradas, então numa
        # carteira vazia só existia "usd" e era impossível cadastrar em BRL.
        app = run()
        # format_func=str.upper faz o AppTest reportar os rótulos em maiúsculas.
        todas = {str(o).lower() for box in app.selectbox for o in box.options}
        assert {"usd", "brl", "eur"} <= todas

    def test_chat_offline_nao_chama_rede(self, sem_rede, com_carteira):
        app = run()
        assert not app.exception
