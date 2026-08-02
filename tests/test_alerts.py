"""Testes dos alertas descritivos.

Regra estrutural verificada aqui: **nenhum alerta pode afirmar algo sobre o
futuro.** Foi por prometer previsão sem ter que o signal engine caiu.
"""
from __future__ import annotations

import numpy as np
import pytest

from src import alerts as al


class TestConcentracao:
    def test_ativo_dominante_dispara(self):
        avisos = al.check_concentration({"btc": 800.0, "eth": 200.0})
        codigos = [a.code for a in avisos]
        assert "single_asset_concentration" in codigos

    def test_carteira_distribuida_nao_dispara(self):
        assert al.check_concentration({"a": 25, "b": 25, "c": 25, "d": 25}) == []

    def test_dominancia_extrema_e_critica(self):
        avisos = al.check_concentration({"btc": 900.0, "eth": 100.0})
        principal = next(a for a in avisos if a.code == "single_asset_concentration")
        assert principal.severity == al.CRITICAL

    def test_dominancia_moderada_e_warning(self):
        avisos = al.check_concentration({"btc": 550.0, "eth": 450.0})
        principal = next(a for a in avisos if a.code == "single_asset_concentration")
        assert principal.severity == al.WARNING

    def test_hhi_dispara_separadamente(self):
        # Dois ativos 50/50: nenhum passa de 50%, mas o HHI é 0,5.
        avisos = al.check_concentration({"a": 500.0, "b": 500.0}, single_asset_limit=0.9)
        assert [a.code for a in avisos] == ["hhi_concentration"]

    def test_menciona_o_numero_efetivo_de_ativos(self):
        avisos = al.check_concentration({"btc": 960.0, "a": 10, "b": 10, "c": 10, "d": 10})
        hhi_alert = next(a for a in avisos if a.code == "hhi_concentration")
        assert "ativos" in hhi_alert.title

    def test_limites_customizados(self):
        assert al.check_concentration({"a": 600.0, "b": 400.0}, single_asset_limit=0.9, hhi_limit=0.9) == []

    def test_carteira_vazia_ou_zerada(self):
        assert al.check_concentration({}) == []
        assert al.check_concentration({"a": 0.0}) == []

    def test_valores_invalidos_sao_ignorados(self):
        assert al.check_concentration({"a": float("nan"), "b": None}) == []


class TestDrawdown:
    def test_queda_grande_dispara(self):
        avisos = al.check_drawdown(-0.45)
        assert avisos and avisos[0].code == "drawdown"

    def test_queda_pequena_nao_dispara(self):
        assert al.check_drawdown(-0.05) == []

    def test_none_nao_dispara(self):
        assert al.check_drawdown(None) == []

    def test_explica_o_esforco_de_recuperacao(self):
        # -50% exige +100% para voltar. É o ponto que a métrica sozinha esconde.
        aviso = al.check_drawdown(-0.5)[0]
        assert "100%" in aviso.detail

    def test_queda_severa_e_critica(self):
        assert al.check_drawdown(-0.60, limit=-0.3)[0].severity == al.CRITICAL


class TestVolatilidade:
    def test_acima_do_limite(self):
        avisos = al.check_volatility(1.5)
        assert avisos and avisos[0].code == "volatility"

    def test_abaixo_do_limite(self):
        assert al.check_volatility(0.4) == []

    def test_none(self):
        assert al.check_volatility(None) == []

    def test_traduz_para_oscilacao_diaria(self):
        assert "%" in al.check_volatility(2.0)[0].detail


