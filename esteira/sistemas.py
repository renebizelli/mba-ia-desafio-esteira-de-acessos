"""Clientes dos quatro sistemas da Nimbus, com a mesma interface para todos.

Cada chamada HTTP vai para a trilha com o resultado. Um erro passageiro vira
`SistemaInstavel`, que é o que a política de repetição dos nós reconhece.
"""

from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from esteira.politica import CHAT, EMAIL, GITHUB, NUVEM, RECURSO_EMAIL

Anotar = Callable[[dict[str, Any]], None]

# Folga larga: desistir cedo de uma escrita lenta deixaria dúvida sobre o efeito.
TEMPO_LIMITE_S = 60


class SistemaInstavel(Exception):
    """Erro passageiro: o efeito da chamada é desconhecido até consultar."""


class ChamadaRecusada(Exception):
    """O sistema recusou a chamada. Repetir não resolve."""


class Transporte:
    """Faz a chamada, anota o resultado e classifica o erro."""

    def __init__(self, http: httpx.AsyncClient, sistema: str, anotar: Anotar) -> None:
        self._http = http
        self._sistema = sistema
        self._anotar = anotar

    async def chamar(
        self, metodo: str, caminho: str, recurso: str, aceitos: tuple[int, ...] = (), **opcoes: Any
    ) -> httpx.Response:
        chamada = {"sistema": self._sistema, "recurso": recurso, "metodo": metodo, "caminho": caminho}
        try:
            resposta = await self._http.request(metodo, caminho, **opcoes)
        except httpx.TransportError as erro:
            self._anotar({**chamada, "status": None, "resultado": f"sem resposta: {erro!r}"})
            raise SistemaInstavel(f"{self._sistema} não respondeu a {metodo} {caminho}") from erro
        ok = resposta.is_success or resposta.status_code in aceitos
        self._anotar({**chamada, "status": resposta.status_code, "resultado": "ok" if ok else "erro"})
        if ok:
            return resposta
        mensagem = f"{self._sistema} respondeu {resposta.status_code} a {metodo} {caminho}"
        if resposta.is_server_error or resposta.status_code in (408, 429):
            raise SistemaInstavel(mensagem)
        raise ChamadaRecusada(mensagem)


class Sistema(Protocol):
    async def presentes(self, email: str, recursos: list[str]) -> list[str]:
        """Quais acessos a pessoa tem agora, entre os recursos informados."""

    async def criar(self, email: str, recurso: str) -> None: ...

    async def remover(self, email: str, recurso: str) -> None: ...


class Email:
    def __init__(self, transporte: Transporte) -> None:
        self._t = transporte

    async def presentes(self, email: str, recursos: list[str]) -> list[str]:
        resposta = await self._t.chamar("GET", "/email/contas", RECURSO_EMAIL)
        return [RECURSO_EMAIL] if email in resposta.json()["contas"] else []

    async def criar(self, email: str, recurso: str) -> None:
        # 409 significa que a conta já existe, que é o estado desejado.
        await self._t.chamar("POST", "/email/contas", recurso, aceitos=(409,), json={"email": email})

    async def remover(self, email: str, recurso: str) -> None:
        await self._t.chamar("DELETE", f"/email/contas/{quote(email)}", recurso, aceitos=(404,))


class Github:
    def __init__(self, transporte: Transporte) -> None:
        self._t = transporte

    async def presentes(self, email: str, recursos: list[str]) -> list[str]:
        achados = []
        for time in recursos:
            resposta = await self._t.chamar("GET", f"/github/times/{quote(time)}/membros", time)
            if email in resposta.json()["membros"]:
                achados.append(time)
        return achados

    async def criar(self, email: str, recurso: str) -> None:
        await self._t.chamar("PUT", f"/github/times/{quote(recurso)}/membros/{quote(email)}", recurso)

    async def remover(self, email: str, recurso: str) -> None:
        await self._t.chamar("DELETE", f"/github/times/{quote(recurso)}/membros/{quote(email)}", recurso)


class Chat:
    def __init__(self, transporte: Transporte) -> None:
        self._t = transporte

    async def presentes(self, email: str, recursos: list[str]) -> list[str]:
        achados = []
        for canal in recursos:
            resposta = await self._t.chamar("GET", f"/chat/canais/{quote(canal)}/membros", canal)
            if any(r["email"] == email for r in resposta.json()["registros"]):
                achados.append(canal)
        return achados

    async def criar(self, email: str, recurso: str) -> None:
        # A chave depende só do acesso: toda tentativa do mesmo acesso usa a mesma.
        await self._t.chamar(
            "POST",
            f"/chat/canais/{quote(recurso)}/membros",
            recurso,
            json={"email": email},
            headers={"Idempotency-Key": f"esteira:{recurso}:{email}"},
        )

    async def remover(self, email: str, recurso: str) -> None:
        await self._t.chamar("DELETE", f"/chat/canais/{quote(recurso)}/membros/{quote(email)}", recurso)


class Nuvem:
    def __init__(self, transporte: Transporte) -> None:
        self._t = transporte

    async def _atribuicoes(self, email: str, recurso: str) -> list[dict[str, str]]:
        resposta = await self._t.chamar("GET", "/nuvem/papeis", recurso, params={"email": email})
        return resposta.json()["atribuicoes"]

    async def presentes(self, email: str, recursos: list[str]) -> list[str]:
        """Todos os papéis da pessoa: a listagem traz até os que a política não cita."""
        return list(dict.fromkeys(a["papel"] for a in await self._atribuicoes(email, "*")))

    async def criar(self, email: str, recurso: str) -> None:
        # Sem chave de idempotência: só é seguro logo depois de `presentes`.
        await self._t.chamar("POST", "/nuvem/papeis", recurso, json={"email": email, "papel": recurso})

    async def remover(self, email: str, recurso: str) -> None:
        for atribuicao in await self._atribuicoes(email, recurso):
            if atribuicao["papel"] == recurso:
                await self._t.chamar("DELETE", f"/nuvem/papeis/{quote(atribuicao['id'])}", recurso, aceitos=(404,))


CLIENTES: dict[str, Callable[[Transporte], Sistema]] = {
    EMAIL: Email,
    GITHUB: Github,
    CHAT: Chat,
    NUVEM: Nuvem,
}
