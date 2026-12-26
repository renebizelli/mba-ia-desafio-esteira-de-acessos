"""Plugin que registra na trilha o que passa pelo Runner: perguntas, respostas e falhas.

O pedido extraído é anotado em `conferir_pedido` e cada chamada HTTP em
`Transporte.chamar`, porque nenhum dos dois chega ao plugin de forma confiável.
"""

from typing import Any

from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.plugins import BasePlugin
from google.genai import types

from esteira.repositorio import Repositorio

PERGUNTA = "adk_request_input"
_ETAPA_DA_PERGUNTA = {"dado_faltante": "pergunta_ao_rh", "aprovacao": "aprovacao_solicitada"}


def pendencia_do_evento(evento: Event) -> dict[str, Any] | None:
    """Traduz o `RequestInput` de um nó para a pendência do contrato da API."""
    for chamada in evento.get_function_calls():
        if chamada.name == PERGUNTA:
            return {"id": chamada.id, **chamada.args["payload"], "mensagem": chamada.args["message"]}
    return None


class TrilhaPlugin(BasePlugin):
    def __init__(self, repo: Repositorio) -> None:
        super().__init__(name="trilha")
        self._repo = repo

    async def on_user_message_callback(
        self, *, invocation_context: InvocationContext, user_message: types.Content
    ) -> None:
        pedido_id = invocation_context.session.id
        for parte in user_message.parts or []:
            if parte.text:
                self._repo.anotar(pedido_id, "pedido_recebido", {"texto": parte.text})
            elif parte.function_response:
                resposta = parte.function_response.response
                etapa = "decisao_do_gestor" if "aprovado" in resposta else "resposta_do_rh"
                self._repo.anotar(pedido_id, etapa, {"pendencia_id": parte.function_response.id, **resposta})

    async def on_event_callback(self, *, invocation_context: InvocationContext, event: Event) -> None:
        pedido_id = invocation_context.session.id
        if pendencia := pendencia_do_evento(event):
            self._repo.anotar(pedido_id, _ETAPA_DA_PERGUNTA[pendencia["tipo"]], pendencia)
        elif event.error_code:
            detalhe = {"no": event.node_info.path, "erro": event.error_code, "mensagem": event.error_message}
            self._repo.anotar(pedido_id, "falha_no_passo", detalhe)
