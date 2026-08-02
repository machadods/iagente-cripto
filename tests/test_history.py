"""Testes da série temporal (valor total e por ativo)."""
from __future__ import annotations

from src import history as hist


class TestLeitura:
    def test_arquivo_ausente(self):
        assert hist.read_history() == []
        assert hist.last_point() is None

    def test_roundtrip(self):
        hist.append_value(100.0, now=1000.0)
        hist.append_value(110.0, now=2000.0)
        assert hist.read_history() == [(1000.0, 100.0), (2000.0, 110.0)]

    def test_limite(self):
        for i in range(10):
            hist.append_value(100.0 + i, now=1000.0 + i * 100)
        assert len(hist.read_history(limit=3)) == 3
        assert hist.read_history(limit=3)[-1][1] == 109.0

    def test_linhas_invalidas_sao_ignoradas(self, isolated_data_dir):
        (isolated_data_dir / "history.csv").write_text(
            "t,V\n1000,100\nlixo,abc\n2000,110\n,\n3000,nan\n", encoding="utf-8"
        )
        assert hist.read_history() == [(1000.0, 100.0), (2000.0, 110.0)]

    def test_valores_negativos_sao_descartados(self, isolated_data_dir):
        (isolated_data_dir / "history.csv").write_text(
            "t,V\n1000,100\n2000,-50\n3000,110\n", encoding="utf-8"
        )
        assert [v for _, v in hist.read_history()] == [100.0, 110.0]

    def test_timestamps_fora_de_ordem_sao_ordenados(self, isolated_data_dir):
        # O history.csv real do projeto tinha Δt negativo entre pontos.
        (isolated_data_dir / "history.csv").write_text(
            "t,V\n3000,130\n1000,100\n2000,110\n", encoding="utf-8"
        )
        assert [t for t, _ in hist.read_history()] == [1000.0, 2000.0, 3000.0]

    def test_last_point_nao_le_o_arquivo_inteiro(self):
        for i in range(500):
            hist.append_value(float(i + 1), now=1000.0 + i * 100)
        assert hist.last_point() == (1000.0 + 499 * 100, 500.0)


class TestGravacao:
    def test_grava_o_primeiro_ponto(self):
        assert hist.append_value(100.0, now=1000.0) is True

    def test_cooldown_bloqueia_valor_repetido(self):
        hist.append_value(100.0, now=1000.0)
        # Mesmo valor, dentro do cooldown: não grava.
        assert hist.append_value(100.0, now=1010.0, cooldown_seconds=30) is False
        assert len(hist.read_history()) == 1

    def test_mudanca_de_valor_grava_mesmo_no_cooldown(self):
        hist.append_value(100.0, now=1000.0)
        assert hist.append_value(200.0, now=1001.0, cooldown_seconds=30) is True

    def test_cooldown_vencido_grava_valor_repetido(self):
        hist.append_value(100.0, now=1000.0)
        assert hist.append_value(100.0, now=1100.0, cooldown_seconds=30) is True

    def test_epsilon_absorve_ruido(self):
        hist.append_value(100.0, now=1000.0)
        assert hist.append_value(100.0000001, now=1005.0, epsilon=1e-4) is False

    def test_valor_invalido_nao_grava(self):
        assert hist.append_value(float("nan"), now=1000.0) is False
        assert hist.append_value(float("inf"), now=1000.0) is False
        assert hist.append_value(-10.0, now=1000.0) is False
        assert hist.read_history() == []

    def test_relogio_para_tras_mantem_a_serie_monotonica(self):
        # NTP ou horário de verão podem fazer time.time() recuar. Um Δt negativo
        # zerava a velocidade (a função devolvia None).
        hist.append_value(100.0, now=2000.0)
        hist.append_value(200.0, now=1500.0)  # relógio recuou
        tempos = [t for t, _ in hist.read_history()]
        assert tempos == sorted(tempos)
        assert tempos[1] > tempos[0]

    def test_escreve_cabecalho_uma_vez_so(self, isolated_data_dir):
        hist.append_value(100.0, now=1000.0)
        hist.append_value(200.0, now=2000.0)
        conteudo = (isolated_data_dir / "history.csv").read_text(encoding="utf-8")
        assert conteudo.count("t,V") == 1


