"""Testes do livro-razão.

A aritmética de custo médio e de PnL é o coração deste módulo: um erro aqui
aparece como dinheiro errado na tela, não como exceção.
"""
from __future__ import annotations

import math

import pytest

from src import ledger as lg

DAY = 86400.0


def tx(asset, kind, qty, price, fee=0.0, day=0, note=""):
    return lg.make_transaction(
        asset=asset, kind=kind, quantity=qty, price_usd=price,
        fee_usd=fee, timestamp=day * DAY, note=note,
    )


class TestValidacao:
    def test_transacao_valida(self):
        t = tx("bitcoin", "buy", 0.5, 60000.0, fee=10.0)
        assert t.asset == "bitcoin"
        assert t.gross_usd == 30000.0

    def test_normaliza_ativo_e_tipo(self):
        t = lg.make_transaction("  BitCoin ", " BUY ", 1, 100, timestamp=0)
        assert t.asset == "bitcoin"
        assert t.kind == "buy"

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"asset": "", "kind": "buy", "quantity": 1, "price_usd": 1},
            {"asset": "btc", "kind": "transferir", "quantity": 1, "price_usd": 1},
            {"asset": "btc", "kind": "buy", "quantity": 0, "price_usd": 1},
            {"asset": "btc", "kind": "buy", "quantity": -1, "price_usd": 1},
            {"asset": "btc", "kind": "buy", "quantity": 1, "price_usd": -5},
        ],
    )
    def test_entradas_invalidas(self, kwargs):
        with pytest.raises(lg.LedgerError):
            lg.make_transaction(timestamp=0, **kwargs)

    def test_taxa_negativa_vira_zero(self):
        assert lg.make_transaction("btc", "buy", 1, 100, fee_usd=-5, timestamp=0).fee_usd == 0.0

    def test_fluxo_de_caixa_tem_sinal_correto(self):
        # Compra tira dinheiro do bolso; venda devolve. Taxa piora os dois.
        assert tx("btc", "buy", 1, 100, fee=3).cash_flow_usd == -103.0
        assert tx("btc", "sell", 1, 100, fee=3).cash_flow_usd == 97.0


class TestCustoMedio:
    def test_compra_simples(self):
        h = lg.build_holdings([tx("btc", "buy", 2, 100)])["btc"]
        assert h.quantity == 2
        assert h.cost_basis_usd == 200
        assert h.avg_price_usd == 100

    def test_taxa_entra_no_custo(self):
        h = lg.build_holdings([tx("btc", "buy", 1, 100, fee=5)])["btc"]
        assert h.cost_basis_usd == 105
        assert h.avg_price_usd == 105

    def test_segunda_compra_dilui_o_medio(self):
        h = lg.build_holdings(
            [tx("btc", "buy", 1, 100, day=0), tx("btc", "buy", 1, 200, day=1)]
        )["btc"]
        assert h.quantity == 2
        assert h.avg_price_usd == pytest.approx(150.0)

    def test_venda_realiza_contra_o_medio(self):
        # Compra 1@100 e 1@200 (médio 150), vende 1@250 -> lucro 100.
        holdings = lg.build_holdings(
            [
                tx("btc", "buy", 1, 100, day=0),
                tx("btc", "buy", 1, 200, day=1),
                tx("btc", "sell", 1, 250, day=2),
            ]
        )
        h = holdings["btc"]
        assert h.realized_pnl_usd == pytest.approx(100.0)
        assert h.quantity == pytest.approx(1.0)
        # O custo restante continua no médio, não no preço da compra original.
        assert h.avg_price_usd == pytest.approx(150.0)

    def test_venda_com_prejuizo(self):
        h = lg.build_holdings(
            [tx("btc", "buy", 1, 100, day=0), tx("btc", "sell", 1, 60, day=1)]
        )["btc"]
        assert h.realized_pnl_usd == pytest.approx(-40.0)
        assert h.quantity == 0.0

    def test_taxa_de_venda_reduz_o_lucro(self):
        h = lg.build_holdings(
            [tx("btc", "buy", 1, 100, day=0), tx("btc", "sell", 1, 150, fee=10, day=1)]
        )["btc"]
        assert h.realized_pnl_usd == pytest.approx(40.0)

    def test_venda_total_zera_a_posicao_sem_residuo(self):
        h = lg.build_holdings(
            [tx("btc", "buy", 0.1, 100, day=0), tx("btc", "sell", 0.1, 120, day=1)]
        )["btc"]
        assert h.quantity == 0.0
        assert h.cost_basis_usd == 0.0
        assert h.avg_price_usd is None

    def test_venda_maior_que_a_posicao_e_limitada(self):
        # Erro de digitação nao pode gerar quantidade negativa, que envenenaria
        # todos os pesos do portfolio.
        h = lg.build_holdings(
            [tx("btc", "buy", 1, 100, day=0), tx("btc", "sell", 5, 120, day=1)]
        )["btc"]
        assert h.quantity == 0.0
        assert h.realized_pnl_usd == pytest.approx(20.0)

    def test_venda_sem_posicao_e_ignorada(self):
        h = lg.build_holdings([tx("btc", "sell", 1, 100)])["btc"]
        assert h.quantity == 0.0
        assert h.realized_pnl_usd == 0.0

    def test_ordem_cronologica_e_respeitada(self):
        fora_de_ordem = [
            tx("btc", "sell", 1, 250, day=2),
            tx("btc", "buy", 1, 100, day=0),
            tx("btc", "buy", 1, 200, day=1),
        ]
        assert lg.build_holdings(fora_de_ordem)["btc"].realized_pnl_usd == pytest.approx(100.0)

    def test_multiplos_ativos_sao_independentes(self):
        holdings = lg.build_holdings(
            [tx("btc", "buy", 1, 100), tx("eth", "buy", 10, 5)]
        )
        assert holdings["btc"].cost_basis_usd == 100
        assert holdings["eth"].cost_basis_usd == 50

    def test_reconstrucao_em_data_passada(self):
        transacoes = [
            tx("btc", "buy", 1, 100, day=0),
            tx("btc", "buy", 1, 200, day=10),
        ]
        antes = lg.build_holdings(transacoes, until=5 * DAY)["btc"]
        assert antes.quantity == 1.0
        depois = lg.build_holdings(transacoes, until=20 * DAY)["btc"]
        assert depois.quantity == 2.0


