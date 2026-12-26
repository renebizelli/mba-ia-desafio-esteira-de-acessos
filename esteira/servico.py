"""Liga o contrato da API ao Runner do ADK."""

import logging
import uuid
from typing import Any

from google.adk.apps import App
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService
from google.adk.workflow import Workflow
from google.genai import types

from esteira.config import APP, USUARIO
from esteira.repositorio import Repositorio
from esteira.trilha import PERGUNTA, TrilhaPlugin, pendencia_do_evento

logger = logging.getLogger(__name__)


class PedidoInexistente(Exception):
    pass


class PendenciaInexistente(Exception):
    pass


class RespostaInvalida(Exception):
    pass


class Esteira:
    def __init__(self, workflow: Workflow, repo: Repositorio, sessoes: BaseSessionService) -> None:
        self._repo = repo
        self._sessoes = sessoes
        app = App(name=APP, root_agent=workflow, plugins=[TrilhaPlugin(repo)])
        self._runner = Runner(app=app, session_service=sessoes)

    async def abrir(self, texto: str) -> dict[str, Any]:
        pedido_id = uuid.uuid4().hex  # também é o id da sessão do ADK
        await self._sessoes.create_session(
            app_name=APP, user_id=USUARIO, session_id=pedido_id, state={"texto": texto}
        )
        self._repo.abrir_pedido(pedido_id)
        return await self._rodar(pedido_id, types.Part(text=texto))

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: dict[str, Any]) -> dict[str, Any]:
        pendencia = self.consultar(pedido_id)["pendencia"]
        if pendencia is None or pendencia["id"] != pendencia_id:
            raise PendenciaInexistente
        limpa = _validar(pendencia["tipo"], resposta)
        if not self._repo.baixar_pendencia(pedido_id, pendencia_id):
            raise PendenciaInexistente
        # Um cliente responde a um RequestInput com um FunctionResponse de mesmo id e nome.
        retorno = types.FunctionResponse(id=pendencia_id, name=PERGUNTA, response=limpa)
        return await self._rodar(pedido_id, types.Part(function_response=retorno))

    def consultar(self, pedido_id: str) -> dict[str, Any]:
        pedido = self._repo.consultar(pedido_id)
        if pedido is None:
            raise PedidoInexistente
        return pedido

    def trilha(self, pedido_id: str) -> list[dict[str, Any]]:
        self.consultar(pedido_id)
        return self._repo.trilha(pedido_id)

    async def _rodar(self, pedido_id: str, parte: types.Part) -> dict[str, Any]:
        """Roda o grafo até concluir ou até só restar ramo esperando uma pessoa."""
        pendencia = None
        try:
            mensagem = types.Content(role="user", parts=[parte])
            async for evento in self._runner.run_async(
                user_id=USUARIO, session_id=pedido_id, new_message=mensagem
            ):
                pendencia = pendencia_do_evento(evento) or pendencia
        except Exception as erro:
            logger.exception("O pedido %s falhou", pedido_id)
            self._repo.anotar(pedido_id, "pedido_falhou", {"erro": type(erro).__name__, "mensagem": str(erro)})
            self._repo.encerrar_rodada(pedido_id, "falhou", None)
        else:
            self._repo.encerrar_rodada(pedido_id, "aguardando_resposta" if pendencia else "concluido", pendencia)
        return self.consultar(pedido_id)


def _validar(tipo: str, resposta: dict[str, Any]) -> dict[str, Any]:
    if tipo == "aprovacao":
        if not isinstance(resposta.get("aprovado"), bool):
            raise RespostaInvalida('esta pendência espera {"aprovado": true} ou {"aprovado": false}')
        return {"aprovado": resposta["aprovado"]}
    texto = resposta.get("texto")
    if not isinstance(texto, str) or not texto.strip():
        raise RespostaInvalida('esta pendência espera {"texto": "..."}')
    return {"texto": texto}
