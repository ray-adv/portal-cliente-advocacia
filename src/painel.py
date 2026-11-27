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
    DatabaseError,
    _get_config,
    _sanitizar_nome,
    atualizar_status,
    baixar_documento,
    listar_atendimentos,
    listar_documentos,
    url_assinada,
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


def zip_documentos(docs: list[dict]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, d in enumerate(docs, 1):
            nome = f"{_sanitizar_nome(d['categoria'])}/{i:02d}_{_sanitizar_nome(d['nome_original'])}"
            z.writestr(nome, baixar_documento(d["caminho_storage"]))
    return buf.getvalue()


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
    st.markdown(f"**Documentos ({len(docs)})**")
    for d in docs:
        col1, col2 = st.columns([4, 1])
        col1.write(f"📄 **{esc(d['categoria'])}** — {esc(d['nome_original'])} ({d['tamanho_bytes'] / 1024:.0f} KB)")
        try:
            col2.link_button("Abrir", url_assinada(d["caminho_storage"]))
        except DatabaseError as exc:
            col2.caption(str(exc))
    if docs and st.button("Preparar ZIP com todos os documentos", key=f"zip_{a['id']}"):
        with st.spinner("Compactando..."):
            dados = zip_documentos(docs)
        st.download_button("⬇ Baixar ZIP", dados, file_name=f"{a['protocolo']}.zip", mime="application/zip", key=f"dl_{a['id']}")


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
