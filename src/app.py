"""Portal do Cliente - Advocacia: wizard de envio de documentos."""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import streamlit as st

# Permite `streamlit run src/app.py` a partir da raiz do projeto
sys.path.insert(0, str(Path(__file__).resolve().parent))

from database import (  # noqa: E402
    DatabaseError,
    atualizar_status,
    criar_atendimento,
    enviar_documento,
)

NOME_ESCRITORIO = "Raimunda Portela Advocacia & Consultoria Jurídica"
ADVOGADA = "Dra. Raimunda Portela — OAB/MA nº 17.714"
RODAPE = (
    "Rua Cururupu, Casa 20, Q-42, Quintas do Calhau — São Luís/MA — CEP 65072-002 · "
    "Fone/WhatsApp: (98) 98129-2292"
)
CAUSA = "Ação 14% IPAM — Grupo 3 (Guardas Municipais ativos)"
AREA = "Ação 14% IPAM – Grupo 3"
ETAPAS = ["Identificação", "Seu caso", "Documentos", "Revisão", "Concluído"]
TIPOS_ACEITOS = ["pdf", "jpg", "jpeg", "png"]
TAMANHO_MAX_MB = 10
ESTADOS_CIVIS = ["Solteiro(a)", "Casado(a)", "União estável", "Divorciado(a)", "Viúvo(a)"]

# Documentos do Grupo 3: (categoria, obrigatório?, ajuda)
DOCUMENTOS: list[tuple[str, bool, str]] = [
    ("DOC. 01 - Documento de identificação (RG ou CNH)", True, "Frente e verso, legível."),
    ("DOC. 02 - Comprovante de residência", True, "Recente (conta de luz, água, etc.)."),
    ("DOC. 03 - Termo de posse", True, "Termo de posse no cargo de Guarda Municipal."),
    (
        "DOC. 04 - Ficha financeira",
        True,
        "Ficha financeira completa, da posse (11/2023) até o mês mais recente, incluindo o 13º salário.",
    ),
    (
        "DOC. 05 - Contracheques",
        True,
        "Nov/2023, nov/2024, nov/2025 e os dois últimos. O último deve mostrar o desconto do IPAM.",
    ),
]

CSS = """
<style>
  .stApp h2, .stApp h3 { color: #1B2A4A; }
  .banner { background:#1B2A4A; color:#fff; padding:1.1rem 1.4rem; border-radius:6px;
            border-bottom:4px solid #A8863A; margin-bottom:.8rem; }
  .banner h1 { color:#fff !important; font-size:1.35rem; margin:0; padding:0; letter-spacing:.03em; }
  .banner p { margin:.25rem 0 0; color:#E5D8B5; font-size:.95rem; }
  .rodape { text-align:center; color:#6b6b6b; font-size:.8rem; margin-top:2rem;
            border-top:1px solid #A8863A; padding-top:.6rem; }
</style>
"""


# ---------------------------------------------------------------- utilidades
def so_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def cpf_valido(cpf: str) -> bool:
    cpf = so_digitos(cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for i in (9, 10):
        soma = sum(int(cpf[n]) * ((i + 1) - n) for n in range(i))
        digito = (soma * 10 % 11) % 10
        if digito != int(cpf[i]):
            return False
    return True


def formatar_cpf(cpf: str) -> str:
    c = so_digitos(cpf)
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}" if len(c) == 11 else cpf


def email_valido(email: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or ""))


def tipo_pelo_conteudo(dados: bytes) -> str | None:
    """Detecta o tipo real pelos primeiros bytes (ignora o content-type enviado)."""
    if dados.startswith(b"%PDF-"):
        return "application/pdf"
    if dados[:3] == bytes([0xFF, 0xD8, 0xFF]):
        return "image/jpeg"
    if dados[:8] == bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]):
        return "image/png"
    return None


# ------------------------------------------------------------------- estado
def init_state() -> None:
    padroes = {
        "etapa": 0,
        "dados": {},
        "documentos": {},  # categoria -> list[{nome, bytes, tipo}]
        "protocolo": None,
        "erros_envio": [],
    }
    for chave, valor in padroes.items():
        st.session_state.setdefault(chave, valor)


