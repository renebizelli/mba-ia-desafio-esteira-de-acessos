"""Persistência da esteira em SQLite: pedidos, acessos e trilha de auditoria."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from esteira.config import CAMINHO_BANCO

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS pedidos (
    id TEXT PRIMARY KEY,
    situacao TEXT NOT NULL,
    pendencia_id TEXT,
    pendencia TEXT,
    pedido TEXT
);
CREATE TABLE IF NOT EXISTS acessos (
    pedido_id TEXT NOT NULL,
    acao TEXT NOT NULL,
    sistema TEXT NOT NULL,
    recurso TEXT NOT NULL,
    confirmado INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pedido_id, acao, sistema, recurso)
);
CREATE TABLE IF NOT EXISTS trilha (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id TEXT NOT NULL,
    horario TEXT NOT NULL,
    etapa TEXT NOT NULL,
    detalhe TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trilha_por_pedido ON trilha (pedido_id, seq);
"""

CRIAR, REVOGAR = "criar", "revogar"


def _json(valor: Any) -> str | None:
    return None if valor is None else json.dumps(valor, ensure_ascii=False)


class Repositorio:
    def __init__(self, caminho: Path = CAMINHO_BANCO) -> None:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(caminho, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_ESQUEMA)

    def fechar(self) -> None:
        self._db.close()

    # Pedidos

    def abrir_pedido(self, pedido_id: str) -> None:
        self._db.execute("INSERT INTO pedidos (id, situacao) VALUES (?, 'aguardando_resposta')", (pedido_id,))

    def guardar_pedido(self, pedido_id: str, pedido: dict[str, Any]) -> None:
        self._db.execute("UPDATE pedidos SET pedido = ? WHERE id = ?", (_json(pedido), pedido_id))

    def encerrar_rodada(self, pedido_id: str, situacao: str, pendencia: dict[str, Any] | None) -> None:
        self._db.execute(
            "UPDATE pedidos SET situacao = ?, pendencia_id = ?, pendencia = ? WHERE id = ?",
            (situacao, pendencia and pendencia["id"], _json(pendencia), pedido_id),
        )

    def baixar_pendencia(self, pedido_id: str, pendencia_id: str) -> bool:
        """Consome a pendência uma única vez. False se ela não está mais aberta."""
        cursor = self._db.execute(
            "UPDATE pedidos SET pendencia_id = NULL, pendencia = NULL WHERE id = ? AND pendencia_id = ?",
            (pedido_id, pendencia_id),
        )
        return cursor.rowcount == 1

    def consultar(self, pedido_id: str) -> dict[str, Any] | None:
        linha = self._db.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        if linha is None:
            return None
        return {
            "pedido_id": linha["id"],
            "situacao": linha["situacao"],
            "pendencia": json.loads(linha["pendencia"]) if linha["pendencia"] else None,
            "pedido": json.loads(linha["pedido"]) if linha["pedido"] else None,
            "acessos": {
                "criados": self._confirmados(pedido_id, CRIAR),
                "revogados": self._confirmados(pedido_id, REVOGAR),
            },
        }

    # Acessos: a intenção é gravada antes da chamada e confirmada depois

    def registrar_intencao(self, pedido_id: str, acao: str, sistema: str, recurso: str) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO acessos (pedido_id, acao, sistema, recurso) VALUES (?, ?, ?, ?)",
            (pedido_id, acao, sistema, recurso),
        )

    def confirmar(self, pedido_id: str, acao: str, sistema: str, recurso: str) -> None:
        """Confirma uma intenção. Não faz nada se este pedido nunca tentou o acesso."""
        self._db.execute(
            "UPDATE acessos SET confirmado = 1 WHERE pedido_id = ? AND acao = ? AND sistema = ? AND recurso = ?",
            (pedido_id, acao, sistema, recurso),
        )

    def intencoes_abertas(self, pedido_id: str, acao: str, sistema: str) -> list[str]:
        linhas = self._db.execute(
            "SELECT recurso FROM acessos WHERE pedido_id = ? AND acao = ? AND sistema = ? AND confirmado = 0"
            " ORDER BY rowid",
            (pedido_id, acao, sistema),
        )
        return [linha["recurso"] for linha in linhas]

    def _confirmados(self, pedido_id: str, acao: str) -> list[dict[str, str]]:
        linhas = self._db.execute(
            "SELECT sistema, recurso FROM acessos WHERE pedido_id = ? AND acao = ? AND confirmado = 1 ORDER BY rowid",
            (pedido_id, acao),
        )
        return [dict(linha) for linha in linhas]

    # Trilha

    def anotar(self, pedido_id: str, etapa: str, detalhe: dict[str, Any]) -> None:
        horario = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self._db.execute(
            "INSERT INTO trilha (pedido_id, horario, etapa, detalhe) VALUES (?, ?, ?, ?)",
            (pedido_id, horario, etapa, _json(detalhe)),
        )

    def trilha(self, pedido_id: str) -> list[dict[str, Any]]:
        linhas = self._db.execute(
            "SELECT horario, etapa, detalhe FROM trilha WHERE pedido_id = ? ORDER BY seq", (pedido_id,)
        )
        return [{**dict(linha), "detalhe": json.loads(linha["detalhe"])} for linha in linhas]
