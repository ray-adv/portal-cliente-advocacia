-- Rodar no Supabase: SQL Editor > New query > Run
-- 1) contador de downloads por documento (limite aplicado pelo painel)
alter table public.documentos
  add column if not exists downloads integer not null default 0;

-- 2) permissões usadas pelo painel interno (somente service_role)
grant select, insert, update, delete on public.atendimentos to service_role;
grant select, insert, update, delete on public.documentos   to service_role;
