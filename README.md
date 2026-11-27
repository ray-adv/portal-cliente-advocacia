# Portal do Cliente — Advocacia

Portal em **Streamlit + Supabase** onde clientes enviam documentos comprobatórios por um fluxo em etapas (wizard):

1. **Identificação** — nome, CPF (validado), telefone, e-mail
2. **Seu caso** — área (Previdenciário, Trabalhista, Família, Consumidor, Cível) e descrição
3. **Documentos** — checklist dinâmico por área, com itens obrigatórios
4. **Revisão** — conferência + consentimento LGPD
5. **Concluído** — geração de protocolo (`ADV-AAAAMMDD-XXXXXX`)

## Estrutura

```text
document-collector/
├── .streamlit/config.toml   # Tema (cores do escritório)
├── src/
│   ├── __init__.py
│   ├── app.py               # Telas e fluxo (st.session_state)
│   └── database.py          # Conexão e persistência no Supabase
├── .env                     # Variáveis locais (NÃO comitar)
├── .env.example
├── requirements.txt
└── README.md
```

## 1. Configurar o Supabase

### Bucket de Storage
Em **Storage → New bucket**, crie o bucket `documentos` como **privado**.

### Tabelas (SQL Editor)

```sql
create table public.atendimentos (
  id                 uuid primary key default gen_random_uuid(),
  protocolo          text unique not null,
  nome               text not null,
  cpf                varchar(11) not null,
  email              text not null,
  telefone           varchar(11) not null,
  area               text not null,
  descricao          text,
  consentimento_lgpd boolean not null default false,
  status             text not null default 'recebido',
  criado_em          timestamptz not null default now()
);

create table public.documentos (
  id               uuid primary key default gen_random_uuid(),
  atendimento_id   uuid not null references public.atendimentos(id) on delete cascade,
  categoria        text not null,
  nome_original    text not null,
  caminho_storage  text not null,
  content_type     text,
  tamanho_bytes    bigint,
  criado_em        timestamptz not null default now()
);

create index on public.documentos (atendimento_id);

-- RLS ligado e sem policies públicas: só a service_role (servidor) acessa
alter table public.atendimentos enable row level security;
alter table public.documentos   enable row level security;

-- Acesso explícito apenas para o servidor (necessário quando a opção
-- "Conceder acesso à API para novas tabelas automaticamente" está desativada)
grant usage on schema public to service_role;
grant select, insert, update on public.atendimentos to service_role;
grant select, insert, update on public.documentos   to service_role;
revoke all on public.atendimentos, public.documentos from anon, authenticated;
```

> **Segurança:** a aplicação roda no servidor do Streamlit, então usa a chave
> **service_role** (nunca exposta ao navegador). Com RLS ativo e sem policies,
> a chave `anon` não consegue ler os dados dos clientes.

## 2. Rodar localmente

```powershell
cd document-collector
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# edite o .env com SUPABASE_URL, SUPABASE_KEY e SUPABASE_BUCKET
streamlit run src/app.py
```

> Execute a partir da pasta `document-collector/` para que o tema em `.streamlit/config.toml` seja aplicado.

## 3. Deploy no Streamlit Community Cloud

1. Suba o repositório para o GitHub (o `.env` está no `.gitignore`).
2. Em [share.streamlit.io](https://share.streamlit.io), crie o app apontando para `src/app.py`.
3. Em **Settings → Secrets**, informe:

```toml
SUPABASE_URL = "https://SEU-PROJETO.supabase.co"
SUPABASE_KEY = "sua-service-role-key"
SUPABASE_BUCKET = "documentos"
```

`database.py` lê primeiro `st.secrets` e, na ausência, o `.env`.

## Personalização

- **Nome do escritório / checklists:** `NOME_ESCRITORIO` e `DOCUMENTOS_POR_AREA` em `src/app.py`.
- **Cores:** `.streamlit/config.toml`.
- **Limite de upload:** `TAMANHO_MAX_MB` em `app.py` e `maxUploadSize` no `config.toml`.