class TestCorrelacao:
    def test_correlacao_alta_dispara(self):
        matriz = np.array([[1.0, 0.95], [0.95, 1.0]])
        avisos = al.check_correlation(["a", "b"], matriz)
        assert avisos and avisos[0].code == "correlation"

    def test_correlacao_baixa_nao_dispara(self):
        matriz = np.array([[1.0, 0.1], [0.1, 1.0]])
        assert al.check_correlation(["a", "b"], matriz) == []

    def test_usa_a_media_dos_pares(self):
        matriz = np.array([[1.0, 0.9, 0.9], [0.9, 1.0, 0.9], [0.9, 0.9, 1.0]])
        assert al.check_correlation(["a", "b", "c"], matriz)[0].value == pytest.approx(0.9)

    def test_sem_matriz(self):
        assert al.check_correlation(["a", "b"], None) == []

    def test_ativo_unico(self):
        assert al.check_correlation(["a"], np.array([[1.0]])) == []

    def test_explica_a_diversificacao_ilusoria(self):
        matriz = np.array([[1.0, 0.95], [0.95, 1.0]])
        assert "diversificação" in al.check_correlation(["a", "b"], matriz)[0].detail


class TestOutrasRegras:
    def test_cotacao_faltando_e_critica(self):
        avisos = al.check_missing_prices(["kusama"])
        assert avisos[0].severity == al.CRITICAL
        assert "KUSAMA" in avisos[0].detail

    def test_sem_cotacao_faltando(self):
        assert al.check_missing_prices([]) == []

    def test_cache_velho(self):
        avisos = al.check_stale_data(7200, ttl=300)
        assert avisos and avisos[0].code == "stale_prices"

    def test_cache_recente(self):
        assert al.check_stale_data(120, ttl=300) == []

    def test_sem_base_de_custo(self):
        avisos = al.check_no_cost_basis(has_ledger=False, assets_without_basis=["btc"])
        assert avisos[0].severity == al.INFO
        assert "Transações" in avisos[0].detail

    def test_com_ledger_nao_avisa(self):
        assert al.check_no_cost_basis(has_ledger=True, assets_without_basis=["btc"]) == []


class TestCollect:
    def test_ordena_por_gravidade(self):
        avisos = al.collect(
            values_usd={"btc": 900.0, "eth": 100.0},
            current_drawdown=-0.5,
            missing_prices=["sol"],
            has_ledger=False,
            assets_without_basis=["btc"],
        )
        severidades = [a.severity for a in avisos]
        assert severidades == sorted(severidades, key=lambda s: al._SEVERITY_ORDER[s])
        assert severidades[0] == al.CRITICAL

    def test_carteira_saudavel_nao_gera_alerta(self):
        # Lista vazia é resultado válido: significa "nada passou dos limites",
        # não "a carteira é boa".
        assert al.collect(
            values_usd={"a": 25, "b": 25, "c": 25, "d": 25},
            current_drawdown=-0.05,
            annualized_volatility=0.3,
            has_ledger=True,
        ) == []

    def test_nao_levanta_sem_nenhum_dado(self):
        assert al.collect(values_usd={}) == []

    def test_serializavel(self):
        import json

        avisos = al.collect(values_usd={"btc": 900.0, "eth": 100.0})
        assert json.loads(json.dumps([a.as_dict() for a in avisos]))


def test_nenhum_alerta_faz_previsao():
    """Restrição estrutural: alertas descrevem, não antecipam.

    Foi por prometer previsão sem ter que o signal engine anterior caiu
    (correlação de postos -0,24 em 30 dias). Este teste impede a reincidência.
    """
    matriz = np.array([[1.0, 0.95], [0.95, 1.0]])
    avisos = al.collect(
        values_usd={"btc": 900.0, "eth": 100.0},
        current_drawdown=-0.5,
        annualized_volatility=1.8,
        correlation_assets=["btc", "eth"],
        correlation_matrix=matriz,
        missing_prices=["sol"],
        cache_age_seconds=99999,
        has_ledger=False,
        assets_without_basis=["btc"],
    )
    assert avisos, "o cenário deveria disparar vários alertas"

    proibidas = (
        "vai subir", "vai cair", "tende a", "deve subir", "deve cair",
        "oportunidade", "compre", "venda ", "recomend", "previs", "sinal de alta",
    )
    for aviso in avisos:
        texto = f"{aviso.title} {aviso.detail}".lower()
        for termo in proibidas:
            assert termo not in texto, f"{aviso.code} usa linguagem preditiva: {termo!r}"
