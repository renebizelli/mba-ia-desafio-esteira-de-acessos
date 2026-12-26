"""A API da esteira, em http://localhost:8000."""

import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from google.adk.models import BaseLlm
from google.adk.sessions import DatabaseSessionService
from pydantic import BaseModel, Field

from esteira import config
from esteira.agente import criar_modelo
from esteira.diretorio import Diretorio
from esteira.repositorio import Repositorio
from esteira.servico import Esteira, PedidoInexistente, PendenciaInexistente, RespostaInvalida
from esteira.sistemas import TEMPO_LIMITE_S
from esteira.workflow import criar_workflow


class NovoPedido(BaseModel):
    texto: str = Field(min_length=1)


class NovaResposta(BaseModel):
    pendencia_id: str
    resposta: dict[str, Any]


def criar_api(modelo: BaseLlm) -> FastAPI:
    @asynccontextmanager
    async def ciclo_de_vida(api: FastAPI) -> AsyncIterator[None]:
        repo = Repositorio()
        sessoes = DatabaseSessionService(f"sqlite+aiosqlite:///{config.CAMINHO_SESSOES.as_posix()}")
        async with httpx.AsyncClient(base_url=config.URL_SISTEMAS, timeout=TEMPO_LIMITE_S) as http:
            api.state.esteira = Esteira(criar_workflow(modelo, repo, http, Diretorio()), repo, sessoes)
            yield
        await sessoes.close()
        repo.fechar()

    api = FastAPI(title="Esteira de acessos da Nimbus", lifespan=ciclo_de_vida)

    def esteira() -> Esteira:
        return api.state.esteira

    @api.post("/pedidos", status_code=201)
    async def abrir_pedido(corpo: NovoPedido) -> dict[str, Any]:
        return await esteira().abrir(corpo.texto)

    @api.post("/pedidos/{pedido_id}/respostas")
    async def responder_pendencia(pedido_id: str, corpo: NovaResposta) -> dict[str, Any]:
        return await esteira().responder(pedido_id, corpo.pendencia_id, corpo.resposta)

    @api.get("/pedidos/{pedido_id}")
    async def consultar_pedido(pedido_id: str) -> dict[str, Any]:
        return esteira().consultar(pedido_id)

    @api.get("/pedidos/{pedido_id}/trilha")
    async def consultar_trilha(pedido_id: str) -> list[dict[str, Any]]:
        return esteira().trilha(pedido_id)

    @api.exception_handler(PedidoInexistente)
    async def pedido_inexistente(_: Request, __: PedidoInexistente) -> JSONResponse:
        return JSONResponse({"erro": "pedido não encontrado"}, 404)

    @api.exception_handler(PendenciaInexistente)
    async def pendencia_inexistente(_: Request, __: PendenciaInexistente) -> JSONResponse:
        return JSONResponse({"erro": "não existe pendência aberta com esse id nesse pedido"}, 409)

    @api.exception_handler(RespostaInvalida)
    async def resposta_invalida(_: Request, erro: RespostaInvalida) -> JSONResponse:
        return JSONResponse({"erro": str(erro)}, 422)

    return api


def main() -> None:
    if not os.environ.get("GOOGLE_API_KEY"):
        sys.exit("Falta a variável GOOGLE_API_KEY. Copie o .env.example para .env e preencha a chave.")
    print(f"Esteira de acessos em http://localhost:{config.PORTA} com o modelo {config.MODELO}")
    uvicorn.run(criar_api(criar_modelo(config.MODELO)), host=config.HOST, port=config.PORTA)


if __name__ == "__main__":
    main()
