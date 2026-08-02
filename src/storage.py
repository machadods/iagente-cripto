"""storage.py — utilitários de I/O compartilhados.

Todo arquivo de estado do app (carteira, cache, contador de uso da IA) era
gravado com um ``write_text`` direto. Se o processo morresse no meio da escrita
— e o Streamlit reinicia o script o tempo todo — o arquivo ficava truncado e o
JSON, irrecuperável.

Aqui centralizamos:
  - escrita atômica (tmp + ``os.replace``)
  - leitura de JSON que degrada para um default em vez de levantar exceção
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Union

PathLike = Union[str, Path]


def atomic_write_text(path: PathLike, text: str, encoding: str = "utf-8") -> None:
    """Grava `text` em `path` de forma atômica.

    Escreve num temporário na mesma pasta (mesmo volume, requisito do
    ``os.replace``), força o flush para disco e só então troca o arquivo final.
    Leitores concorrentes veem sempre a versão antiga ou a nova, nunca metade.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, p)
    except BaseException:
        # Não deixa lixo para trás se algo falhar no meio do caminho.
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_json(path: PathLike, default: Any = None) -> Any:
    """Lê um JSON. Arquivo ausente, ilegível ou corrompido devolve `default`.

    Nunca levanta: um cache corrompido não pode derrubar o app inteiro.
    """
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def write_json(path: PathLike, payload: Any) -> None:
    """Serializa `payload` como JSON legível e grava atomicamente."""
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def read_last_lines(path: PathLike, n: int, encoding: str = "utf-8") -> list[str]:
    """Devolve as últimas `n` linhas de um arquivo texto sem lê-lo inteiro.

    Usado pelo histórico: para descobrir o último ponto gravado não faz sentido
    percorrer um CSV que pode ter dezenas de milhares de linhas a cada rerun.
    """
    p = Path(path)
    if n <= 0 or not p.exists():
        return []

    chunk_size = 4096
    with p.open("rb") as f:
        f.seek(0, os.SEEK_END)
        end = f.tell()
        buf = b""
        # Lê de trás para frente até juntar linhas suficientes (ou chegar ao início).
        while end > 0 and buf.count(b"\n") <= n:
            step = min(chunk_size, end)
            end -= step
            f.seek(end)
            buf = f.read(step) + buf

    text = buf.decode(encoding, errors="replace")
    lines = text.splitlines()
    return lines[-n:] if len(lines) > n else lines
