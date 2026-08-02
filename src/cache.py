"""cache.py — cache em JSON com TTL e assinatura.

Objetivo original: reduzir chamadas a serviços gratuitos (CoinGecko / RSS).

Dois problemas que este módulo passou a resolver:

1. **Assinatura.** O cache antigo só olhava o TTL. Ao adicionar um ativo novo
   na carteira, o app continuava servindo o payload antigo por até 5 minutos —
   sem preço para o ativo recém-cadastrado e sem nenhum aviso. Agora o cache
   guarda a assinatura do que foi pedido (ids + moedas) e se invalida sozinho
   quando o pedido muda.

2. **Falha de rede.** Se ``fetch_fn`` levantava exceção, ela subia até o
   Streamlit e derrubava a página inteira. Agora, havendo cache antigo, ele é
   servido como fallback (marcado como stale).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from config import settings
from src.storage import read_json, write_json

# Mantido para compatibilidade; resolvido de forma preguiçosa em `_path`.
CACHE_DIR = settings.DATA_DIR

_SIGNATURE_KEY = "_signature"
_TIMESTAMP_KEY = "timestamp"


def _path(name: str) -> Path:
    return settings.data_path(name)


def _now() -> datetime:
    # `datetime.utcnow()` é deprecado a partir do Python 3.12 e devolve um
    # datetime ingênuo, que não pode ser comparado com um datetime com tz.
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(ts: str) -> datetime:
    """Interpreta o timestamp do cache, com ou sem sufixo Z, sempre como UTC."""
    text = str(ts).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1]
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def make_signature(payload: Any) -> str:
    """Hash estável de um objeto qualquer, usado como identidade do cache.

    ``sort_keys`` garante que ``["btc","eth"]`` e ``["eth","btc"]`` só gerem
    assinaturas diferentes se a ordem realmente importar para quem chamou.
    """
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def load_cache(name: str) -> Dict[str, Any]:
    """Lê o payload do cache; ausente ou corrompido devolve ``{}``."""
    data = read_json(_path(name), default={})
    return data if isinstance(data, dict) else {}


def save_cache(name: str, payload: Dict[str, Any]) -> None:
    """Grava o payload do cache atomicamente."""
    write_json(_path(name), payload)


def clear_cache(name: str) -> bool:
    """Apaga o arquivo de cache. Devolve True se havia algo para apagar.

    Substitui o truque antigo de gravar ``{"timestamp": "1970-01-01T00:00:00Z"}``,
    que deixava um payload sem a chave ``prices`` — e qualquer leitor que
    confiasse no cache antes do refetch encontrava um dicionário vazio.
    """
    path = _path(name)
    if not path.exists():
        return False
    path.unlink()
    return True


def cache_age_seconds(name: str) -> Optional[float]:
    """Idade do cache em segundos, ou ``None`` se não houver timestamp válido."""
    ts = load_cache(name).get(_TIMESTAMP_KEY)
    if not ts:
        return None
    try:
        return (_now() - _parse_iso(ts)).total_seconds()
    except (ValueError, TypeError):
        return None


def is_cache_valid(
    name: str, ttl_seconds: int, signature: Optional[str] = None
) -> bool:
    """True se o cache está dentro do TTL **e** a assinatura confere."""
    data = load_cache(name)
    ts = data.get(_TIMESTAMP_KEY)
    if not ts:
        return False
    try:
        age = _now() - _parse_iso(ts)
    except (ValueError, TypeError):
        return False
    if age >= timedelta(seconds=ttl_seconds):
        return False
    if signature is not None and data.get(_SIGNATURE_KEY) != signature:
        return False
    return True


def get_or_update(
    name: str,
    ttl_seconds: int,
    fetch_fn: Callable[[], Any],
    signature: Optional[str] = None,
) -> Tuple[Dict[str, Any], bool]:
    """Devolve ``(payload, from_cache)``.

    Ordem de decisão:
      1. cache fresco e com assinatura compatível  -> devolve o cache
      2. senão, chama ``fetch_fn`` e grava o resultado
      3. se ``fetch_fn`` falhar mas existir cache antigo -> devolve o antigo
         (``from_cache=True``); use :func:`cache_age_seconds` para avisar o
         usuário de que o dado está velho
      4. se falhar e não houver nada em cache -> propaga a exceção
    """
    if is_cache_valid(name, ttl_seconds, signature):
        return load_cache(name), True

    try:
        payload = fetch_fn()
    except Exception:
        stale = load_cache(name)
        if stale:
            return stale, True
        raise

    payload = dict(payload) if isinstance(payload, dict) else {"data": payload}
    payload[_TIMESTAMP_KEY] = _now_iso()
    if signature is not None:
        payload[_SIGNATURE_KEY] = signature

    save_cache(name, payload)
    return payload, False
