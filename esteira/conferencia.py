"""Confere no diretório o que o agente leu. Aqui o modelo não opina.

Um dado só é aceito quando existe no diretório e também aparece no texto do RH.
A segunda condição barra o valor que o modelo inventou por parecer plausível.
"""

from dataclasses import dataclass, field
from typing import Any

from esteira import textos
from esteira.agente import PedidoLido
from esteira.diretorio import Diretorio

ADMISSAO, DESLIGAMENTO = "admissao", "desligamento"

# Palavras que o RH junta ao nome ("time de Dados", "nível pleno").
_RUIDO = {
    "time": {"time", "equipe", "squad", "area"},
    "cargo": {"cargo"},
    "nivel": {"nivel", "senioridade"},
}


@dataclass
class Conferencia:
    pedido: dict[str, Any]
    problemas: list[str] = field(default_factory=list)
    gestor: dict[str, str] | None = None
    email: str | None = None


def _resolver(mencao: str | None, campo: str, opcoes: dict[str, str], ignorar: list[str] = ()) -> str | None:
    """Id da opção cujo nome é a menção, sem acento, caixa, gênero e ruído."""
    lidas = [
        p
        for p in textos.palavras(mencao or "")
        if p not in _RUIDO[campo] and not any(textos.iguais(p, i) for i in ignorar)
    ]
    for id_, nome in opcoes.items():
        if lidas and textos.mesma_sequencia(lidas, textos.palavras(nome)):
            return id_
    return None


def _problema(rotulo: str, mencao: str | None, opcoes: dict[str, str]) -> str:
    validos = ", ".join(opcoes.values())
    if mencao:
        return f"não encontrei {rotulo} \"{mencao}\" no diretório. Opções: {validos}"
    return f"falta informar {rotulo}. Opções: {validos}"


async def conferir(
    lido: PedidoLido, textos_do_rh: list[str], anterior: dict[str, Any] | None, diretorio: Diretorio
) -> Conferencia:
    """Transforma a leitura em pedido estruturado, com a lista do que falta perguntar.

    `anterior` é o pedido da rodada passada: um dado já conferido continua valendo
    quando a releitura não traz menção nova a ele.
    """
    anterior = anterior or {}
    escrito = [p for texto in textos_do_rh for p in textos.palavras(texto)]
    pedido: dict[str, Any] = dict.fromkeys(("tipo", "pessoa", "time", "cargo", "nivel"))
    resultado = Conferencia(pedido)

    pedido["tipo"] = lido.tipo if lido.tipo != "indefinido" else anterior.get("tipo")
    if pedido["tipo"] is None:
        resultado.problemas.append("falta dizer se é admissão ou desligamento")

    nome = textos.palavras(lido.pessoa or "")
    if len(nome) >= 2 and textos.contem_todas(escrito, nome):
        pedido["pessoa"] = lido.pessoa.strip()
    else:
        pedido["pessoa"] = anterior.get("pessoa")
    if pedido["pessoa"] is None:
        resultado.problemas.append("falta o nome completo da pessoa")

    if pedido["tipo"] == ADMISSAO:
        await _conferir_admissao(lido, escrito, anterior, diretorio, resultado)
    elif pedido["tipo"] == DESLIGAMENTO:
        await _conferir_desligamento(diretorio, resultado)
    return resultado


async def _conferir_admissao(
    lido: PedidoLido, escrito: list[str], anterior: dict[str, Any], diretorio: Diretorio, resultado: Conferencia
) -> None:
    pedido = resultado.pedido
    times = {t["id"]: t["nome"] for t in await diretorio.times()}
    lista_de_cargos, lista_de_niveis = await diretorio.cargos_e_niveis()
    cargos = {c["id"]: c["nome"] for c in lista_de_cargos}
    niveis = {n: n for n in lista_de_niveis}

    def aceitar(campo: str, rotulo: str, mencao: str | None, opcoes: dict[str, str], fonte: list[str], **extra: Any):
        id_ = _resolver(mencao, campo, opcoes, **extra)
        if id_ and textos.contem_todas(fonte, textos.palavras(opcoes[id_])):
            pedido[campo] = id_
            return
        # Só vale como menção o que o RH escreveu; o resto é invenção do modelo.
        citado = mencao if mencao and textos.contem_todas(fonte, textos.palavras(mencao)) else None
        if citado is None and anterior.get(campo):
            pedido[campo] = anterior[campo]
            return
        resultado.problemas.append(_problema(rotulo, citado, opcoes))

    aceitar("cargo", "o cargo", lido.cargo, cargos, escrito, ignorar=lista_de_niveis)
    aceitar("nivel", "o nível", lido.nivel, niveis, escrito)
    # "engenheira de dados" não é evidência do time Dados: o cargo sai do texto antes.
    cargo = textos.palavras(cargos[pedido["cargo"]]) if pedido["cargo"] else []
    aceitar("time", "o time", lido.time, times, textos.sem_sequencia(escrito, cargo))

    if pedido["time"]:
        resultado.gestor = (await diretorio.time(pedido["time"]))["gestor"]
    if pedido["pessoa"]:
        resultado.email = textos.endereco_de_email(pedido["pessoa"])


async def _conferir_desligamento(diretorio: Diretorio, resultado: Conferencia) -> None:
    pessoa = resultado.pedido["pessoa"]
    if pessoa is None:
        return
    colaborador = await diretorio.colaborador(pessoa)
    if colaborador is None or colaborador["situacao"] != "ativo":
        resultado.pedido["pessoa"] = None
        resultado.problemas.append(f"não encontrei \"{pessoa}\" entre os colaboradores ativos. Qual é o nome completo?")
        return
    resultado.pedido["pessoa"] = colaborador["nome"]
    resultado.email = colaborador["email"]
