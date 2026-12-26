"""Garantia 1: a lista de acessos sai de `dados/politica.json`, em código.

Nada aqui recebe saída do modelo além do time e do nível, que chegam já
conferidos no diretório.
"""

import json
from pathlib import Path
from typing import Any

from esteira.config import CAMINHO_POLITICA

EMAIL, GITHUB, CHAT, NUVEM = "email", "github", "chat", "nuvem"
SISTEMAS = (EMAIL, GITHUB, CHAT, NUVEM)
RECURSO_EMAIL = "conta"

# Chave usada na política para os recursos de cada sistema.
_CHAVES = {GITHUB: "times_github", CHAT: "canais", NUVEM: "papeis_nuvem"}

Recursos = dict[str, list[str]]


class PoliticaIncompleta(Exception):
    """O time ou o nível existe no diretório, mas a política não o descreve."""


def carregar_politica(caminho: Path = CAMINHO_POLITICA) -> dict[str, Any]:
    return json.loads(caminho.read_text(encoding="utf-8"))


def _recursos(bloco: dict[str, Any], sistema: str) -> list[str]:
    if sistema == EMAIL:
        return [RECURSO_EMAIL] if bloco.get("email") else []
    return bloco.get(_CHAVES[sistema], [])


def calcular_acessos(politica: dict[str, Any], time: str, nivel: str) -> tuple[Recursos, Recursos]:
    """Soma os blocos `todos`, do time e do nível, e separa (comuns, sensíveis)."""
    if time not in politica["por_time"] or nivel not in politica["por_nivel"]:
        raise PoliticaIncompleta(f"a política não descreve o time {time!r} com o nível {nivel!r}")
    blocos = (politica["todos"], politica["por_time"][time], politica["por_nivel"][nivel])
    comuns: Recursos = {}
    sensiveis: Recursos = {}
    for sistema in SISTEMAS:
        previstos = list(dict.fromkeys(r for bloco in blocos for r in _recursos(bloco, sistema)))
        marcados = _recursos(politica.get("sensiveis", {}), sistema)
        comuns[sistema] = [r for r in previstos if r not in marcados]
        sensiveis[sistema] = [r for r in previstos if r in marcados]
    return comuns, sensiveis


def recursos_conhecidos(politica: dict[str, Any], sistema: str) -> list[str]:
    """Todo recurso do sistema citado em qualquer bloco da política."""
    blocos = [
        politica["todos"],
        *politica["por_time"].values(),
        *politica["por_nivel"].values(),
        politica.get("sensiveis", {}),
    ]
    return list(dict.fromkeys(r for bloco in blocos for r in _recursos(bloco, sistema)))
