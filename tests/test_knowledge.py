"""Testes da base de conhecimento."""
from __future__ import annotations

import json

import pytest

from src import knowledge as kb

BASE = {
    "bitcoin": {
        "descricao": "Reserva de valor digital.",
        "riscos": ["Volatilidade", "Regulação"],
        "perfil": "Alta capitalização",
    },
    "kusama": {"descricao": "Rede canário do Polkadot.", "riscos": "Experimental", "perfil": ""},
}


@pytest.fixture
def base_gravada(isolated_data_dir):
    (isolated_data_dir / "knowledge_base.json").write_text(
        json.dumps(BASE, ensure_ascii=False), encoding="utf-8"
    )
    return isolated_data_dir


class TestLoad:
    def test_carrega(self, base_gravada):
        assert set(kb.load_knowledge_base()) == {"bitcoin", "kusama"}

    def test_arquivo_ausente(self):
        assert kb.load_knowledge_base() == {}

    def test_json_corrompido(self, isolated_data_dir):
        (isolated_data_dir / "knowledge_base.json").write_text("{ quebrado", encoding="utf-8")
        assert kb.load_knowledge_base() == {}

    def test_tipo_errado(self, isolated_data_dir):
        (isolated_data_dir / "knowledge_base.json").write_text("[1,2]", encoding="utf-8")
        assert kb.load_knowledge_base() == {}

    def test_normaliza_chaves(self, isolated_data_dir):
        (isolated_data_dir / "knowledge_base.json").write_text(
            json.dumps({"  BitCoin ": {"descricao": "x"}}), encoding="utf-8"
        )
        assert list(kb.load_knowledge_base()) == ["bitcoin"]

    def test_ignora_entradas_nao_dict(self, isolated_data_dir):
        (isolated_data_dir / "knowledge_base.json").write_text(
            json.dumps({"a": {"descricao": "ok"}, "b": "texto solto"}), encoding="utf-8"
        )
        assert list(kb.load_knowledge_base()) == ["a"]


class TestDescribe:
    def test_entrada_completa(self):
        entrada = kb.describe("bitcoin", BASE)
        assert entrada["descricao"] == "Reserva de valor digital."
        assert entrada["riscos"] == ["Volatilidade", "Regulação"]
        assert entrada["perfil"] == "Alta capitalização"

    def test_risco_em_string_vira_lista(self):
        assert kb.describe("kusama", BASE)["riscos"] == ["Experimental"]

    def test_campo_ausente_vira_vazio(self):
        assert kb.describe("kusama", BASE)["perfil"] == ""

    def test_ativo_sem_verbete_devolve_none(self):
        # None é deliberado: a UI omite a seção em vez de mostrar bloco vazio
        # ou texto genérico inventado.
        assert kb.describe("moeda-inexistente", BASE) is None

    def test_case_insensitive(self):
        assert kb.describe("BITCOIN", BASE) is not None

    def test_entrada_vazia(self):
        assert kb.describe("", BASE) is None
        assert kb.describe(None, BASE) is None


class TestCoverage:
    def test_cobertura(self):
        assert kb.coverage(["bitcoin", "zzz"], BASE) == {"bitcoin": True, "zzz": False}

    def test_faltantes(self):
        assert kb.missing(["bitcoin", "zzz", "aaa"], BASE) == ["aaa", "zzz"]

    def test_lista_vazia(self):
        assert kb.coverage([], BASE) == {}


class TestBaseReal:
    """A base versionada precisa cobrir a carteira real do projeto."""

    def test_cobre_os_ativos_da_carteira(self):
        from pathlib import Path
        from config import settings

        real = json.loads(
            (Path(settings.ROOT_DIR) / "data" / "knowledge_base.json").read_text(encoding="utf-8")
        )
        for asset in ("bitcoin", "ethereum", "solana", "kusama", "avalanche-2"):
            assert asset in real, f"{asset} sem verbete"

    def test_verbetes_tem_conteudo(self):
        from pathlib import Path
        from config import settings

        real = json.loads(
            (Path(settings.ROOT_DIR) / "data" / "knowledge_base.json").read_text(encoding="utf-8")
        )
        for asset, entry in real.items():
            normalizada = kb.describe(asset, real)
            assert normalizada is not None
            assert len(normalizada["descricao"]) > 40, f"{asset}: descrição rasa"
            assert normalizada["riscos"], f"{asset}: sem riscos listados"
            assert normalizada["perfil"], f"{asset}: sem perfil"

    def test_nao_contem_previsao_de_preco(self):
        # A base é contexto editorial, não recomendação.
        from pathlib import Path
        from config import settings

        texto = (
            (Path(settings.ROOT_DIR) / "data" / "knowledge_base.json")
            .read_text(encoding="utf-8")
            .lower()
        )
        for termo in ("vai subir", "vai cair", "compre", "recomendamos", "alvo de preço"):
            assert termo not in texto