def ir_para(etapa: int) -> None:
    st.session_state.etapa = etapa


def reiniciar() -> None:
    for chave in list(st.session_state.keys()):
        del st.session_state[chave]
    init_state()


# -------------------------------------------------------------------- telas
def cabecalho() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        f'<div class="banner"><h1>⚖️ {NOME_ESCRITORIO.upper()}</h1>'
        f"<p>Portal do Cliente — {CAUSA}</p></div>",
        unsafe_allow_html=True,
    )
    etapa = st.session_state.etapa
    st.progress((etapa + 1) / len(ETAPAS), text=f"Etapa {etapa + 1} de {len(ETAPAS)}: {ETAPAS[etapa]}")


def rodape() -> None:
    st.markdown(f'<div class="rodape">{ADVOGADA}<br>{RODAPE}</div>', unsafe_allow_html=True)


def tela_identificacao() -> None:
    d = st.session_state.dados
    st.subheader("1. Seus dados")
    with st.form("form_identificacao"):
        nome = st.text_input("Nome completo *", value=d.get("nome", ""))
        col1, col2 = st.columns(2)
        cpf = col1.text_input("CPF *", value=d.get("cpf", ""), placeholder="000.000.000-00")
        telefone = col2.text_input("Telefone / WhatsApp *", value=d.get("telefone", ""), placeholder="(00) 00000-0000")
        email = st.text_input("E-mail *", value=d.get("email", ""))
        endereco = st.text_input(
            "Endereço completo (rua, nº, bairro, cidade/UF, CEP) *",
            value=d.get("endereco", ""),
        )
        estado_civil = st.selectbox(
            "Estado civil *",
            ESTADOS_CIVIS,
            index=ESTADOS_CIVIS.index(d["estado_civil"]) if d.get("estado_civil") in ESTADOS_CIVIS else 0,
        )
        enviar = st.form_submit_button("Continuar ➜", type="primary")

    if enviar:
        erros = []
        if len(nome.strip().split()) < 2:
            erros.append("Informe seu nome completo.")
        if not cpf_valido(cpf):
            erros.append("CPF inválido.")
        if len(so_digitos(telefone)) not in (10, 11):
            erros.append("Telefone inválido (inclua o DDD).")
        if not email_valido(email):
            erros.append("E-mail inválido.")
        if len(endereco.strip()) < 10:
            erros.append("Informe o endereço completo.")
        if erros:
            for e in erros:
                st.error(e)
            return
        d.update(
            endereco=endereco.strip(),
            estado_civil=estado_civil,
            nome=nome.strip(),
            cpf=so_digitos(cpf),
            telefone=so_digitos(telefone),
            email=email.strip().lower(),
        )
        ir_para(1)
        st.rerun()


def tela_caso() -> None:
    d = st.session_state.dados
    st.subheader("2. Sobre o seu caso")
    st.info(
        "Esta ação pede a devolução da contribuição previdenciária de 14% (IPAM) descontada sobre as "
        "rubricas **138 (Periculosidade)**, **417 (Risco de Vida C/IPAM)** e **418 (Compensação Orgânica "
        "C/IPAM)**, que não se incorporam à aposentadoria. Este grupo é para Guardas Municipais **ativos**, "
        "com pedido de liminar."
    )
    opcoes = ["Sim", "Não", "Não sei"]
    with st.form("form_caso"):
        matricula = st.text_input("Matrícula *", value=d.get("matricula", ""), placeholder="Ex.: 6468133")
        posse = st.date_input(
            "Data da posse *",
            value=d.get("posse"),
            min_value=date(2000, 1, 1),
            max_value=date.today(),
            format="DD/MM/YYYY",
        )
        desconto = st.radio(
            "No seu último contracheque, as rubricas 138, 417 e 418 aparecem com desconto do IPAM "
            "(rubrica 810)? *",
            opcoes,
            index=opcoes.index(d["desconto_atual"]) if d.get("desconto_atual") in opcoes else None,
        )
        observacoes = st.text_area(
            "Observações (opcional) — ex.: faltas, afastamentos, parcelamentos",
            value=d.get("observacoes", ""),
            max_chars=1500,
        )
        col1, col2 = st.columns(2)
        voltar = col1.form_submit_button("⬅ Voltar")
        avancar = col2.form_submit_button("Continuar ➜", type="primary")

    if voltar:
        ir_para(0)
        st.rerun()
    if avancar:
        if not so_digitos(matricula):
            st.error("Informe a matrícula (somente números).")
            return
        if not posse:
            st.error("Informe a data da posse.")
            return
        if desconto is None:
            st.error("Responda sobre o desconto no último contracheque.")
            return
        if desconto == "Não":
            st.warning(
                "Este grupo é só para quem **ainda recebe** as rubricas com desconto do IPAM. "
                "Seu caso pode ser atendido em outro grupo: entre em contato com o escritório pelo "
                "WhatsApp (98) 98129-2292."
            )
            return
        d.update(
            matricula=so_digitos(matricula),
            posse=posse,
            desconto_atual=desconto,
            observacoes=observacoes.strip(),
        )
        ir_para(2)
        st.rerun()


