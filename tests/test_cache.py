"""Testes do cache com TTL e assinatura."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from src import cache


class TestBasico:
    def test_roundtrip(self):
        cache.save_cache("teste.json", {"a": 1})
        assert cache.load_cache("teste.json") == {"a": 1}

    def test_ausente_devolve_vazio(self):
        assert cache.load_cache("nao_existe.json") == {}

    def test_corrompido_devolve_vazio(self, isolated_data_dir):
        (isolated_data_dir / "ruim.json").write_text("{{{", encoding="utf-8")
        assert cache.load_cache("ruim.json") == {}

    def test_json_valido_do_tipo_errado(self, isolated_data_dir):
        (isolated_data_dir / "lista.json").write_text("[1,2]", encoding="utf-8")
        assert cache.load_cache("lista.json") == {}

    def test_clear_cache(self):
        cache.save_cache("x.json", {"a": 1})
        assert cache.clear_cache("x.json") is True
        assert cache.load_cache("x.json") == {}
        assert cache.clear_cache("x.json") is False


class TestTTL:
    def test_cache_recem_gravado_e_valido(self):
        cache.get_or_update("m.json", 300, lambda: {"v": 1})
        assert cache.is_cache_valid("m.json", 300) is True

    def test_cache_expirado(self, isolated_data_dir):
        antigo = (datetime.now(timezone.utc) - timedelta(seconds=400)).isoformat()
        (isolated_data_dir / "m.json").write_text(
            json.dumps({"v": 1, "timestamp": antigo}), encoding="utf-8"
        )
        assert cache.is_cache_valid("m.json", 300) is False

    def test_sem_timestamp_e_invalido(self):
        cache.save_cache("m.json", {"v": 1})
        assert cache.is_cache_valid("m.json", 300) is False

    def test_timestamp_ilegivel_e_invalido(self):
        cache.save_cache("m.json", {"v": 1, "timestamp": "ontem"})
        assert cache.is_cache_valid("m.json", 300) is False

    @pytest.mark.parametrize(
        "sufixo", ["Z", "z", "+00:00", ""]
    )
    def test_aceita_variacoes_de_timestamp_iso(self, sufixo):
        base = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None).isoformat()
        cache.save_cache("m.json", {"v": 1, "timestamp": base + sufixo})
        assert cache.is_cache_valid("m.json", 300) is True

    def test_idade_do_cache(self, isolated_data_dir):
        antigo = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
        (isolated_data_dir / "m.json").write_text(
            json.dumps({"timestamp": antigo}), encoding="utf-8"
        )
        assert cache.cache_age_seconds("m.json") == pytest.approx(120, abs=5)

    def test_idade_desconhecida(self):
        assert cache.cache_age_seconds("nada.json") is None


class TestAssinatura:
    def test_assinatura_e_estavel(self):
        assert cache.make_signature({"a": 1, "b": 2}) == cache.make_signature({"b": 2, "a": 1})

    def test_assinaturas_diferentes_para_dados_diferentes(self):
        assert cache.make_signature(["btc"]) != cache.make_signature(["btc", "eth"])

    def test_mudanca_de_assinatura_invalida_o_cache_dentro_do_ttl(self):
        # Regressão central: ao adicionar um ativo, o cache antigo continuava
        # sendo servido por até 5 minutos — sem preço para o novo ativo e sem
        # nenhum aviso ao usuário.
        chamadas = []

        def fetch_um():
            chamadas.append("um")
            return {"prices": {"bitcoin": {"usd": 60000}}}

        def fetch_dois():
            chamadas.append("dois")
            return {"prices": {"bitcoin": {"usd": 60000}, "solana": {"usd": 150}}}

        sig_um = cache.make_signature({"ids": ["bitcoin"]})
        sig_dois = cache.make_signature({"ids": ["bitcoin", "solana"]})

        payload, from_cache = cache.get_or_update("m.json", 300, fetch_um, signature=sig_um)
        assert from_cache is False

        # Mesma assinatura, dentro do TTL: usa cache.
        payload, from_cache = cache.get_or_update("m.json", 300, fetch_um, signature=sig_um)
        assert from_cache is True
        assert chamadas == ["um"]

        # Assinatura nova: refaz mesmo dentro do TTL.
        payload, from_cache = cache.get_or_update("m.json", 300, fetch_dois, signature=sig_dois)
        assert from_cache is False
        assert "solana" in payload["prices"]
        assert chamadas == ["um", "dois"]

    def test_sem_assinatura_mantem_o_comportamento_antigo(self):
        cache.get_or_update("m.json", 300, lambda: {"v": 1})
        _payload, from_cache = cache.get_or_update("m.json", 300, lambda: {"v": 2})
        assert from_cache is True


class TestGetOrUpdate:
    def test_grava_timestamp(self):
        payload, _ = cache.get_or_update("m.json", 300, lambda: {"v": 1})
        assert "timestamp" in payload

    def test_payload_nao_dict_e_embrulhado(self):
        payload, _ = cache.get_or_update("m.json", 300, lambda: [1, 2, 3])
        assert payload["data"] == [1, 2, 3]

    def test_falha_de_rede_cai_para_o_cache_antigo(self, isolated_data_dir):
        # Sem isso, uma exceção do fetch subia até o Streamlit e derrubava a página.
        antigo = (datetime.now(timezone.utc) - timedelta(seconds=999)).isoformat()
        (isolated_data_dir / "m.json").write_text(
            json.dumps({"prices": {"bitcoin": {"usd": 1}}, "timestamp": antigo}),
            encoding="utf-8",
        )

        def falha():
            raise RuntimeError("CoinGecko fora do ar")

        payload, from_cache = cache.get_or_update("m.json", 300, falha)
        assert from_cache is True
        assert payload["prices"]["bitcoin"]["usd"] == 1

    def test_falha_sem_cache_propaga(self):
        def falha():
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            cache.get_or_update("vazio.json", 300, falha)

    def test_nao_deixa_arquivos_temporarios(self, isolated_data_dir):
        cache.get_or_update("m.json", 300, lambda: {"v": 1})
        assert list(isolated_data_dir.glob("*.tmp")) == []
