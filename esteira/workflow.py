"""O grafo da esteira.

START > preparar_leitura > ler_pedido (agente) > conferir_pedido
  perguntar    > perguntar_ao_rh > preparar_leitura ...
  admissao     > planejar_admissao > 4 nós criar_* em paralelo ------------> juntar_admissao > concluir
                                   > pedir_aprovacao > aplicar_decisao
                                       > 4 nós criar_*_sensivel em paralelo ^
  desligamento > planejar_desligamento > 4 nós revogar_* em paralelo > juntar_desligamento > concluir
"""

from typing import Any

import httpx
from google.adk import Context, Event, Workflow
from google.adk.events import EventActions, RequestInput
from google.adk.models import BaseLlm
from google.adk.workflow import START, FunctionNode, JoinNode, RetryConfig, node

from esteira.agente import PedidoLido, criar_agente
from esteira.conferencia import conferir
from esteira.diretorio import Diretorio, DiretorioIndisponivel
from esteira.politica import SISTEMAS, Recursos, calcular_acessos, carregar_politica, recursos_conhecidos
from esteira.provisionamento import garantir_acessos, revogar_acessos
from esteira.repositorio import Repositorio
from esteira.sistemas import CLIENTES, Sistema, SistemaInstavel, Transporte

# Insiste por alguns minutos num sistema fora do ar. Só erro passageiro repete.
INSISTIR = RetryConfig(
    max_attempts=40, initial_delay=0.5, backoff_factor=1.5, max_delay=5, jitter=0.2, exceptions=[SistemaInstavel]
)
INSISTIR_NO_DIRETORIO = RetryConfig(max_attempts=5, initial_delay=1, exceptions=[DiretorioIndisponivel])


