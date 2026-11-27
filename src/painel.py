"""Painel interno do escritório: lista atendimentos e baixa documentos.

Rodar:  streamlit run src/painel.py --server.port 8502
Acesso protegido por senha (PAINEL_SENHA no .env / st.secrets).
"""

from __future__ import annotations

import hmac
import io
import re
import sys
import zipfile
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from database import (  # noqa: E402
    LIMITE_DOWNLOADS,
    DatabaseError,
    _get_config,
    _sanitizar_nome,
    atualizar_status,
    baixar_documento,
    excluir_atendimento,
    listar_atendimentos,
    listar_documentos,
    registrar_download,
)

STATUS = ["recebido", "pendente_revisao", "envio_parcial", "em_analise", "docs_pendentes", "procuracao_enviada", "concluido"]
ROTULOS = {
    "recebido": "Recebido",
    "pendente_revisao": "Pendente de revisão",
    "envio_parcial": "Envio parcial (falhou algum arquivo)",
    "em_analise": "Em análise",
    "docs_pendentes": "Aguardando documentos",
    "procuracao_enviada": "Procuração/contrato enviados",
    "concluido": "Concluído",
}

st.set_page_config(page_title="Painel | Raimunda Portela Advocacia", page_icon="⚖️", layout="wide")
st.markdown(
    "<style>.banner{background:#1B2A4A;color:#fff;padding:.9rem 1.3rem;border-radius:6px;"
    "border-bottom:4px solid #A8863A;margin-bottom:1rem}.banner h1{color:#fff!important;font-size:1.3rem;margin:0}"
    ".banner p{margin:.2rem 0 0;color:#E5D8B5}</style>"
    '<div class="banner"><h1>⚖️ RAIMUNDA PORTELA ADVOCACIA — PAINEL INTERNO</h1>'
    "<p>Atendimentos e documentos recebidos</p></div>",
    unsafe_allow_html=True,
)


def autenticado() -> bool:
    senha = _get_config("PAINEL_SENHA")
    if not senha:
        st.error("PAINEL_SENHA não configurada. Defina no .env (local) ou em st.secrets (nuvem).")
        return False
    if st.session_state.get("painel_ok"):
        return True
    with st.form("login"):
        digitada = st.text_input("Senha de acesso", type="password")
        if st.form_submit_button("Entrar", type="primary"):
            if hmac.compare_digest(digitada.encode(), senha.encode()):
                st.session_state.painel_ok = True
                st.rerun()
            st.error("Senha incorreta.")
    return False


def so_digitos(v: str) -> str:
    return "".join(c for c in v or "" if c.isdigit())


def fmt_cpf(c: str) -> str:
    c = so_digitos(c)
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}" if len(c) == 11 else c