def tela_documentos() -> None:
    area = AREA
    docs = st.session_state.documentos
    st.subheader("3. Envie seus documentos")
    st.info(
        f"Formatos aceitos: {', '.join(TIPOS_ACEITOS).upper()} — até {TAMANHO_MAX_MB} MB por arquivo. "
        "Itens marcados com * são obrigatórios."
    )

    for i, (categoria, obrigatorio, ajuda) in enumerate(DOCUMENTOS):
        rotulo = f"{categoria}{' *' if obrigatorio else ''}"
        with st.container(border=True):
            arquivos = st.file_uploader(
                rotulo,
                help=ajuda,
                type=TIPOS_ACEITOS,
                accept_multiple_files=True,
                key=f"up_{area}_{i}",
            )
            if arquivos:
                validos = []
                for arq in arquivos:
                    if arq.size > TAMANHO_MAX_MB * 1024 * 1024:
                        st.warning(f"'{arq.name}' excede {TAMANHO_MAX_MB} MB e foi ignorado.")
                        continue
                    conteudo = arq.getvalue()
                    tipo = tipo_pelo_conteudo(conteudo)
                    if tipo is None:
                        st.warning(f"'{arq.name}' não é um PDF, JPG ou PNG válido e foi ignorado.")
                        continue
                    validos.append({"nome": arq.name, "bytes": conteudo, "tipo": tipo})
                docs[categoria] = validos
            elif categoria in docs:
                anteriores = docs[categoria]
                st.caption("✅ Já selecionado(s): " + ", ".join(a["nome"] for a in anteriores))
                if st.button("Remover", key=f"rm_{area}_{i}"):
                    docs.pop(categoria)
                    st.rerun()

    col1, col2 = st.columns(2)
    if col1.button("⬅ Voltar"):
        ir_para(1)
        st.rerun()
    if col2.button("Revisar envio ➜", type="primary"):
        faltando = [c for c, obr, _ in DOCUMENTOS if obr and not docs.get(c)]
        if faltando:
            st.error("Documentos obrigatórios pendentes:\n\n" + "\n".join(f"- {c}" for c in faltando))
        else:
            ir_para(3)
            st.rerun()


def tela_revisao() -> None:
    d = st.session_state.dados
    docs = st.session_state.documentos
    st.subheader("4. Revise e confirme")

    with st.container(border=True):
        st.markdown(
            f"**Nome:** {d['nome']}  \n"
            f"**CPF:** {formatar_cpf(d['cpf'])}  \n"
            f"**E-mail:** {d['email']}  \n"
            f"**Telefone:** {d['telefone']}  \n"
            f"**Endereço:** {d['endereco']}  \n"
            f"**Estado civil:** {d['estado_civil']}  \n"
            f"**Matrícula:** {d['matricula']}  \n"
            f"**Data da posse:** {d['posse']:%d/%m/%Y}  \n"
            f"**Desconto IPAM no último contracheque:** {d['desconto_atual']}"
        )
        if d.get("observacoes"):
            st.markdown(f"**Observações:** {d['observacoes']}")

    st.markdown("**Documentos selecionados:**")
    for categoria, arquivos in docs.items():
        if arquivos:
            st.markdown(f"- {categoria}: " + ", ".join(a["nome"] for a in arquivos))

    consentimento = st.checkbox(
        "Declaro que as informações são verdadeiras e autorizo o tratamento dos meus dados "
        "pessoais pelo escritório para fins de atendimento jurídico, conforme a LGPD (Lei 13.709/2018)."
    )

    col1, col2 = st.columns(2)
    if col1.button("⬅ Voltar"):
        ir_para(2)
        st.rerun()
    if col2.button("Confirmar e enviar ✔", type="primary", disabled=not consentimento):
        d["consentimento"] = True
        processar_envio()


