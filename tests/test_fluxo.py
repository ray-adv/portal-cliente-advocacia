"""Teste ponta a ponta do wizard com Supabase simulado (sem rede).

Execute a partir de document-collector/:  python -m pytest -q tests
"""

import sys
from datetime import date
import types
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "src" / "app.py")
ENVIADOS: list = []


def _fake_db() -> types.ModuleType:
    mod = types.ModuleType("database")

    class DatabaseError(Exception):
        pass

    mod.DatabaseError = DatabaseError
    mod.criar_atendimento = lambda d: {"id": 1, "protocolo": "ADV-20261127-TESTE1", **d}
    mod.enviar_documento = lambda at, cat, nome, b, t: ENVIADOS.append((cat, nome)) or {}
    mod.atualizar_status = lambda i, s: None
    return mod


def setup_module():
    sys.modules["database"] = _fake_db()


def test_carrega_sem_erros():
    at = AppTest.from_file(APP).run()
    assert not at.exception
    assert any("RAIMUNDA PORTELA" in m.value for m in at.markdown)
    assert at.session_state.etapa == 0


def test_fluxo_completo():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception

    # Etapa 1 — dados inválidos
    at.text_input[0].input("Maria")
    at.text_input[1].input("111.111.111-11")
    at.text_input[2].input("123")
    at.text_input[3].input("email-invalido")
    at.button[0].click().run()
    erros = [e.value for e in at.error]
    assert len(erros) == 5, erros
    assert at.session_state.etapa == 0

    # Etapa 1 — dados válidos
    at.text_input[0].input("Maria da Silva")
    at.text_input[1].input("529.982.247-25")
    at.text_input[2].input("(11) 98765-4321")
    at.text_input[3].input("Maria@Email.com")
    at.text_input[4].input("Rua Grande Oriente, 406-B, Renascença, São Luís/MA, 65010-000")
    at.button[0].click().run()
    assert at.session_state.etapa == 1
    assert at.session_state.dados["cpf"] == "52998224725"

    # Etapa 2 — caso (sem desconto atual não avança)
    at.text_input[0].input("6468133")
    at.radio[0].set_value("Não")
    at.button[1].click().run()
    assert at.session_state.etapa == 1
    at.radio[0].set_value("Sim")
    at.date_input[0].set_value(date(2023, 10, 19))
    at.button[1].click().run()  # Continuar
    assert at.session_state.etapa == 2

    # Etapa 3 — tentar avançar sem documentos obrigatórios
    [b for b in at.button if "Revisar" in b.label][0].click().run()
    assert any("obrigatórios pendentes" in e.value for e in at.error)
    assert at.session_state.etapa == 2

    # file_uploader não é simulável no AppTest: injeta arquivos no estado
    pdf = {"nome": "doc.pdf", "bytes": b"%PDF-1.4", "tipo": "application/pdf"}
    at.session_state.documentos = {
        "DOC. 01 - Documento de identificação (RG ou CNH)": [dict(pdf, nome="rg.pdf")],
        "DOC. 02 - Comprovante de residência": [dict(pdf, nome="res.pdf")],
        "DOC. 03 - Termo de posse": [dict(pdf, nome="posse.pdf")],
        "DOC. 04 - Ficha financeira": [dict(pdf, nome="ficha.pdf")],
        "DOC. 05 - Contracheques": [dict(pdf, nome="c1.pdf"), dict(pdf, nome="c2.pdf")],
    }
    at.run()
    [b for b in at.button if "Revisar" in b.label][0].click().run()
    assert at.session_state.etapa == 3

    # Etapa 4 — botão desabilitado sem consentimento
    enviar = [b for b in at.button if "Confirmar" in b.label][0]
    assert enviar.disabled
    at.checkbox[0].check().run()
    [b for b in at.button if "Confirmar" in b.label][0].click().run()

    # Etapa 5 — concluído
    assert at.session_state.etapa == 4, [e.value for e in at.error]
    assert at.session_state.protocolo == "ADV-20261127-TESTE1"
    assert len(ENVIADOS) == 6
    assert any("ADV-20261127-TESTE1" in m.value for m in at.markdown)