class TestAgregados:
    @staticmethod
    def _carteira():
        return [
            tx("btc", "buy", 1, 100, fee=1, day=0),
            tx("btc", "sell", 0.5, 200, fee=1, day=1),
            tx("eth", "buy", 10, 10, day=2),
        ]

    def test_realizado(self):
        holdings = lg.build_holdings(self._carteira())
        # Custo 101 para 1 BTC -> médio 101. Vende 0,5 a 200 = 100, custo 50,5,
        # taxa 1 -> 48,5.
        assert lg.realized_pnl_usd(holdings) == pytest.approx(48.5)

    def test_nao_realizado(self):
        holdings = lg.build_holdings(self._carteira())
        valor = lg.unrealized_pnl_usd(holdings, {"btc": 300.0, "eth": 12.0})
        # BTC: 0,5 * 300 - 50,5 = 99,5 | ETH: 10 * 12 - 100 = 20
        assert valor == pytest.approx(119.5)

    def test_nao_realizado_sem_cotacao_devolve_none(self):
        holdings = lg.build_holdings(self._carteira())
        assert lg.unrealized_pnl_usd(holdings, {"btc": 300.0}) is None

    def test_investido_e_o_custo_do_que_resta(self):
        holdings = lg.build_holdings(self._carteira())
        assert lg.total_invested_usd(holdings) == pytest.approx(50.5 + 100.0)

    def test_taxas_acumuladas(self):
        assert lg.total_fees_usd(lg.build_holdings(self._carteira())) == pytest.approx(2.0)

    def test_conversao_para_carteira_ignora_posicao_zerada(self):
        transacoes = [
            tx("btc", "buy", 1, 100, day=0),
            tx("btc", "sell", 1, 150, day=1),
            tx("eth", "buy", 5, 20, day=2),
        ]
        carteira = lg.holdings_to_portfolio(lg.build_holdings(transacoes))
        assert list(carteira) == ["eth"]
        assert carteira["eth"]["entry_price_usd"] == pytest.approx(20.0)

    def test_conversao_respeita_a_moeda_preferida(self):
        carteira = lg.holdings_to_portfolio(
            lg.build_holdings([tx("btc", "buy", 1, 100)]), currencies={"btc": "brl"}
        )
        assert carteira["btc"]["currency"] == "brl"