def _montar_registro(d: dict) -> dict:
    """Campos sem coluna própria vão estruturados em `descricao`."""
    linhas = [
        f"Matrícula: {d['matricula']}",
        f"Data da posse: {d['posse']:%d/%m/%Y}",
        f"Estado civil: {d['estado_civil']}",
        f"Endereço: {d['endereco']}",
        f"Desconto IPAM no último contracheque: {d['desconto_atual']}",
    ]
    if d.get("observacoes"):
        linhas.append(f"Observações: {d['observacoes']}")
    return {**d, "area": AREA, "descricao": "\n".join(linhas)}


def processar_envio() -> None:
    d = st.session_state.dados
    docs = st.session_state.documentos
    total = sum(len(a) for a in docs.values())
    erros: list[str] = []

    with st.status("Enviando seus documentos...", expanded=True) as status:
        try:
            atendimento = criar_atendimento(_montar_registro(d))
        except DatabaseError as exc:
            status.update(label="Falha no envio", state="error")
            st.error(f"Não foi possível registrar seu atendimento. Tente novamente.\n\n{exc}")
            return

        barra = st.progress(0.0)
        enviados = 0
        for categoria, arquivos in docs.items():
            for arq in arquivos:
                st.write(f"📄 {arq['nome']}")
                try:
                    enviar_documento(atendimento, categoria, arq["nome"], arq["bytes"], arq["tipo"])
                except DatabaseError as exc:
                    erros.append(str(exc))
                enviados += 1
                barra.progress(enviados / total)

        try:
            atualizar_status(atendimento["id"], "pendente_revisao" if not erros else "envio_parcial")
        except DatabaseError:
            pass
        status.update(label="Envio concluído", state="complete" if not erros else "error")

    st.session_state.protocolo = atendimento["protocolo"]
    st.session_state.erros_envio = erros
    st.session_state.documentos = {}  # libera memória
    ir_para(4)
    st.rerun()


def tela_concluido() -> None:
    if not st.session_state.erros_envio:
        st.balloons()
    st.success("Documentos recebidos com sucesso!")
    st.markdown(f"### Seu protocolo: `{st.session_state.protocolo}`")
    st.write("Guarde este número. A equipe da Dra. Raimunda analisará os documentos e entrará em contato em breve.")
    st.info(
        "**Próximos passos:** com os dados e documentos recebidos, a nossa equipe vai preparar e enviar "
        "a **procuração e o contrato de honorários por WhatsApp**, para você assinar. "
        "**Atenção:** as audiências do TJMA são **presenciais** e todos os autores precisam comparecer. "
        "Honorários: 25% sobre o valor recebido, somente em caso de êxito."
    )
    if st.session_state.erros_envio:
        st.warning("Alguns arquivos não puderam ser enviados. Informe seu protocolo ao escritório:")
        for e in st.session_state.erros_envio:
            st.caption(f"• {e}")
    if st.button("Iniciar novo envio"):
        reiniciar()
        st.rerun()


# --------------------------------------------------------------------- main
def main() -> None:
    st.set_page_config(page_title=f"Portal do Cliente | {NOME_ESCRITORIO}", page_icon="⚖️", layout="centered")
    init_state()
    cabecalho()
    telas = [tela_identificacao, tela_caso, tela_documentos, tela_revisao, tela_concluido]
    telas[st.session_state.etapa]()
    rodape()


main()
