"""Testes de carga, gravação e normalização da carteira."""
from __future__ import annotations

import json

import pytest

from src import portfolio as pf


class TestNormalizacao:
    def test_tipos_sao_convertidos(self):
        position = pf.normalize_position({"quantity": "1.5", "currency": "BRL"})
        assert position["quantity"] == 1.5
        assert position["currency"] == "brl"

    def test_quantidade_negativa_vira_zero(self):
        assert pf.normalize_position({"quantity": -5})["quantity"] == 0.0

    def test_quantidade_invalida_vira_zero(self):
        assert pf.normalize_position({"quantity": "abc"})["quantity"] == 0.0
        assert pf.normalize_position({"quantity": None})["quantity"] == 0.0

    def test_nan_e_infinito_nao_passam(self):
        # Um NaN vindo de JSON editado à mão contaminaria todas as métricas.
        assert pf.normalize_position({"quantity": float("nan")})["quantity"] == 0.0
        assert pf.normalize_position({"quantity": float("inf")})["quantity"] == 0.0

    def test_moeda_ausente_usa_a_base(self):
        assert pf.normalize_position({})["currency"] == "usd"

    def test_entry_price_zero_ou_negativo_e_omitido(self):
        assert "entry_price_usd" not in pf.normalize_position({"entry_price_usd": 0})
        assert "entry_price_usd" not in pf.normalize_position({"entry_price_usd": -10})

    def test_entry_price_positivo_e_mantido(self):
        assert pf.normalize_position({"entry_price_usd": "42000"})["entry_price_usd"] == 42000.0

    def test_simbolos_sao_normalizados(self):
        carteira = pf.normalize_portfolio({"  BitCoin  ": {"quantity": 1}})
        assert list(carteira) == ["bitcoin"]

    def test_entrada_nao_dict_vira_vazio(self):
        assert pf.normalize_portfolio("lixo") == {}
        assert pf.normalize_portfolio(None) == {}


class TestPersistencia:
    def test_roundtrip(self, isolated_data_dir):
        original = {"bitcoin": {"quantity": 0.5, "currency": "usd", "entry_price_usd": 30000.0}}
        pf.save_portfolio(original)
        assert pf.load_portfolio() == original

    def test_cria_a_pasta_de_dados_se_nao_existir(self, tmp_path, monkeypatch):
        # Regressão: em clone limpo, o primeiro cadastro quebrava com
        # FileNotFoundError porque save_portfolio não criava data/.
        from config import settings

        destino = tmp_path / "nao_existe" / "ainda"
        monkeypatch.setattr(settings, "DATA_DIR", destino)
        pf.save_portfolio({"bitcoin": {"quantity": 1.0, "currency": "usd"}})
        assert (destino / "portfolio.json").exists()

    def test_arquivo_ausente_devolve_vazio(self):
        assert pf.load_portfolio() == {}

    def test_json_corrompido_nao_derruba_o_app(self, isolated_data_dir):
        (isolated_data_dir / "portfolio.json").write_text("{ isso não é json", encoding="utf-8")
        assert pf.load_portfolio() == {}

    def test_json_valido_mas_do_tipo_errado(self, isolated_data_dir):
        (isolated_data_dir / "portfolio.json").write_text("[1, 2, 3]", encoding="utf-8")
        assert pf.load_portfolio() == {}

    def test_escrita_e_atomica_nao_deixa_temporarios(self, isolated_data_dir):
        pf.save_portfolio({"bitcoin": {"quantity": 1.0, "currency": "usd"}})
        assert list(isolated_data_dir.glob("*.tmp")) == []

    def test_grava_utf8(self, isolated_data_dir):
        pf.save_portfolio({"ção": {"quantity": 1.0, "currency": "brl"}})
        conteudo = (isolated_data_dir / "portfolio.json").read_text(encoding="utf-8")
        assert "ção" in conteudo

    def test_caminho_explicito(self, tmp_path):
        alvo = tmp_path / "outra" / "carteira.json"
        pf.save_portfolio({"solana": {"quantity": 2.0, "currency": "usd"}}, path=alvo)
        assert pf.load_portfolio(path=alvo)["solana"]["quantity"] == 2.0


