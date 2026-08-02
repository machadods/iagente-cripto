"""Testes da comparação com benchmark."""
from __future__ import annotations

import pytest

from src import benchmark as bm

DAY = 86400.0


def serie(valores, inicio=0):
    return [((inicio + i) * DAY, float(v)) for i, v in enumerate(valores)]


class TestNormalize:
    def test_comeca_na_base(self):
        assert bm.normalize(serie([50, 55, 60]))[0][1] == pytest.approx(100.0)

    def test_preserva_os_retornos(self):
        # +10% e depois +20% continuam sendo +10% e +20%.
        normalizada = bm.normalize(serie([50, 55, 66]))
        assert normalizada[1][1] == pytest.approx(110.0)
        assert normalizada[2][1] == pytest.approx(132.0)

    def test_descarta_valores_nao_positivos(self):
        assert len(bm.normalize(serie([100, 0, 110, -5]))) == 2

    def test_serie_vazia(self):
        assert bm.normalize([]) == []

    def test_ordena_por_tempo(self):
        bagunçada = [(2 * DAY, 120.0), (0.0, 100.0), (DAY, 110.0)]
        assert [t for t, _ in bm.normalize(bagunçada)] == [0.0, DAY, 2 * DAY]


class TestAlign:
    def test_recorta_para_a_janela_comum(self):
        # Sem isso, a série mais longa pareceria render mais só por ter mais
        # tempo de estrada.
        alinhadas = bm.align(
            {"longa": serie([1, 2, 3, 4, 5]), "curta": serie([10, 20, 30], inicio=2)}
        )
        assert [t for t, _ in alinhadas["longa"]] == [2 * DAY, 3 * DAY, 4 * DAY]
        assert len(alinhadas["curta"]) == 3

    def test_sem_sobreposicao_devolve_vazio(self):
        assert bm.align({"a": serie([1, 2]), "b": serie([1, 2], inicio=50)}) == {}

    def test_ignora_series_vazias(self):
        assert list(bm.align({"a": serie([1, 2, 3]), "b": []})) == ["a"]

    def test_entrada_vazia(self):
        assert bm.align({}) == {}


class TestBuyAndHold:
    def test_valor_acompanha_o_preco(self):
        historico = {"bitcoin": serie([100, 200, 50])}
        resultado = bm.buy_and_hold_series(historico, initial_usd=100.0)
        assert resultado[0][1] == pytest.approx(100.0)
        assert resultado[1][1] == pytest.approx(200.0)  # preço dobrou
        assert resultado[2][1] == pytest.approx(50.0)

    def test_ativo_ausente(self):
        assert bm.buy_and_hold_series({}, "bitcoin") == []

    def test_serie_curta(self):
        assert bm.buy_and_hold_series({"bitcoin": serie([100])}) == []


class TestEqualWeight:
    def test_divide_o_capital_igualmente(self):
        historico = {"a": serie([10, 10, 10]), "b": serie([100, 100, 100])}
        cesta = bm.equal_weight_series(historico, initial_usd=100.0)
        assert cesta[0][1] == pytest.approx(100.0)
        assert cesta[-1][1] == pytest.approx(100.0)

    def test_captura_o_desempenho_medio(self):
        # "a" dobra, "b" fica parado -> cesta 50/50 sobe 50%.
        historico = {"a": serie([10, 20]), "b": serie([100, 100])}
        cesta = bm.equal_weight_series(historico, initial_usd=100.0)
        assert cesta[-1][1] == pytest.approx(150.0)

    def test_nao_rebalanceia(self):
        # Os pesos derivam com o tempo, como aconteceria sem intervenção.
        historico = {"a": serie([10, 40, 40]), "b": serie([10, 10, 10])}
        cesta = bm.equal_weight_series(historico, initial_usd=100.0)
        # 50 vira 200 e 50 fica em 50 -> 250. Se rebalanceasse, seria diferente.
        assert cesta[1][1] == pytest.approx(250.0)

    def test_sem_ativos(self):
        assert bm.equal_weight_series({}) == []

    def test_seleciona_ativos_informados(self):
        historico = {"a": serie([10, 20]), "b": serie([100, 100]), "c": serie([5, 5])}
        cesta = bm.equal_weight_series(historico, assets=["a", "b"], initial_usd=100.0)
        assert cesta[-1][1] == pytest.approx(150.0)


