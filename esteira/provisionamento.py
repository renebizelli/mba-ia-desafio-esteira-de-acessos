"""Garantia 3: cada acesso acontece uma vez só, mesmo com sistemas que falham.

As duas funções são idempotentes: consultam o estado real, gravam a intenção,
escrevem apenas o que falta e confirmam. Quando uma escrita falha, o nó do
workflow repete a função inteira, e a nova consulta mostra se a chamada que
respondeu erro tinha gravado ou não.
"""

from esteira.repositorio import CRIAR, REVOGAR, Repositorio
from esteira.sistemas import Sistema, SistemaInstavel


async def garantir_acessos(
    repo: Repositorio, pedido_id: str, nome: str, sistema: Sistema, email: str, recursos: list[str]
) -> None:
    if not recursos:
        return
    presentes = await sistema.presentes(email, recursos)
    for recurso in recursos:
        if recurso not in presentes:
            repo.registrar_intencao(pedido_id, CRIAR, nome, recurso)
            await sistema.criar(email, recurso)
        # Se já estava presente, só confirma o que uma tentativa anterior deste pedido gravou.
        repo.confirmar(pedido_id, CRIAR, nome, recurso)


async def revogar_acessos(
    repo: Repositorio, pedido_id: str, nome: str, sistema: Sistema, email: str, conhecidos: list[str]
) -> None:
    presentes = await sistema.presentes(email, conhecidos)
    for recurso in repo.intencoes_abertas(pedido_id, REVOGAR, nome):
        if recurso not in presentes:
            repo.confirmar(pedido_id, REVOGAR, nome, recurso)
    for recurso in presentes:
        repo.registrar_intencao(pedido_id, REVOGAR, nome, recurso)
        await sistema.remover(email, recurso)
        repo.confirmar(pedido_id, REVOGAR, nome, recurso)
    if presentes and (sobras := await sistema.presentes(email, conhecidos)):
        raise SistemaInstavel(f"{nome} ainda mostra acessos depois da remoção: {sobras}")