class TestPoda:
    def test_poda_mantem_os_pontos_mais_recentes(self):
        for i in range(50):
            hist.append_value(float(i + 1), now=1000.0 + i * 100, max_rows=0)
        removidos = hist.prune_history(max_rows=10)
        assert removidos == 40
        pontos = hist.read_history()
        assert len(pontos) == 10
        assert pontos[-1][1] == 50.0

    def test_poda_automatica_no_append(self):
        for i in range(30):
            hist.append_value(float(i + 1), now=1000.0 + i * 100, max_rows=5)
        assert len(hist.read_history()) <= 5

    def test_poda_e_no_op_quando_esta_abaixo_do_limite(self):
        hist.append_value(100.0, now=1000.0)
        assert hist.prune_history(max_rows=100) == 0

    def test_arquivo_continua_legivel_apos_a_poda(self, isolated_data_dir):
        for i in range(20):
            hist.append_value(float(i + 1), now=1000.0 + i * 100, max_rows=0)
        hist.prune_history(max_rows=5)
        conteudo = (isolated_data_dir / "history.csv").read_text(encoding="utf-8")
        assert conteudo.startswith("t,V")
        assert len(hist.read_history()) == 5


class TestHistoricoPorAtivo:
    def test_roundtrip(self):
        hist.append_asset_values({"bitcoin": 500.0, "solana": 250.0}, now=1000.0)
        hist.append_asset_values({"bitcoin": 520.0, "solana": 240.0}, now=2000.0)
        series = hist.read_asset_history()
        assert set(series) == {"bitcoin", "solana"}
        assert series["bitcoin"] == [(1000.0, 500.0), (2000.0, 520.0)]

    def test_cooldown(self):
        hist.append_asset_values({"a": 1.0}, now=1000.0)
        assert hist.append_asset_values({"a": 2.0}, now=1005.0, cooldown_seconds=30) is False

    def test_dict_vazio_nao_grava(self):
        assert hist.append_asset_values({}, now=1000.0) is False

    def test_valores_invalidos_sao_pulados(self):
        hist.append_asset_values(
            {"bom": 10.0, "nan": float("nan"), "neg": -1.0, "texto": "abc"}, now=1000.0
        )
        assert set(hist.read_asset_history()) == {"bom"}

    def test_limite_de_snapshots(self):
        for i in range(10):
            hist.append_asset_values({"a": float(i)}, now=1000.0 + i * 100, cooldown_seconds=0)
        series = hist.read_asset_history(limit_snapshots=3)
        assert len(series["a"]) == 3

    def test_arquivo_ausente(self):
        assert hist.read_asset_history() == {}

    def test_serie_alimenta_o_motor_quant(self):
        # Integração: é este arquivo que faz a variância deixar de ser o HHI.
        from src import metrics_quant as mq

        for i in range(20):
            hist.append_asset_values(
                {"bitcoin": 500.0 * (1.01**i), "solana": 250.0 * (0.98**i)},
                now=1000.0 + i * 3600,
                cooldown_seconds=0,
            )
        vols = mq.volatility_by_asset(hist.read_asset_history())
        assert set(vols) == {"bitcoin", "solana"}
        assert all(v > 0 for v in vols.values())


def test_caminhos_nao_dependem_do_diretorio_atual(isolated_data_dir, monkeypatch, tmp_path):
    """Regressão: rodar de outra pasta fazia o histórico aparecer vazio."""
    hist.append_value(123.0, now=1000.0)

    outra_pasta = tmp_path / "outro_lugar"
    outra_pasta.mkdir()
    monkeypatch.chdir(outra_pasta)

    assert hist.read_history() == [(1000.0, 123.0)]
