"""Testes dos utilitários de I/O."""
from __future__ import annotations

import pytest

from src import storage


class TestAtomicWrite:
    def test_grava_e_le(self, tmp_path):
        alvo = tmp_path / "a.txt"
        storage.atomic_write_text(alvo, "conteúdo")
        assert alvo.read_text(encoding="utf-8") == "conteúdo"

    def test_cria_pastas_intermediarias(self, tmp_path):
        alvo = tmp_path / "x" / "y" / "z.txt"
        storage.atomic_write_text(alvo, "ok")
        assert alvo.exists()

    def test_sobrescreve(self, tmp_path):
        alvo = tmp_path / "a.txt"
        storage.atomic_write_text(alvo, "antigo")
        storage.atomic_write_text(alvo, "novo")
        assert alvo.read_text(encoding="utf-8") == "novo"

    def test_nao_deixa_temporarios(self, tmp_path):
        # Pasta própria: o tmp_path da sessão também hospeda a data/ isolada.
        pasta = tmp_path / "saida"
        storage.atomic_write_text(pasta / "a.txt", "ok")
        assert [p.name for p in pasta.iterdir()] == ["a.txt"]

    def test_falha_no_meio_preserva_o_arquivo_antigo(self, tmp_path, monkeypatch):
        # É o ponto central da escrita atômica: um crash no meio da gravação
        # não pode deixar o JSON truncado.
        alvo = tmp_path / "a.txt"
        storage.atomic_write_text(alvo, "conteudo-bom")

        def replace_quebrado(*args, **kwargs):
            raise OSError("disco cheio")

        monkeypatch.setattr(storage.os, "replace", replace_quebrado)
        with pytest.raises(OSError):
            storage.atomic_write_text(alvo, "conteudo-novo")

        assert alvo.read_text(encoding="utf-8") == "conteudo-bom"
        assert list(tmp_path.glob("*.tmp")) == []


class TestJson:
    def test_roundtrip(self, tmp_path):
        alvo = tmp_path / "a.json"
        storage.write_json(alvo, {"a": 1, "b": [1, 2]})
        assert storage.read_json(alvo) == {"a": 1, "b": [1, 2]}

    def test_arquivo_ausente_usa_default(self, tmp_path):
        assert storage.read_json(tmp_path / "nada.json", default={"x": 1}) == {"x": 1}
        assert storage.read_json(tmp_path / "nada.json") is None

    def test_json_corrompido_usa_default(self, tmp_path):
        alvo = tmp_path / "a.json"
        alvo.write_text("{ quebrado", encoding="utf-8")
        assert storage.read_json(alvo, default={}) == {}

    def test_bytes_invalidos_usam_default(self, tmp_path):
        alvo = tmp_path / "a.json"
        alvo.write_bytes(b"\xff\xfe\x00binario")
        assert storage.read_json(alvo, default={}) == {}

    def test_acentos(self, tmp_path):
        alvo = tmp_path / "a.json"
        storage.write_json(alvo, {"descrição": "avaliação"})
        assert "descrição" in alvo.read_text(encoding="utf-8")
        assert storage.read_json(alvo)["descrição"] == "avaliação"


class TestReadLastLines:
    def test_ultimas_linhas(self, tmp_path):
        alvo = tmp_path / "a.txt"
        alvo.write_text("\n".join(f"linha{i}" for i in range(100)), encoding="utf-8")
        assert storage.read_last_lines(alvo, 3) == ["linha97", "linha98", "linha99"]

    def test_arquivo_menor_que_o_pedido(self, tmp_path):
        alvo = tmp_path / "a.txt"
        alvo.write_text("uma\nduas", encoding="utf-8")
        assert storage.read_last_lines(alvo, 10) == ["uma", "duas"]

    def test_arquivo_ausente(self, tmp_path):
        assert storage.read_last_lines(tmp_path / "nada.txt", 5) == []

    def test_n_zero_ou_negativo(self, tmp_path):
        alvo = tmp_path / "a.txt"
        alvo.write_text("a\nb", encoding="utf-8")
        assert storage.read_last_lines(alvo, 0) == []
        assert storage.read_last_lines(alvo, -1) == []

    def test_arquivo_vazio(self, tmp_path):
        alvo = tmp_path / "a.txt"
        alvo.write_text("", encoding="utf-8")
        assert storage.read_last_lines(alvo, 5) == []

    def test_arquivo_maior_que_o_chunk(self, tmp_path):
        # Exercita o laço que lê de trás para frente em blocos de 4 KB.
        alvo = tmp_path / "grande.txt"
        alvo.write_text("\n".join(f"linha-{i:06d}" for i in range(5000)), encoding="utf-8")
        assert storage.read_last_lines(alvo, 2) == ["linha-004998", "linha-004999"]

    def test_nao_le_o_arquivo_inteiro(self, tmp_path):
        alvo = tmp_path / "grande.txt"
        alvo.write_text("x" * 500_000 + "\nfim", encoding="utf-8")
        assert storage.read_last_lines(alvo, 1) == ["fim"]