class TestPersistencia:
    def test_roundtrip(self):
        transacoes = [tx("btc", "buy", 1.5, 100, fee=2, day=1, note="teste")]
        lg.write_transactions(transacoes)
        lidas = lg.read_transactions()
        assert len(lidas) == 1
        assert lidas[0].asset == "btc"
        assert lidas[0].quantity == pytest.approx(1.5)
        assert lidas[0].note == "teste"

    def test_arquivo_ausente(self):
        assert lg.read_transactions() == []

    def test_append_mantem_ordem_cronologica(self):
        # Lançamento retroativo é o caso normal: você cadastra hoje uma compra
        # de meses atrás.
        lg.append_transaction(tx("btc", "buy", 1, 100, day=10))
        lg.append_transaction(tx("btc", "buy", 1, 90, day=2))
        dias = [t.timestamp / DAY for t in lg.read_transactions()]
        assert dias == sorted(dias)

    def test_linhas_invalidas_sao_ignoradas(self, isolated_data_dir):
        (isolated_data_dir / "transactions.csv").write_text(
            "timestamp,asset,kind,quantity,price_usd,fee_usd,note\n"
            "0,btc,buy,1,100,0,ok\n"
            "1,,buy,1,100,0,sem ativo\n"
            "2,eth,transferir,1,100,0,tipo invalido\n"
            "3,sol,buy,-5,100,0,quantidade negativa\n"
            "4,ada,buy,1,50,0,ok\n",
            encoding="utf-8",
        )
        assert [t.asset for t in lg.read_transactions()] == ["btc", "ada"]

    def test_delete(self):
        lg.write_transactions([tx("btc", "buy", 1, 100, day=0), tx("eth", "buy", 1, 50, day=1)])
        assert lg.delete_transaction(0) is True
        assert [t.asset for t in lg.read_transactions()] == ["eth"]

    def test_delete_fora_do_intervalo(self):
        lg.write_transactions([tx("btc", "buy", 1, 100)])
        assert lg.delete_transaction(9) is False

    def test_nao_deixa_temporarios(self, isolated_data_dir):
        lg.write_transactions([tx("btc", "buy", 1, 100)])
        assert list(isolated_data_dir.glob("*.tmp")) == []


class TestSerieHistorica:
    def test_valor_usa_a_posicao_de_cada_data(self):
        # Compra 1 no dia 0 e mais 1 no dia 2. No dia 1 a carteira tinha 1, não 2.
        transacoes = [tx("btc", "buy", 1, 100, day=0), tx("btc", "buy", 1, 100, day=2)]
        precos = {"btc": [(d * DAY, 100.0) for d in range(4)]}
        serie = dict(lg.historical_value_series(transacoes, precos))
        assert serie[0 * DAY] == 100.0
        assert serie[1 * DAY] == 100.0
        assert serie[2 * DAY] == 200.0

    def test_serie_comeca_na_primeira_transacao(self):
        transacoes = [tx("btc", "buy", 1, 100, day=5)]
        precos = {"btc": [(d * DAY, 100.0) for d in range(10)]}
        serie = lg.historical_value_series(transacoes, precos)
        assert serie[0][0] == 5 * DAY

    def test_difere_da_projecao_da_alocacao_atual(self):
        # Este e o ponto: a serie real sabe que voce nao tinha a posicao antes.
        from src.market_history import portfolio_value_series

        transacoes = [tx("btc", "buy", 2, 100, day=3)]
        precos = {"btc": [(d * DAY, 100.0) for d in range(5)]}

        real = lg.historical_value_series(transacoes, precos)
        projetada = portfolio_value_series({"btc": {"quantity": 2.0}}, precos)

        assert len(real) < len(projetada)
        assert real[0][0] == 3 * DAY
        assert projetada[0][0] == 0.0

    def test_sem_transacoes(self):
        assert lg.historical_value_series([], {"btc": [(0.0, 1.0)]}) == []

    def test_sem_precos(self):
        assert lg.historical_value_series([tx("btc", "buy", 1, 100)], {}) == []


