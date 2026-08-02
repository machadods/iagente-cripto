"""Testes do cliente de IA. Nenhuma chamada real é feita."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import requests

from config import settings
from src import ai


class FakeSession:
    def __init__(self, resultado):
        self.resultado = resultado
        self.chamadas = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.chamadas.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        if isinstance(self.resultado, Exception):
            raise self.resultado
        return self.resultado


def resposta_ok(texto="tudo certo"):
    class R:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": texto}}]}

    return R()


def resposta_erro(status, corpo=""):
    class R:
        status_code = status
        text = corpo

        @staticmethod
        def json():
            return {}

    return R()


@pytest.fixture
def com_chave(monkeypatch):
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-teste-123")
    monkeypatch.setattr(settings, "OPENROUTER_MODEL", "openai/gpt-4o-mini")


class TestModoOffline:
    def test_sem_chave_devolve_mensagem_local(self, monkeypatch):
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
        assert "OFFLINE" in ai.ask_ai("sys", "oi")

    def test_sem_chave_nao_faz_requisicao(self, monkeypatch):
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
        sessao = FakeSession(resposta_ok())
        ai.ask_ai("sys", "oi", session=sessao)
        assert sessao.chamadas == []

    def test_is_ai_enabled(self, monkeypatch):
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
        assert ai.is_ai_enabled() is False
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-x")
        assert ai.is_ai_enabled() is True


class TestLimiteDiario:
    def test_conta_a_partir_de_zero(self):
        assert ai.calls_today() == 0

    def test_incrementa_apos_sucesso(self, com_chave):
        ai.ask_ai("sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_ok()))
        assert ai.calls_today() == 1

    def test_bloqueia_ao_atingir_o_limite(self, com_chave):
        sessao = FakeSession(resposta_ok())
        for _ in range(3):
            ai.ask_ai("sys", "oi", max_calls_per_day=3, session=sessao)
        resposta = ai.ask_ai("sys", "oi", max_calls_per_day=3, session=sessao)
        assert "Limite diário" in resposta
        assert len(sessao.chamadas) == 3  # a quarta nem saiu

    def test_limite_zero_desabilita(self, com_chave):
        sessao = FakeSession(resposta_ok())
        assert "desabilitadas" in ai.ask_ai("sys", "oi", max_calls_per_day=0, session=sessao)
        assert sessao.chamadas == []

    def test_falha_de_rede_nao_consome_cota(self, com_chave):
        # Só incrementa quando a resposta chega: erro de rede não pode gastar
        # a cota do usuário.
        ai.ask_ai("sys", "oi", max_calls_per_day=5, session=FakeSession(requests.Timeout()))
        assert ai.calls_today() == 0

    def test_erro_http_nao_consome_cota(self, com_chave):
        ai.ask_ai("sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_erro(500)))
        assert ai.calls_today() == 0

    def test_chamadas_restantes(self, com_chave):
        ai.ask_ai("sys", "oi", max_calls_per_day=10, session=FakeSession(resposta_ok()))
        assert ai.remaining_calls(10) == 9

    def test_restantes_nunca_negativo(self, com_chave, isolated_data_dir):
        (isolated_data_dir / "usage_stats.json").write_text(
            json.dumps({datetime.now(timezone.utc).strftime("%Y-%m-%d"): 99}), encoding="utf-8"
        )
        assert ai.remaining_calls(10) == 0

    def test_contador_e_por_dia(self, com_chave, isolated_data_dir):
        ontem = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
        (isolated_data_dir / "usage_stats.json").write_text(
            json.dumps({ontem: 50}), encoding="utf-8"
        )
        assert ai.calls_today() == 0  # o contador de ontem não bloqueia hoje

    def test_dias_antigos_sao_podados(self, com_chave, isolated_data_dir, monkeypatch):
        monkeypatch.setattr(settings, "AI_USAGE_RETENTION_DAYS", 7)
        antigo = (datetime.now(timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%d")
        (isolated_data_dir / "usage_stats.json").write_text(
            json.dumps({antigo: 5}), encoding="utf-8"
        )
        ai.ask_ai("sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_ok()))
        salvo = json.loads((isolated_data_dir / "usage_stats.json").read_text(encoding="utf-8"))
        assert antigo not in salvo

    def test_arquivo_de_uso_corrompido_nao_derruba(self, com_chave, isolated_data_dir):
        (isolated_data_dir / "usage_stats.json").write_text("{{{", encoding="utf-8")
        assert ai.calls_today() == 0

    def test_valores_nao_numericos_sao_ignorados(self, com_chave, isolated_data_dir):
        hoje = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        (isolated_data_dir / "usage_stats.json").write_text(
            json.dumps({hoje: "muitas"}), encoding="utf-8"
        )
        assert ai.calls_today() == 0


class TestRequisicao:
    def test_payload(self, com_chave):
        sessao = FakeSession(resposta_ok())
        ai.ask_ai("prompt de sistema", "pergunta", max_calls_per_day=5, session=sessao)
        corpo = sessao.chamadas[0]["json"]
        assert corpo["model"] == "openai/gpt-4o-mini"
        assert corpo["messages"][0] == {"role": "system", "content": "prompt de sistema"}
        assert corpo["messages"][1] == {"role": "user", "content": "pergunta"}
        assert corpo["temperature"] == 0.2

    def test_header_de_autorizacao(self, com_chave):
        sessao = FakeSession(resposta_ok())
        ai.ask_ai("sys", "oi", max_calls_per_day=5, session=sessao)
        assert sessao.chamadas[0]["headers"]["Authorization"] == "Bearer sk-teste-123"

    def test_devolve_o_conteudo(self, com_chave):
        resposta = ai.ask_ai(
            "sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_ok("Olá!"))
        )
        assert resposta == "Olá!"

    def test_pergunta_vazia(self, com_chave):
        sessao = FakeSession(resposta_ok())
        assert "Escreva uma pergunta" in ai.ask_ai("sys", "   ", max_calls_per_day=5, session=sessao)
        assert sessao.chamadas == []


class TestErros:
    @pytest.mark.parametrize(
        "status,trecho",
        [
            (401, "inválida ou expirada"),
            (402, "Créditos insuficientes".lower()[:8]),
            (404, "não encontrado"),
            (429, "rate limit"),
        ],
    )
    def test_mensagens_especificas(self, com_chave, status, trecho):
        resposta = ai.ask_ai(
            "sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_erro(status))
        )
        assert trecho.lower() in resposta.lower()

    def test_nunca_levanta_excecao(self, com_chave):
        # A UI chama isto diretamente: um traceback derrubaria a página.
        for erro in (requests.Timeout(), requests.ConnectionError(), resposta_erro(500)):
            assert isinstance(ai.ask_ai("sys", "oi", 5, session=FakeSession(erro)), str)

    def test_resposta_sem_choices(self, com_chave):
        class R:
            status_code = 200
            text = ""

            @staticmethod
            def json():
                return {"erro": "formato inesperado"}

        assert "inesperada" in ai.ask_ai("sys", "oi", 5, session=FakeSession(R()))

    def test_nao_vaza_a_chave_de_api_na_mensagem_de_erro(self, com_chave):
        # Provedores de LLM às vezes ecoam o request inteiro no corpo do erro.
        corpo = "erro: Authorization: Bearer sk-teste-123 rejeitada"
        resposta = ai.ask_ai(
            "sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_erro(401, corpo))
        )
        assert "sk-teste-123" not in resposta

    def test_corpo_longo_e_truncado(self, com_chave):
        resposta = ai.ask_ai(
            "sys", "oi", max_calls_per_day=5, session=FakeSession(resposta_erro(500, "x" * 5000))
        )
        assert len(resposta) < 400
