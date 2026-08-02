"""Fixtures compartilhadas.

Ponto central: **nenhum teste toca a pasta `data/` real**. A fixture
`isolated_data_dir` redireciona `settings.DATA_DIR` para um tmp_path e é
aplicada automaticamente, então mesmo um teste que esqueça de pedir isolamento
não consegue sobrescrever a carteira do usuário.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Aponta a pasta de dados para um diretório temporário por teste.

    Os módulos resolvem o caminho via `settings.data_path()` na hora da chamada,
    então este monkeypatch atinge cache, histórico, carteira e uso da IA de uma
    vez só.
    """
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(settings, "DATA_DIR", data_dir)
    return data_dir


@pytest.fixture
def sample_values():
    """Carteira de exemplo: 50% / 30% / 20%."""
    return {"bitcoin": 500.0, "ethereum": 300.0, "solana": 200.0}


@pytest.fixture
def flat_history():
    """Série sem variação: volatilidade zero, drawdown zero."""
    return [(float(i * 3600), 1000.0) for i in range(10)]


@pytest.fixture
def rising_history():
    """Série crescente, amostrada de hora em hora."""
    return [(float(i * 3600), 1000.0 * (1.01**i)) for i in range(24)]


@pytest.fixture
def volatile_history():
    """Série com pico e queda — produz drawdown mensurável."""
    values = [100.0, 110.0, 120.0, 90.0, 95.0, 130.0, 100.0, 105.0]
    return [(float(i * 86400), v) for i, v in enumerate(values)]


class FakeResponse:
    """Resposta HTTP mínima para dublar `requests`."""

    def __init__(self, status_code=200, json_data=None, text="", headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = text or ""
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("sem corpo JSON")
        return self._json

    @property
    def content(self):
        return self.text.encode("utf-8")


@pytest.fixture
def fake_response():
    return FakeResponse
