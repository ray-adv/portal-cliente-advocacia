"""Teste real contra o Supabase (passo 2 do HANDOFF).

Uso (a partir de document-collector/):
    .venv\\Scripts\\python.exe tests\\teste_conexao_real.py

Usa as funções reais de src/database.py: cria um atendimento de teste, sobe um
PDF mínimo, lê de volta e APAGA tudo ao final. Não imprime a chave.
"""
import sys
from pathlib import Path

from dotenv import dotenv_values

raiz = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(raiz / "src"))
cfg = dotenv_values(raiz / ".env")
url, key = cfg.get("SUPABASE_URL", ""), cfg.get("SUPABASE_KEY", "")

if not url or not key or "SEU-" in url or "sua-" in key:
    sys.exit("ERRO: preencha SUPABASE_URL e SUPABASE_KEY (service_role) no .env.")

import database as db

PDF = b"%PDF-1.1\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
client = db.get_client()
print(f"Conectado a {url} (chave: {key[:6]}...)")

atend = doc = None
try:
    atend = db.criar_atendimento({
        "nome": "TESTE AUTOMATICO", "cpf": "00000000000",
        "email": "teste@example.com", "telefone": "11999999999",
        "area": "teste", "descricao": "apagar", "consentimento": True,
    })
    print("OK  atendimento criado:", atend["protocolo"])

    doc = db.enviar_documento(atend, "teste", "teste.pdf", PDF, "application/pdf")
    print("OK  documento enviado:", doc["caminho_storage"])

    assert client.storage.from_(db.get_bucket()).download(doc["caminho_storage"]) == PDF
    print("OK  download confere")

    db.atualizar_status(atend["id"], "pendente_revisao")
    print("OK  status atualizado")
finally:
    if doc:
        client.storage.from_(db.get_bucket()).remove([doc["caminho_storage"]])
        print("limpeza: arquivo removido")
    if atend:
        client.table(db.TABELA_DOCUMENTOS).delete().eq("atendimento_id", atend["id"]).execute()
        client.table(db.TABELA_ATENDIMENTOS).delete().eq("id", atend["id"]).execute()
        print("limpeza: registros removidos")
print("TUDO OK")