def esc(texto: object) -> str:
    """Neutraliza Markdown/HTML em texto vindo do cliente."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>~$&:])", lambda m: "\\" + m.group(1), str(texto))


def zip_documentos(docs: list[dict]) -> tuple[bytes, list[str]]:
    """ZIP só com documentos que ainda têm download; cada um consome 1 download."""
    buf = io.BytesIO()
    bloqueados: list[str] = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, d in enumerate(docs, 1):
            if not registrar_download(d):
                bloqueados.append(d["nome_original"])
                continue
            nome = f"{_sanitizar_nome(d['categoria'])}/{i:02d}_{_sanitizar_nome(d['nome_original'])}"
            z.writestr(nome, baixar_documento(d["caminho_storage"]))
    return buf.getvalue(), bloqueados


def detalhe(a: dict) -> None:
    st.subheader(esc(f"{a['nome']} — {a['protocolo']}"))
    c1, c2 = st.columns(2)
    c1.markdown(
        f"**CPF:** {fmt_cpf(a['cpf'])}  \n**E-mail:** {a.get('email') or '—'}  \n"
        f"**Telefone:** {a.get('telefone') or '—'}  \n**Recebido em:** {str(a.get('criado_em', ''))[:16].replace('T', ' ')} (UTC)"
    )
    c2.text(a.get("descricao") or "")
    if a.get("telefone"):
        n = so_digitos(a["telefone"])
        n = n if n.startswith("55") else "55" + n
        c2.link_button("Abrir WhatsApp", f"https://wa.me/{n}")

    atual = a.get("status", "recebido")
    opcoes = STATUS if atual in STATUS else [atual] + STATUS
    novo = st.selectbox("Status", opcoes, index=opcoes.index(atual), format_func=lambda s: ROTULOS.get(s, s), key=f"st_{a['id']}")
    if novo != atual and st.button("Salvar status", key=f"sv_{a['id']}"):
        atualizar_status(a["id"], novo)
        st.cache_data.clear()
        st.rerun()

    docs = listar_documentos(a["id"])
    st.markdown(f"**Documentos ({len(docs)})** — limite de {LIMITE_DOWNLOADS} downloads por arquivo")
    for d in docs:
        usados = int(d.get("downloads") or 0)
        restam = LIMITE_DOWNLOADS - usados
        col1, col2 = st.columns([4, 1])
        col1.write(
            f"📄 **{esc(d['categoria'])}** — {esc(d['nome_original'])} "
            f"({d['tamanho_bytes'] / 1024:.0f} KB) · downloads: {usados}/{LIMITE_DOWNLOADS}"
        )
        chave = f"dl_{d['id']}"
        if chave in st.session_state:
            col2.download_button(
                "⬇ Salvar", st.session_state[chave], file_name=d["nome_original"],
                mime=d.get("content_type") or "application/octet-stream", key=f"sv_{d['id']}",
            )
        elif restam <= 0:
            col2.caption("🔒 Limite atingido")
        elif col2.button(f"Baixar ({restam} restante{'s' if restam > 1 else ''})", key=f"bt_{d['id']}"):
            try:
                if registrar_download(d):
                    st.session_state[chave] = baixar_documento(d["caminho_storage"])
                    st.rerun()
                else:
                    st.error("Limite de downloads atingido.")
            except DatabaseError as exc:
                st.error(str(exc))
    if docs and st.button("Preparar ZIP (consome 1 download de cada arquivo)", key=f"zip_{a['id']}"):
        try:
            with st.spinner("Compactando..."):
                dados, bloqueados = zip_documentos(docs)
        except DatabaseError as exc:
            st.error(str(exc))
        else:
            if bloqueados:
                st.warning("Fora do ZIP (limite atingido): " + ", ".join(esc(n) for n in bloqueados))
            st.session_state[f"zip_{a['id']}"] = dados
            st.rerun()
    if f"zip_{a['id']}" in st.session_state and isinstance(st.session_state[f"zip_{a['id']}"], bytes):
        st.download_button(
            "⬇ Baixar ZIP", st.session_state[f"zip_{a['id']}"], file_name=f"{a['protocolo']}.zip",
            mime="application/zip", key=f"zdl_{a['id']}",
        )

    with st.expander("🗑 Excluir atendimento da plataforma"):
        st.error(
            "Apaga **definitivamente** o atendimento, os registros e todos os arquivos do Storage. "
            "Não há como desfazer."
        )
        digitado = st.text_input(f"Digite o protocolo {a['protocolo']} para confirmar", key=f"cf_{a['id']}")
        if st.button("Excluir definitivamente", type="primary", key=f"ex_{a['id']}",
                     disabled=digitado.strip() != a["protocolo"]):
            try:
                n = excluir_atendimento(a)
            except DatabaseError as exc:
                st.error(str(exc))
            else:
                st.success(f"Atendimento excluído ({n} arquivo(s) removido(s)).")
                st.rerun()


def main() -> None:
    if not autenticado():
        return
    try:
        atends = listar_atendimentos()
    except DatabaseError as exc:
        st.error(str(exc))
        return

    col1, col2, col3 = st.columns([2, 2, 1])
    busca = col1.text_input("Buscar (nome, CPF ou protocolo)").strip().lower()
    filtro = col2.multiselect("Status", STATUS, format_func=lambda s: ROTULOS[s])
    if col3.button("Atualizar"):
        st.rerun()

    def casa(a: dict) -> bool:
        if filtro and a.get("status") not in filtro:
            return False
        if not busca:
            return True
        alvo = f"{a['nome']} {a['cpf']} {fmt_cpf(a['cpf'])} {a['protocolo']}".lower()
        return busca in alvo

    lista = [a for a in atends if casa(a)]
    st.caption(f"{len(lista)} de {len(atends)} atendimentos")
    for a in lista:
        rotulo = esc(f"{a['nome']} · {a['protocolo']} · {ROTULOS.get(a.get('status'), a.get('status'))}")
        with st.expander(rotulo):
            detalhe(a)


main()
