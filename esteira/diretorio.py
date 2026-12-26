"""Cliente do diretório da empresa. Todo acesso passa pelo servidor MCP."""

import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from esteira.config import URL_DIRETORIO


class DiretorioIndisponivel(Exception):
    """O servidor MCP não respondeu. O nó que chamou tenta de novo."""


class Diretorio:
    def __init__(self, url: str = URL_DIRETORIO) -> None:
        self._url = url

    async def times(self) -> list[dict[str, Any]]:
        return (await self._chamar("listar_times"))["times"]

    async def cargos_e_niveis(self) -> tuple[list[dict[str, Any]], list[str]]:
        resposta = await self._chamar("listar_cargos")
        return resposta["cargos"], resposta["niveis"]

    async def time(self, nome_ou_id: str) -> dict[str, Any] | None:
        return self._encontrado(await self._chamar("consultar_time", nome_ou_id=nome_ou_id))

    async def colaborador(self, nome_ou_email: str) -> dict[str, Any] | None:
        return self._encontrado(await self._chamar("consultar_colaborador", nome_ou_email=nome_ou_email))

    @staticmethod
    def _encontrado(resposta: dict[str, Any]) -> dict[str, Any] | None:
        return resposta if resposta["encontrado"] else None

    async def _chamar(self, ferramenta: str, **argumentos: str) -> dict[str, Any]:
        resultado = None
        try:
            async with streamablehttp_client(self._url) as (leitura, escrita, _):
                async with ClientSession(leitura, escrita) as sessao:
                    await sessao.initialize()
                    resultado = await sessao.call_tool(ferramenta, argumentos)
        except Exception as erro:  # o cliente MCP embrulha a causa num ExceptionGroup
            raise DiretorioIndisponivel(f"falha ao chamar {ferramenta} no diretório: {erro!r}") from erro
        # O cliente MCP pode engolir uma interrupção e sair do bloco sem resultado.
        if resultado is None or resultado.isError:
            raise DiretorioIndisponivel(f"{ferramenta} não trouxe resultado: {resultado and resultado.content}")
        return json.loads(resultado.content[0].text)
