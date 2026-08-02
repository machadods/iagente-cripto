"""knowledge.py — base de conhecimento sobre os ativos.

O arquivo ``data/knowledge_base.json`` existia no projeto desde o início e
**nunca era lido** — só havia uma constante com o nome do arquivo em
``settings.py``. Eram três ativos descritos que jamais apareceram na tela.

Aqui ele passa a alimentar a aba Carteira: descrição, riscos conhecidos e
perfil de cada moeda, ao lado da posição.

O conteúdo é editorial e estático de propósito. Não é preço, não é previsão, e
não vem de LLM — é contexto escrito por gente, do tipo que não muda toda semana.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from config import settings
from src.storage import read_json

Entry = Dict[str, Any]


def load_knowledge_base(path=None) -> Dict[str, Entry]:
    """Lê a base. Arquivo ausente ou corrompido devolve ``{}``."""
    target = path if path is not None else settings.data_path(settings.KNOWLEDGE_BASE_FILENAME)
    raw = read_json(target, default={})
    if not isinstance(raw, dict):
        return {}

    out: Dict[str, Entry] = {}
    for asset, entry in raw.items():
        key = str(asset).strip().lower()
        if key and isinstance(entry, dict):
            out[key] = entry
    return out


def describe(asset: str, knowledge: Optional[Dict[str, Entry]] = None) -> Optional[Entry]:
    """Devolve a entrada normalizada de um ativo, ou ``None`` se não houver.

    ``None`` é deliberado: um ativo sem verbete simplesmente não mostra a seção,
    em vez de exibir um bloco vazio ou um texto genérico inventado.
    """
    base = load_knowledge_base() if knowledge is None else knowledge
    entry = base.get(str(asset or "").strip().lower())
    if not entry:
        return None

    riscos = entry.get("riscos")
    if isinstance(riscos, str):
        riscos = [riscos]
    elif not isinstance(riscos, list):
        riscos = []

    return {
        "descricao": str(entry.get("descricao") or "").strip(),
        "riscos": [str(r).strip() for r in riscos if str(r).strip()],
        "perfil": str(entry.get("perfil") or "").strip(),
    }


def coverage(assets: List[str], knowledge: Optional[Dict[str, Entry]] = None) -> Dict[str, bool]:
    """Quais ativos da carteira têm verbete. Útil para saber o que falta escrever."""
    base = load_knowledge_base() if knowledge is None else knowledge
    return {asset: str(asset).strip().lower() in base for asset in assets or []}


def missing(assets: List[str], knowledge: Optional[Dict[str, Entry]] = None) -> List[str]:
    """Ativos da carteira sem verbete na base."""
    return sorted(a for a, has in coverage(assets, knowledge).items() if not has)
