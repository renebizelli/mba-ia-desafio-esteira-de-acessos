"""Configuração da esteira, lida do ambiente e do arquivo `.env` da raiz."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

APP = "esteira_acessos"
USUARIO = "rh"

HOST = "127.0.0.1"
PORTA = 8000

# 127.0.0.1 em vez de localhost: no Windows, localhost tenta IPv6 primeiro e
# cada conexão perde tempo antes de cair no IPv4, onde os serviços escutam.
URL_SISTEMAS = os.environ.get("ESTEIRA_URL_SISTEMAS") or "http://127.0.0.1:8100"
URL_DIRETORIO = os.environ.get("ESTEIRA_URL_DIRETORIO") or "http://127.0.0.1:8765/mcp"
MODELO = os.environ.get("ESTEIRA_MODELO") or "gemini-3.5-flash-lite"

CAMINHO_POLITICA = RAIZ / "dados" / "politica.json"
PASTA_VAR = RAIZ / "var"
CAMINHO_BANCO = PASTA_VAR / "esteira.db"
CAMINHO_SESSOES = PASTA_VAR / "sessoes.db"