def criar_workflow(modelo: BaseLlm, repo: Repositorio, http: httpx.AsyncClient, diretorio: Diretorio) -> Workflow:
    # --- Leitura e conferência ---

    @node
    async def preparar_leitura(ctx: Context, node_input: Any) -> str:
        """Monta a entrada do agente. Na volta de uma pergunta, soma a resposta do RH."""
        conversa = list(ctx.state.get("conversa", []))
        if ctx.state.get("pergunta_aberta"):
            conversa.append({"pergunta": ctx.state["pergunta_aberta"], "resposta": node_input["texto"]})
            ctx.state["conversa"] = conversa
            ctx.state["pergunta_aberta"] = None
        linhas = [f"Pedido do RH: {ctx.state['texto']}"]
        for turno in conversa:
            linhas += [f"Pergunta ao RH: {turno['pergunta']}", f"Resposta do RH: {turno['resposta']}"]
        return "\n".join(linhas)

    ler_pedido = criar_agente(modelo)

    @node(retry_config=INSISTIR_NO_DIRETORIO)
    async def conferir_pedido(ctx: Context, node_input: PedidoLido) -> Event:
        """Valida a leitura no diretório (MCP) e escolhe o caminho no grafo."""
        textos_do_rh = [ctx.state["texto"], *(t["resposta"] for t in ctx.state.get("conversa", []))]
        resultado = await conferir(node_input, textos_do_rh, ctx.state.get("pedido"), diretorio)
        repo.guardar_pedido(ctx.session.id, resultado.pedido)
        # A saída de um agente não passa pelo plugin como saída de nó: a trilha dela nasce aqui.
        repo.anotar(
            ctx.session.id,
            "pedido_extraido",
            {"lido_pelo_agente": node_input.model_dump(), "pedido": resultado.pedido, "falta": resultado.problemas},
        )
        ctx.state["pedido"] = resultado.pedido
        ctx.state["email"] = resultado.email
        ctx.state["gestor"] = resultado.gestor
        if resultado.problemas:
            ctx.state["pergunta_aberta"] = "Preciso de ajuda com o pedido: " + "; ".join(resultado.problemas) + "."
            return Event(actions=EventActions(route="perguntar"))
        return Event(actions=EventActions(route=resultado.pedido["tipo"]))

    @node
    async def perguntar_ao_rh(ctx: Context) -> RequestInput:
        """Pausa até o RH responder. Nada foi criado até aqui."""
        return RequestInput(message=ctx.state["pergunta_aberta"], payload={"tipo": "dado_faltante"})

    # --- Admissão ---

    @node
    async def planejar_admissao(ctx: Context) -> dict[str, Recursos]:
        """Garantia 1: aplica a política em código, a partir do time e do nível."""
        pedido = ctx.state["pedido"]
        comuns, sensiveis = calcular_acessos(carregar_politica(), pedido["time"], pedido["nivel"])
        ctx.state["sensiveis"] = sensiveis
        repo.anotar(ctx.session.id, "acessos_planejados", {"comuns": comuns, "sensiveis": sensiveis})
        return {"acessos": comuns}

    @node
    async def pedir_aprovacao(ctx: Context) -> Any:
        """Garantia 2: pausa só este ramo até o gestor decidir. Sem sensíveis, segue direto."""
        sensiveis = [{"sistema": s, "recurso": r} for s, recursos in ctx.state["sensiveis"].items() for r in recursos]
        if not sensiveis:
            return {"aprovado": False}
        gestor = ctx.state["gestor"]
        lista = ", ".join(f"{a['recurso']} ({a['sistema']})" for a in sensiveis)
        return RequestInput(
            message=f"{gestor['nome']}, você aprova os acessos sensíveis de {ctx.state['pedido']['pessoa']}? {lista}",
            payload={"tipo": "aprovacao", "gestor": gestor, "acessos": sensiveis},
        )

    @node
    async def aplicar_decisao(ctx: Context, node_input: dict[str, Any]) -> dict[str, Recursos]:
        """Só o `true` do gestor libera os sensíveis. Nos outros casos a lista sai vazia."""
        aprovado = node_input.get("aprovado") is True
        return {"acessos": ctx.state["sensiveis"] if aprovado else {}}

    # --- Desligamento ---

    @node
    async def planejar_desligamento(ctx: Context) -> dict[str, Recursos]:
        """Garantia 5: procura a pessoa em todo time, canal e papel que a política cita."""
        politica = carregar_politica()
        return {"acessos": {sistema: recursos_conhecidos(politica, sistema) for sistema in SISTEMAS}}

    # --- Um nó por sistema: é o que põe os quatro em paralelo ---

    def cliente(sistema: str, pedido_id: str) -> Sistema:
        return CLIENTES[sistema](Transporte(http, sistema, lambda d: repo.anotar(pedido_id, "chamada_ao_sistema", d)))

    def no_criar(sistema: str, sufixo: str = "") -> FunctionNode:
        async def criar(ctx: Context, node_input: dict[str, Any]) -> str:
            pedido_id = ctx.session.id
            recursos = node_input["acessos"].get(sistema, [])
            await garantir_acessos(
                repo, pedido_id, sistema, cliente(sistema, pedido_id), ctx.state["email"], recursos
            )
            return "ok"

        return FunctionNode(func=criar, name=f"criar_{sistema}{sufixo}", retry_config=INSISTIR)

    def no_revogar(sistema: str) -> FunctionNode:
        async def revogar(ctx: Context, node_input: dict[str, Any]) -> str:
            pedido_id = ctx.session.id
            conhecidos = node_input["acessos"][sistema]
            await revogar_acessos(
                repo, pedido_id, sistema, cliente(sistema, pedido_id), ctx.state["email"], conhecidos
            )
            return "ok"

        return FunctionNode(func=revogar, name=f"revogar_{sistema}", retry_config=INSISTIR)

    criar_comuns = tuple(no_criar(s) for s in SISTEMAS)
    criar_sensiveis = tuple(no_criar(s, "_sensivel") for s in SISTEMAS)
    revogar_todos = tuple(no_revogar(s) for s in SISTEMAS)
    juntar_admissao = JoinNode(name="juntar_admissao")
    juntar_desligamento = JoinNode(name="juntar_desligamento")

    @node
    async def concluir(ctx: Context) -> str:
        """Só roda depois da junção, quando todos os sistemas terminaram."""
        repo.anotar(ctx.session.id, "pedido_concluido", repo.consultar(ctx.session.id)["acessos"])
        return "concluido"

    return Workflow(
        name="esteira_de_acessos",
        description="Do pedido do RH aos acessos da política, com aprovação do gestor.",
        edges=[
            (START, preparar_leitura, ler_pedido, conferir_pedido),
            (
                conferir_pedido,
                {
                    "perguntar": perguntar_ao_rh,
                    "admissao": planejar_admissao,
                    "desligamento": planejar_desligamento,
                },
            ),
            (perguntar_ao_rh, preparar_leitura),
            (planejar_admissao, criar_comuns, juntar_admissao),
            (planejar_admissao, pedir_aprovacao, aplicar_decisao, criar_sensiveis, juntar_admissao),
            (planejar_desligamento, revogar_todos, juntar_desligamento),
            (juntar_admissao, concluir),
            (juntar_desligamento, concluir),
        ],
    )