class TestUpsert:
    def test_insere_ativo_novo(self):
        carteira = pf.upsert_asset({}, "bitcoin", 1.0, "usd", entry_price_usd=50000.0)
        assert carteira["bitcoin"]["entry_price_usd"] == 50000.0

    def test_preserva_a_base_de_custo_ao_editar_a_quantidade(self):
        # Regressão central: o formulário regravava entry_price_usd com a cotação
        # do momento a cada edição, apagando a base de custo e zerando o PnL.
        carteira = {"bitcoin": {"quantity": 1.0, "currency": "usd", "entry_price_usd": 30000.0}}
        atualizada = pf.upsert_asset(carteira, "bitcoin", 2.0, "usd", entry_price_usd=0.0)
        assert atualizada["bitcoin"]["quantity"] == 2.0
        assert atualizada["bitcoin"]["entry_price_usd"] == 30000.0

    def test_base_informada_explicitamente_substitui(self):
        carteira = {"bitcoin": {"quantity": 1.0, "currency": "usd", "entry_price_usd": 30000.0}}
        atualizada = pf.upsert_asset(carteira, "bitcoin", 1.0, "usd", entry_price_usd=45000.0)
        assert atualizada["bitcoin"]["entry_price_usd"] == 45000.0

    def test_pode_desativar_a_preservacao(self):
        carteira = {"bitcoin": {"quantity": 1.0, "currency": "usd", "entry_price_usd": 30000.0}}
        atualizada = pf.upsert_asset(
            carteira, "bitcoin", 1.0, "usd", keep_existing_entry_price=False
        )
        assert "entry_price_usd" not in atualizada["bitcoin"]

    def test_nao_muta_a_carteira_original(self):
        original = {"bitcoin": {"quantity": 1.0, "currency": "usd"}}
        pf.upsert_asset(original, "solana", 5.0, "usd")
        assert "solana" not in original

    def test_simbolo_vazio_levanta(self):
        with pytest.raises(ValueError):
            pf.upsert_asset({}, "   ", 1.0, "usd")

    def test_remove(self):
        carteira = {"a": {"quantity": 1.0, "currency": "usd"}, "b": {"quantity": 2.0, "currency": "usd"}}
        assert list(pf.remove_asset(carteira, "a")) == ["b"]

    def test_remover_inexistente_e_no_op(self):
        carteira = {"a": {"quantity": 1.0, "currency": "usd"}}
        assert pf.remove_asset(carteira, "zzz") == carteira


class TestPnL:
    def test_none_quando_nao_ha_base_de_custo(self):
        # Este é exatamente o estado do data/portfolio.json real do projeto:
        # nenhum ativo tinha entry_price_usd, e o app exibia PnL = 0,00%
        # como se fosse um resultado válido.
        carteira = {
            "bitcoin": {"quantity": 0.015, "currency": "brl"},
            "solana": {"quantity": 1.9, "currency": "brl"},
        }
        assert pf.invested_usd(carteira) == 0.0
        assert pf.pnl_pct(carteira, {"bitcoin": 900.0, "solana": 150.0}) is None

    def test_calculo_simples(self):
        carteira = {"bitcoin": {"quantity": 2.0, "currency": "usd", "entry_price_usd": 100.0}}
        assert pf.invested_usd(carteira) == 200.0
        assert pf.pnl_pct(carteira, {"bitcoin": 250.0}) == pytest.approx(25.0)

    def test_prejuizo(self):
        carteira = {"bitcoin": {"quantity": 1.0, "currency": "usd", "entry_price_usd": 100.0}}
        assert pf.pnl_pct(carteira, {"bitcoin": 60.0}) == pytest.approx(-40.0)

    def test_ativos_sem_base_ficam_fora_dos_dois_lados(self):
        # Numerador e denominador têm de usar o mesmo subconjunto, senão o PnL
        # infla ao somar o valor de mercado de um ativo cuja entrada é ignorada.
        carteira = {
            "com_base": {"quantity": 1.0, "currency": "usd", "entry_price_usd": 100.0},
            "sem_base": {"quantity": 1.0, "currency": "usd"},
        }
        valores = {"com_base": 120.0, "sem_base": 5000.0}
        assert pf.covered_value_usd(carteira, valores) == 120.0
        assert pf.pnl_pct(carteira, valores) == pytest.approx(20.0)

    def test_carteira_vazia(self):
        assert pf.pnl_pct({}, {}) is None
        assert pf.invested_usd({}) == 0.0


def test_carteira_real_do_projeto_e_carregavel(isolated_data_dir):
    """O portfolio.json versionado tem de continuar carregando sem erro."""
    real = {
        "bitcoin": {"quantity": 0.015, "currency": "brl"},
        "solana": {"quantity": 1.9, "currency": "brl"},
        "ethereum": {"quantity": 0.06663903, "currency": "brl"},
        "kusama": {"quantity": 4.46577818, "currency": "brl"},
        "avalanche-2": {"quantity": 3.597569776, "currency": "brl"},
    }
    (isolated_data_dir / "portfolio.json").write_text(json.dumps(real), encoding="utf-8")
    carregada = pf.load_portfolio()
    assert len(carregada) == 5
    assert carregada["avalanche-2"]["quantity"] == pytest.approx(3.597569776)