class TestCompare:
    @staticmethod
    def _historico():
        return {
            "bitcoin": serie([100, 110, 120, 130]),
            "solana": serie([10, 9, 8, 7]),
        }

    def test_inclui_as_tres_series(self):
        carteira = serie([1000, 1050, 1100, 1150])
        resultado = bm.compare(carteira, self._historico())
        assert set(resultado["series"]) == {"Carteira", "Bitcoin (buy & hold)", "Cesta igual"}

    def test_series_partem_da_mesma_base(self):
        resultado = bm.compare(serie([1000, 1100]), self._historico())
        for series in resultado["series"].values():
            assert series[0][1] == pytest.approx(100.0)

    def test_excesso_positivo_quando_a_carteira_bate(self):
        # Carteira +50%, Bitcoin +30%.
        carteira = serie([1000, 1100, 1300, 1500])
        resultado = bm.compare(carteira, self._historico())
        assert resultado["excess"]["Bitcoin (buy & hold)"] > 0

    def test_excesso_negativo_quando_a_carteira_perde(self):
        carteira = serie([1000, 900, 800, 700])
        resultado = bm.compare(carteira, self._historico())
        assert resultado["excess"]["Bitcoin (buy & hold)"] < 0

    def test_cesta_isola_selecao_de_alocacao(self):
        # Carteira 100% em solana (que cai) contra a cesta 50/50 que segura.
        carteira = serie([1000, 900, 800, 700])
        resultado = bm.compare(carteira, self._historico())
        assert resultado["excess"]["Cesta igual"] < 0

    def test_estatisticas_por_referencia(self):
        resultado = bm.compare(serie([1000, 1100]), self._historico())
        for stats in resultado["stats"].values():
            assert "total_return_pct" in stats
            assert "max_drawdown" in stats

    def test_sem_bitcoin_no_historico(self):
        historico = {"solana": serie([10, 11]), "kusama": serie([5, 6])}
        resultado = bm.compare(serie([100, 110]), historico)
        assert "Bitcoin (buy & hold)" not in resultado["series"]
        assert "Cesta igual" in resultado["series"]

    def test_ativo_unico_nao_gera_cesta(self):
        resultado = bm.compare(serie([100, 110]), {"bitcoin": serie([1, 2])})
        assert "Cesta igual" not in resultado["series"]

    def test_carteira_vazia(self):
        resultado = bm.compare([], self._historico())
        assert resultado["series"] == {}
        assert resultado["excess"] == {}


class TestVerdict:
    def test_menciona_as_referencias(self):
        resultado = bm.compare(serie([1000, 1100, 1300, 1500]), TestCompare._historico())
        frase = bm.verdict(resultado)
        assert "Bitcoin" in frase
        assert "p.p." in frase

    def test_distingue_acima_de_abaixo(self):
        acima = bm.verdict(bm.compare(serie([1000, 1500, 2000, 2500]), TestCompare._historico()))
        abaixo = bm.verdict(bm.compare(serie([1000, 900, 800, 700]), TestCompare._historico()))
        assert "acima" in acima
        assert "abaixo" in abaixo

    def test_sem_referencia(self):
        assert "Sem referência" in bm.verdict({"series": {}, "stats": {}, "excess": {}})

    def test_inclui_o_horizonte(self):
        frase = bm.verdict(bm.compare(serie([1000, 1100, 1300, 1500]), TestCompare._historico()))
        assert "dias" in frase

    def test_nao_faz_projecao(self):
        # O texto descreve o passado observado. Nada de "deve", "tende", "vai".
        frase = bm.verdict(bm.compare(serie([1000, 1500, 2000, 2500]), TestCompare._historico()))
        for palavra in ("deve", "tende", "vai ", "previs", "recomend"):
            assert palavra not in frase.lower()
