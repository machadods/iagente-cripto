"""Testes da normalização de IDs CoinGecko."""
from __future__ import annotations

import pytest

from src import id_resolver as ir


class TestNormalizacao:
    @pytest.mark.parametrize(
        "entrada,esperado",
        [
            ("BITCOIN", "bitcoin"),
            ("  bitcoin  ", "bitcoin"),
            ("btc", "bitcoin"),
            ("BTC", "bitcoin"),
            ("eth", "ethereum"),
            ("etherum", "ethereum"),
            ("ethreum", "ethereum"),
            ("etherium", "ethereum"),
            ("avax", "avalanche-2"),
            ("sol", "solana"),
            ("ksm", "kusama"),
            ("doge", "dogecoin"),
        ],
    )
    def test_apelidos(self, entrada, esperado):
        assert ir.normalize_coingecko_id(entrada) == esperado

    def test_espacos_viram_hifen(self):
        assert ir.normalize_coingecko_id("the open network") == "the-open-network"

    def test_underscore_vira_hifen(self):
        assert ir.normalize_coingecko_id("matic_network") == "matic-network"

    def test_hifens_repetidos_sao_colapsados(self):
        assert ir.normalize_coingecko_id("avalanche---2") == "avalanche-2"

    def test_hifens_nas_pontas_sao_removidos(self):
        assert ir.normalize_coingecko_id("-bitcoin-") == "bitcoin"

    def test_id_desconhecido_passa_direto(self):
        assert ir.normalize_coingecko_id("token-novo-2027") == "token-novo-2027"

    @pytest.mark.parametrize("entrada", ["", "   ", None, "---"])
    def test_entrada_vazia(self, entrada):
        assert ir.normalize_coingecko_id(entrada) == ""


class TestPolygon:
    def test_matic_aponta_para_o_id_correto(self):
        # Regressão: o mapa antigo tinha "matic" -> "polygon", e "polygon" não é
        # um ID CoinGecko válido. A API omite IDs inválidos em silêncio, então o
        # ativo simplesmente aparecia sem preço, sem nenhum erro.
        assert ir.normalize_coingecko_id("matic") == "matic-network"

    def test_polygon_tambem_e_corrigido(self):
        assert ir.normalize_coingecko_id("polygon") == "matic-network"

    def test_pol_e_o_token_novo(self):
        assert ir.normalize_coingecko_id("pol") == "polygon-ecosystem-token"

    def test_nenhum_alias_aponta_para_polygon_cru(self):
        assert "polygon" not in ir.known_aliases().values()


class TestValidacaoDeFormato:
    @pytest.mark.parametrize(
        "candidato", ["bitcoin", "avalanche-2", "matic-network", "the-open-network", "pepe"]
    )
    def test_ids_validos(self, candidato):
        assert ir.looks_like_valid_id(candidato) is True

    @pytest.mark.parametrize(
        "candidato", ["BTC/USD", "bitcoin!", "bit coin", "", "  ", None, "-bitcoin", "bitcoin-"]
    )
    def test_ids_invalidos(self, candidato):
        assert ir.looks_like_valid_id(candidato) is False

    def test_normalizacao_produz_id_de_formato_valido(self):
        for entrada in ("BTC", "  Ethereum ", "the open network", "AVAX"):
            assert ir.looks_like_valid_id(ir.normalize_coingecko_id(entrada))


class TestMapaDeApelidos:
    def test_known_aliases_e_uma_copia(self):
        copia = ir.known_aliases()
        copia["btc"] = "sabotado"
        assert ir.normalize_coingecko_id("btc") == "bitcoin"

    def test_todos_os_destinos_tem_formato_valido(self):
        for apelido, destino in ir.known_aliases().items():
            assert ir.looks_like_valid_id(destino), f"{apelido} -> {destino}"

    def test_nenhum_apelido_aponta_para_si_mesmo_de_forma_circular(self):
        aliases = ir.known_aliases()
        for apelido, destino in aliases.items():
            # Um destino que também é chave criaria resolução em duas etapas,
            # e normalize_coingecko_id só resolve uma.
            assert destino not in aliases or destino == aliases[destino]
