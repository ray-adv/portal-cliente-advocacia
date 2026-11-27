"""Conexão e persistência no Supabase (tabelas + Storage)."""

from __future__ import annotations

import os
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Any

import streamlit as st
from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()

TABELA_ATENDIMENTOS = "atendimentos"
TABELA_DOCUMENTOS = "documentos"


class DatabaseError(Exception):
    """Erro amigável de persistência."""


def _get_config(chave: str, padrao: str | None = None) -> str | None:
    """Lê primeiro de st.secrets (Streamlit Cloud) e depois do .env/ambiente."""
    try:
        if chave in st.secrets:
            return str(st.secrets[chave])
    except Exception:  # secrets.toml inexistente em ambiente local
        pass
    return os.getenv(chave, padrao)


def get_bucket() -> str:
    return _get_config("SUPABASE_BUCKET", "documentos") or "documentos"


@st.cache_resource(show_spinner=False)
def get_client() -> Client:
    url = _get_config("SUPABASE_URL")
    key = _get_config("SUPABASE_KEY")
    if not url or not key:
        raise DatabaseError(
            "Credenciais do Supabase não configuradas (SUPABASE_URL / SUPABASE_KEY)."
        )
    return create_client(url, key)


def gerar_protocolo() -> str:
    return f"ADV-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"


def _sanitizar_nome(nome: str) -> str:
    nome = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    nome = re.sub(r"[^A-Za-z0-9._-]+", "_", nome).strip("._")
    return nome[:120] or "arquivo"


def criar_atendimento(dados: dict[str, Any]) -> dict[str, Any]:
    """Insere o registro do atendimento e retorna a linha criada."""
    registro = {
        "protocolo": gerar_protocolo(),
        "nome": dados["nome"],
        "cpf": dados["cpf"],
        "email": dados["email"],
        "telefone": dados["telefone"],
        "area": dados["area"],
        "descricao": dados.get("descricao") or None,
        "consentimento_lgpd": bool(dados.get("consentimento")),
        "status": "recebido",
        "criado_em": datetime.now(timezone.utc).isoformat(),
    }
    try:
        resp = get_client().table(TABELA_ATENDIMENTOS).insert(registro).execute()
    except Exception as exc:
        raise DatabaseError(f"Falha ao registrar atendimento: {exc}") from exc
    if not resp.data:
        raise DatabaseError("O Supabase não retornou o atendimento criado.")
    return resp.data[0]


def enviar_documento(
    atendimento: dict[str, Any],
    categoria: str,
    nome_arquivo: str,
    conteudo: bytes,
    content_type: str,
) -> dict[str, Any]:
    """Faz upload no Storage e registra metadados na tabela `documentos`."""
    caminho = (
        f"{atendimento['protocolo']}/{_sanitizar_nome(categoria)}/"
        f"{uuid.uuid4().hex[:8]}_{_sanitizar_nome(nome_arquivo)}"
    )
    client = get_client()
    try:
        client.storage.from_(get_bucket()).upload(
            path=caminho,
            file=conteudo,
            file_options={"content-type": content_type, "upsert": "false"},
        )
    except Exception as exc:
        raise DatabaseError(f"Falha no upload de '{nome_arquivo}': {exc}") from exc

    meta = {
        "atendimento_id": atendimento["id"],
        "categoria": categoria,
        "nome_original": nome_arquivo,
        "caminho_storage": caminho,
        "content_type": content_type,
        "tamanho_bytes": len(conteudo),
    }
    try:
        resp = client.table(TABELA_DOCUMENTOS).insert(meta).execute()
    except Exception as exc:
        raise DatabaseError(f"Falha ao registrar '{nome_arquivo}': {exc}") from exc
    return resp.data[0] if resp.data else meta


def atualizar_status(atendimento_id: Any, status: str) -> None:
    try:
        get_client().table(TABELA_ATENDIMENTOS).update({"status": status}).eq(
            "id", atendimento_id
        ).execute()
    except Exception as exc:
        raise DatabaseError(f"Falha ao atualizar status: {exc}") from exc


# ------------------------------------------------------------ painel interno
def listar_atendimentos(limite: int = 500) -> list[dict[str, Any]]:
    try:
        resp = (
            get_client()
            .table(TABELA_ATENDIMENTOS)
            .select("*")
            .order("criado_em", desc=True)
            .limit(limite)
            .execute()
        )
    except Exception as exc:
        raise DatabaseError(f"Falha ao listar atendimentos: {exc}") from exc
    return resp.data or []


def listar_documentos(atendimento_id: Any) -> list[dict[str, Any]]:
    try:
        resp = (
            get_client()
            .table(TABELA_DOCUMENTOS)
            .select("*")
            .eq("atendimento_id", atendimento_id)
            .order("categoria")
            .execute()
        )
    except Exception as exc:
        raise DatabaseError(f"Falha ao listar documentos: {exc}") from exc
    return resp.data or []


def baixar_documento(caminho: str) -> bytes:
    try:
        return get_client().storage.from_(get_bucket()).download(caminho)
    except Exception as exc:
        raise DatabaseError(f"Falha ao baixar '{caminho}': {exc}") from exc


def url_assinada(caminho: str, segundos: int = 600) -> str:
    try:
        r = get_client().storage.from_(get_bucket()).create_signed_url(caminho, segundos)
    except Exception as exc:
        raise DatabaseError(f"Falha ao gerar link: {exc}") from exc
    return r.get("signedURL") or r.get("signedUrl") or ""


LIMITE_DOWNLOADS = 2


def registrar_download(doc: dict[str, Any], limite: int = LIMITE_DOWNLOADS) -> bool:
    """Consome 1 download do documento. Retorna False se o limite já foi atingido.

    Usa atualização condicional (otimista): só grava se o contador ainda é o
    valor lido, evitando que dois cliques simultâneos passem do limite.
    """
    if "downloads" not in doc:
        raise DatabaseError(
            "Coluna 'downloads' ausente. Execute a migração em migrations/001_seguranca.sql."
        )
    atual = int(doc.get("downloads") or 0)
    if atual >= limite:
        return False
    try:
        resp = (
            get_client()
            .table(TABELA_DOCUMENTOS)
            .update({"downloads": atual + 1})
            .eq("id", doc["id"])
            .eq("downloads", atual)
            .execute()
        )
    except Exception as exc:
        raise DatabaseError(f"Falha ao registrar download: {exc}") from exc
    if not resp.data:
        return False
    doc["downloads"] = atual + 1
    return True


def excluir_atendimento(atendimento: dict[str, Any]) -> int:
    """Apaga arquivos do Storage, registros de documentos e o atendimento. Retorna nº de arquivos."""
    client = get_client()
    docs = listar_documentos(atendimento["id"])
    caminhos = [d["caminho_storage"] for d in docs]
    try:
        if caminhos:
            client.storage.from_(get_bucket()).remove(caminhos)
        client.table(TABELA_DOCUMENTOS).delete().eq("atendimento_id", atendimento["id"]).execute()
        client.table(TABELA_ATENDIMENTOS).delete().eq("id", atendimento["id"]).execute()
    except Exception as exc:
        raise DatabaseError(f"Falha ao excluir atendimento: {exc}") from exc
    return len(caminhos)