class TestRetornos:
    def test_mwr_de_um_aporte_simples(self):
        # 100 vira 110 em um ano -> 10% a.a.
        flows = [(0.0, -100.0), (365 * DAY, 110.0)]
        assert lg.money_weighted_return(flows) == pytest.approx(0.10, abs=1e-4)

    def test_mwr_negativo(self):
        flows = [(0.0, -100.0), (365 * DAY, 50.0)]
        assert lg.money_weighted_return(flows) == pytest.approx(-0.50, abs=1e-4)

    def test_mwr_premia_aporte_bem_cronometrado(self):
        # Mesmo valor final; quem aportou mais tarde arriscou capital por menos
        # tempo, logo a taxa anualizada e maior.
        cedo = [(0.0, -100.0), (365 * DAY, 150.0)]
        tarde = [(182 * DAY, -100.0), (365 * DAY, 150.0)]
        assert lg.money_weighted_return(tarde) > lg.money_weighted_return(cedo)

    def test_mwr_sem_troca_de_sinal(self):
        assert lg.money_weighted_return([(0.0, -100.0), (DAY, -50.0)]) is None

    def test_mwr_com_poucos_fluxos(self):
        assert lg.money_weighted_return([(0.0, -100.0)]) is None

    def test_mwr_tudo_no_mesmo_instante(self):
        assert lg.money_weighted_return([(0.0, -100.0), (0.0, 110.0)]) is None

    def test_twr_sem_aportes_e_o_retorno_simples(self):
        serie = [(0.0, 100.0), (DAY, 110.0), (2 * DAY, 121.0)]
        assert lg.time_weighted_return(serie, []) == pytest.approx(0.21, abs=1e-9)

    def test_twr_neutraliza_o_aporte(self):
        # A carteira rende 10% e depois recebe 100 de aporte, sem render mais.
        # O TWR tem de ficar em 10%, nao inflar com o dinheiro novo.
        serie = [(0.0, 100.0), (DAY, 110.0), (2 * DAY, 210.0)]
        flows = [(2 * DAY, -100.0)]  # aporte = fluxo negativo
        assert lg.time_weighted_return(serie, flows) == pytest.approx(0.10, abs=1e-9)

    def test_twr_difere_de_mwr_quando_ha_aporte(self):
        serie = [(0.0, 100.0), (182 * DAY, 90.0), (365 * DAY, 200.0)]
        flows = [(0.0, -100.0), (182 * DAY, -100.0), (365 * DAY, 200.0)]
        twr = lg.time_weighted_return(serie, flows)
        mwr = lg.money_weighted_return(flows)
        assert twr is not None and mwr is not None
        assert twr != pytest.approx(mwr)

    def test_twr_com_serie_curta(self):
        assert lg.time_weighted_return([(0.0, 100.0)], []) is None

    def test_cash_flows_inclui_resgate_final(self):
        flows = lg.cash_flows([tx("btc", "buy", 1, 100, day=0)], final_value_usd=150.0, final_timestamp=DAY)
        assert flows[0][1] == -100.0
        assert flows[-1] == (DAY, 150.0)

    def test_cash_flows_sem_valor_final(self):
        flows = lg.cash_flows([tx("btc", "buy", 1, 100)])
        assert len(flows) == 1


class TestSummary:
    def test_campos_principais(self):
        transacoes = [
            tx("btc", "buy", 1, 100, day=0),
            tx("btc", "sell", 0.5, 200, day=180),
        ]
        resumo = lg.summary(transacoes, {"btc": 300.0})
        assert resumo["transactions"] == 2
        assert resumo["assets"] == 1
        assert resumo["realized_pnl_usd"] == pytest.approx(50.0)
        assert resumo["current_value_usd"] == pytest.approx(150.0)
        assert resumo["unrealized_pnl_usd"] == pytest.approx(100.0)
        assert resumo["total_pnl_usd"] == pytest.approx(150.0)

    def test_sem_cotacao_marca_none_em_vez_de_zero(self):
        resumo = lg.summary([tx("btc", "buy", 1, 100)], {})
        assert resumo["current_value_usd"] is None
        assert resumo["unrealized_pnl_usd"] is None

    def test_livro_vazio(self):
        resumo = lg.summary([], {})
        assert resumo["transactions"] == 0
        assert resumo["realized_pnl_usd"] == 0.0

    def test_valores_finitos(self):
        resumo = lg.summary([tx("btc", "buy", 1, 100, day=0)], {"btc": 120.0})
        for chave, valor in resumo.items():
            if isinstance(valor, float):
                assert math.isfinite(valor), chave


class TestMigracao:
    def test_usa_entry_price_quando_existe(self):
        carteira = {"btc": {"quantity": 2.0, "entry_price_usd": 50.0}}
        transacoes = lg.seed_from_portfolio(carteira, {"btc": 100.0}, timestamp=0)
        assert transacoes[0].price_usd == 50.0
        assert transacoes[0].quantity == 2.0

    def test_cai_para_a_cotacao_atual_sem_entry_price(self):
        # Caso do portfolio.json real: nenhum ativo tinha base de custo.
        # O PnL nasce em zero, o que e honesto — a base real e desconhecida.
        transacoes = lg.seed_from_portfolio({"btc": {"quantity": 1.0}}, {"btc": 64000.0}, timestamp=0)
        assert transacoes[0].price_usd == 64000.0

    def test_ignora_sem_quantidade_ou_sem_preco(self):
        carteira = {"a": {"quantity": 0}, "b": {"quantity": 1}}
        assert lg.seed_from_portfolio(carteira, {}, timestamp=0) == []

    def test_migracao_preserva_o_valor_total(self):
        carteira = {"btc": {"quantity": 0.015}, "eth": {"quantity": 0.0666}}
        precos = {"btc": 64251.0, "eth": 1856.4}
        holdings = lg.build_holdings(lg.seed_from_portfolio(carteira, precos, timestamp=0))
        total = sum(h.quantity * precos[a] for a, h in holdings.items())
        assert total == pytest.approx(0.015 * 64251.0 + 0.0666 * 1856.4)

    def test_assets_in_inclui_zerados(self):
        transacoes = [tx("btc", "buy", 1, 100, day=0), tx("btc", "sell", 1, 100, day=1)]
        assert lg.assets_in(transacoes) == ["btc"]
