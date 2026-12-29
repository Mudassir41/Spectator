-- Only the Vercel function can read or write these synthetic lab sessions.
begin;
create table if not exists public.spectator_lab (
  case_id uuid primary key,
  workspace text not null,
  created_at timestamptz not null default now(),
  ordinal int generated always as identity,
  revision integer not null check (revision = 1),
  package jsonb not null,
  status text not null check (status in ('pending','withheld','approved','rejected','sent_back')),
  decision jsonb,
  check ((status in ('pending','withheld')) = (decision is null))
);
create index if not exists spectator_workspace on public.spectator_lab(workspace, ordinal);
alter table public.spectator_lab enable row level security;
revoke all privileges on public.spectator_lab from public, anon, authenticated;
grant select, insert, update on public.spectator_lab to service_role;
commit;
