"""id_resolver.py — normaliza o que o usuário digita para um id CoinGecko.

Problema real: a API espera o **id** ("ethereum"), não o ticker ("ETH") nem uma
grafia aproximada ("etherum"). E, pior, ids inexistentes não geram erro — a
CoinGecko simplesmente os omite da resposta, então o ativo aparece sem preço e
sem explicação.

Estratégia:
  1. normalização básica (minúsculas, trim, espaços -> hífen)
  2. mapa de apelidos (tickers e erros de digitação comuns)
  3. fallback: devolve como veio, e o app avisa se não vier cotação
"""
from __future__ import annotations

import re
from typing import Dict, Optional

# Ticker/apelido -> id oficial CoinGecko.
_ALIASES: Dict[str, str] = {
    # Bitcoin
    "btc": "bitcoin",
    "bit": "bitcoin",
    "bitcon": "bitcoin",
    "bitcoim": "bitcoin",
    # Ethereum
    "eth": "ethereum",
    "ether": "ethereum",
    "etherum": "ethereum",
    "ethreum": "ethereum",
    "etherium": "ethereum",
    # Layer 1 / majors
    "sol": "solana",
    "bnb": "binancecoin",
    "binance": "binancecoin",
    "ada": "cardano",
    "xrp": "ripple",
    "dot": "polkadot",
    "ksm": "kusama",
    "avax": "avalanche-2",
    "avalanche": "avalanche-2",
    "atom": "cosmos",
    "near": "near",
    "algo": "algorand",
    "trx": "tron",
    "ton": "the-open-network",
    "apt": "aptos",
    "sui": "sui",
    "icp": "internet-computer",
    "xlm": "stellar",
    "hbar": "hedera-hashgraph",
    # Polygon: "polygon" NÃO é um id válido — a API devolve vazio em silêncio.
    # MATIC (legado) é "matic-network"; POL (novo token) é outro id.
    "matic": "matic-network",
    "polygon": "matic-network",
    "pol": "polygon-ecosystem-token",
    # DeFi / infra
    "link": "chainlink",
    "uni": "uniswap",
    "aave": "aave",
    "mkr": "maker",
    "ldo": "lido-dao",
    "arb": "arbitrum",
    "op": "optimism",
    "inj": "injective-protocol",
    "rndr": "render-token",
    "render": "render-token",
    "grt": "the-graph",
    "fil": "filecoin",
    # Memecoins
    "doge": "dogecoin",
    "shib": "shiba-inu",
    "pepe": "pepe",
    "wif": "dogwifcoin",
    # Stablecoins e wrapped
    "usdt": "tether",
    "usdc": "usd-coin",
    "dai": "dai",
    "wbtc": "wrapped-bitcoin",
    "steth": "staked-ether",
}

# Ids CoinGecko são minúsculos, alfanuméricos e separados por hífen.
_VALID_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_coingecko_id(raw: Optional[str]) -> str:
    """Converte a entrada do usuário no id CoinGecko mais provável.

    Devolve ``""`` para entrada vazia. Nunca levanta.
    """
    text = (raw or "").strip().lower()
    if not text:
        return ""

    # Colapsa espaços/underscores múltiplos em um único hífen.
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    if not text:
        return ""

    return _ALIASES.get(text, text)


def looks_like_valid_id(candidate: Optional[str]) -> bool:
    """Checagem de formato (offline), não de existência.

    Serve para pegar erros grosseiros — "BTC/USD", "bitcoin!" — antes de gastar
    uma chamada de API que voltaria vazia sem explicar o motivo.
    """
    text = (candidate or "").strip()
    return bool(text) and bool(_VALID_ID.match(text))


def known_aliases() -> Dict[str, str]:
    """Cópia do mapa de apelidos (útil para UI de ajuda e para os testes)."""
    return dict(_ALIASES)
