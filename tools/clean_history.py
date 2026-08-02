"""Limpa artefatos de coleta do histórico (data/history.csv).

Contexto
--------
Versões anteriores do app gravavam um ponto no histórico mesmo quando a
CoinGecko respondia parcialmente (ou não respondia). O valor gravado era a soma
apenas dos ativos que voltaram — ou 0,00 — e a série ficava com quedas que nunca
aconteceram. No histórico de produção deste projeto isso produzia um máximo
drawdown de -80%, contra uma oscilação real da ordem de 10%.

O app já não gera pontos novos assim (só grava com cotação completa), mas as
linhas antigas continuam no arquivo e contaminam drawdown, VaR e Calmar.

Uso
---
Prévia (não escreve nada)::

    python tools/clean_history.py

Aplicar, com backup automático::

    python tools/clean_history.py --apply

O backup vai para ``data/history.csv.bak`` antes de qualquer escrita.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from src.history import read_history, _write_all  # noqa: E402
from src.metrics_quant import drop_anomalies, max_drawdown  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--apply",
        action="store_true",
        help="grava o arquivo limpo (por padrão só mostra a prévia)",
    )
    parser.add_argument(
        "--max-step",
        type=float,
        default=0.5,
        help="variação mínima contra os dois vizinhos para marcar um ponto (0.5 = 50%%)",
    )
    args = parser.parse_args(argv)

    path = settings.data_path(settings.HISTORY_FILENAME)
    if not path.exists():
        print(f"Nada a fazer: {path} não existe.")
        return 0

    rows = read_history()
    # Valores <= 0 são falha de coleta pura (API sem responder): fora de qualquer
    # análise. O despiking cuida do resto.
    sem_zeros = [point for point in rows if point[1] > 0]
    zeros = len(rows) - len(sem_zeros)

    limpo, anomalies = drop_anomalies(sem_zeros, max_step=args.max_step)

    print(f"Arquivo:  {path}")
    print(f"Pontos:   {len(rows)}")
    print(f"Drawdown atual: {(max_drawdown(rows) or 0.0) * 100:.2f}%")
    print()

    if not anomalies and not zeros:
        print("Nenhum artefato detectado. Nada a limpar.")
        return 0

    if zeros:
        print(f"{zeros} linha(s) com V = 0 (coleta falhou por completo).")

    if anomalies:
        print(f"{len(anomalies)} ponto(s) suspeito(s):")
        for item in anomalies:
            quando = datetime.fromtimestamp(item["t"]).strftime("%Y-%m-%d %H:%M:%S")
            print(
                f"  {quando}  V = {item['value']:>10,.2f}  "
                f"(desvia {item['drop_pct']:+.1f}% dos dois vizinhos)"
            )

    print()
    print(f"Depois da limpeza: {len(limpo)} pontos")
    print(f"Drawdown recalculado: {(max_drawdown(limpo) or 0.0) * 100:.2f}%")

    if not args.apply:
        print()
        print("Prévia apenas. Rode de novo com --apply para gravar.")
        return 0

    backup = path.with_suffix(path.suffix + ".bak")
    shutil.copy2(path, backup)
    _write_all(path, limpo)
    print()
    print(f"Gravado. Backup do original em: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
