"""ai.py — chat opcional via OpenRouter (o app funciona 100% offline sem ele).

Sem ``OPENROUTER_API_KEY`` no .env, todas as funções devolvem uma mensagem local
e nada é chamado pela rede. Com a chave, aplica-se um limite diário de chamadas
para o custo não escapar.

A IA aqui **não** calcula métricas: ela apenas interpreta o estado que o app já
computou. Isso é deliberado — número inventado por LLM não entra em tela de
carteira.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional

import requests

from config import settings
from src.storage import read_json, write_json

# Mantidos para compatibilidade com imports antigos. A leitura "de verdade"
# acontece em `settings`, que é a fonte única de configuração.
OPENROUTER_API_KEY = settings.OPENROUTER_API_KEY
OPENROUTER_MODEL = settings.OPENROUTER_MODEL

OFFLINE_MESSAGE = (
    "Chat em modo OFFLINE (sem OPENROUTER_API_KEY no .env).\n\n"
    "O app continua calculando métricas e mostrando notícias normalmente.\n"
    "Para habilitar o chat, crie um .env com OPENROUTER_API_KEY."
)


def _usage_path() -> Path:
    return settings.data_path(settings.USAGE_STATS_FILENAME)


def _today_key(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")


def _load_usage() -> Dict[str, int]:
    raw = read_json(_usage_path(), default={})
    if not isinstance(raw, dict):
        return {}
    usage: Dict[str, int] = {}
    for day, count in raw.items():
        try:
            usage[str(day)] = int(count)
        except (TypeError, ValueError):
            continue
    return usage


def _prune_usage(usage: Dict[str, int], now: Optional[datetime] = None) -> Dict[str, int]:
    """Descarta dias antigos para o arquivo não crescer para sempre."""
    retention = settings.AI_USAGE_RETENTION_DAYS
    if retention <= 0:
        return usage
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=retention)).strftime(
        "%Y-%m-%d"
    )
    return {day: count for day, count in usage.items() if day >= cutoff}


def is_ai_enabled() -> bool:
    """True se existe chave configurada (não garante que a chave é válida)."""
    return bool(settings.OPENROUTER_API_KEY)


def calls_today(now: Optional[datetime] = None) -> int:
    """Quantas chamadas à IA já foram feitas hoje (UTC)."""
    return int(_load_usage().get(_today_key(now), 0))


def remaining_calls(
    max_calls_per_day: Optional[int] = None, now: Optional[datetime] = None
) -> int:
    """Chamadas restantes no dia, nunca negativo."""
    limit = settings.AI_MAX_CALLS_PER_DAY if max_calls_per_day is None else max_calls_per_day
    return max(0, int(limit) - calls_today(now))


def _can_call_ai(max_calls_per_day: int, now: Optional[datetime] = None) -> bool:
    return calls_today(now) < int(max_calls_per_day)


def _inc_call(now: Optional[datetime] = None) -> None:
    usage = _prune_usage(_load_usage(), now)
    day = _today_key(now)
    usage[day] = int(usage.get(day, 0)) + 1
    write_json(_usage_path(), usage)


def _redact(text: str) -> str:
    """Remove segredos de um texto antes de mostrá-lo na tela.

    Provedores de LLM às vezes ecoam o request inteiro no corpo do erro,
    incluindo o header ``Authorization``. Essa mensagem vai direto para a UI e
    pode acabar num screenshot ou num relatório de bug.
    """
    out = text
    key = settings.OPENROUTER_API_KEY
    if key:
        out = out.replace(key, "***")
    # Pega também chaves de terceiros que apareçam no eco do provedor.
    return re.sub(r"\b(sk|CG)-[A-Za-z0-9_\-]{4,}", "***", out)


def _describe_http_error(response: requests.Response) -> str:
    """Mensagem de erro útil, sem vazar a chave de API."""
    snippet = _redact((response.text or "")[:200]).replace("\n", " ").strip()
    hints = {
        401: "chave OPENROUTER_API_KEY inválida ou expirada",
        402: "créditos insuficientes na OpenRouter",
        404: f"modelo '{settings.OPENROUTER_MODEL}' não encontrado",
        429: "rate limit da OpenRouter atingido",
    }
    hint = hints.get(response.status_code, "")
    parts = [f"HTTP {response.status_code}"]
    if hint:
        parts.append(hint)
    if snippet:
        parts.append(f"detalhe: {snippet}")
    return " — ".join(parts)


def ask_ai(
    system_prompt: str,
    user_prompt: str,
    max_calls_per_day: Optional[int] = None,
    temperature: float = 0.2,
    timeout: Optional[float] = None,
    session: Optional[requests.Session] = None,
) -> str:
    """Pergunta à IA e devolve o texto da resposta.

    Nunca levanta exceção: qualquer falha vira uma string explicativa, porque
    quem chama é a UI e um traceback derrubaria a página.

    O contador diário só é incrementado quando a resposta chega — falha de rede
    não consome cota do usuário.
    """
    if not is_ai_enabled():
        return OFFLINE_MESSAGE

    limit = settings.AI_MAX_CALLS_PER_DAY if max_calls_per_day is None else max_calls_per_day
    limit = int(limit)

    if limit <= 0:
        return "Chamadas à IA desabilitadas (limite diário definido como 0)."

    if not _can_call_ai(limit):
        return (
            f"Limite diário de IA atingido ({calls_today()}/{limit} chamadas hoje).\n"
            "Isso é proposital para evitar consumo exagerado.\n"
            "Aumente o limite na interface ou volte amanhã (o contador zera à meia-noite UTC)."
        )

    if not (user_prompt or "").strip():
        return "Escreva uma pergunta antes de enviar."

    http = session or requests
    payload = {
        "model": settings.OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": float(temperature),
    }
    headers = {
        "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "X-Title": "IACrypto 5.0",
    }

    try:
        response = http.post(
            settings.BASE_URL_OPENROUTER,
            headers=headers,
            json=payload,
            timeout=settings.OPENROUTER_TIMEOUT if timeout is None else timeout,
        )
    except requests.RequestException as exc:
        return f"Erro de rede ao chamar a IA: {exc}"

    if response.status_code >= 400:
        return f"Erro ao chamar IA externa: {_describe_http_error(response)}"

    try:
        data = response.json()
        text = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        return f"Resposta inesperada da IA: {exc}"

    _inc_call()
    return str(text)
