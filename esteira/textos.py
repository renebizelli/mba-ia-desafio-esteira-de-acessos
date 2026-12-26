"""Comparação de textos em português, sem acento, caixa ou gênero."""

import re
import unicodedata

_LIGACOES = {"a", "o", "as", "os", "de", "do", "da", "dos", "das", "e", "em", "no", "na"}
_ABREVIACOES = {"jr": "junior", "pl": "pleno", "sr": "senior", "eng": "engenheiro"}


def sem_acentos(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def palavras(texto: str) -> list[str]:
    """Palavras significativas do texto, com as abreviações usuais expandidas."""
    achadas = re.findall(r"[a-z0-9]+", sem_acentos(texto))
    return [_ABREVIACOES.get(p, p) for p in achadas if p not in _LIGACOES]


def iguais(a: str, b: str) -> bool:
    """Mesma palavra, aceitando a variação de gênero (engenheira/engenheiro)."""
    if a == b:
        return True
    return len(a) == len(b) and len(a) > 3 and a[:-1] == b[:-1] and {a[-1], b[-1]} == {"a", "o"}


def mesma_sequencia(a: list[str], b: list[str]) -> bool:
    return len(a) == len(b) and all(iguais(x, y) for x, y in zip(a, b))


def contem_todas(texto: list[str], procuradas: list[str]) -> bool:
    return all(any(iguais(p, t) for t in texto) for p in procuradas)


def sem_sequencia(texto: list[str], trecho: list[str]) -> list[str]:
    """Remove do texto toda ocorrência seguida do trecho."""
    resto: list[str] = []
    i = 0
    while i < len(texto):
        if trecho and mesma_sequencia(texto[i : i + len(trecho)], trecho):
            i += len(trecho)
        else:
            resto.append(texto[i])
            i += 1
    return resto


def endereco_de_email(nome: str) -> str:
    """Primeiro nome e último sobrenome, em minúsculas e sem acentos."""
    partes = [re.sub(r"[^a-z0-9]", "", p) for p in sem_acentos(nome).split()]
    partes = [p for p in partes if p]
    return f"{partes[0]}.{partes[-1]}@nimbus.dev"
