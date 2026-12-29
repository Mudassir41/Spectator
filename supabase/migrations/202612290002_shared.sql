-- Shared demo handoffs and a lightweight change cursor for connected browsers.
begin;
alter table public.spectator_lab add column if not exists handoff jsonb;
alter table public.spectator_lab add column if not exists note_version integer not null default 0;
create sequence if not exists public.spectator_changes;
revoke all on sequence public.spectator_changes from public, anon, authenticated;
grant usage on sequence public.spectator_changes to service_role;
alter table public.spectator_lab add column if not exists change_id bigint
  not null default nextval('public.spectator_changes');
create or replace function public.spectator_change() returns trigger
  language plpgsql set search_path = '' as $$
begin
  new.change_id := nextval('public.spectator_changes');
  return new;
end;
$$;
revoke all on function public.spectator_change() from public, anon, authenticated;
drop trigger if exists spectator_change on public.spectator_lab;
create trigger spectator_change before update on public.spectator_lab
  for each row execute function public.spectator_change();
create index if not exists spectator_changes_idx on public.spectator_lab(workspace,change_id desc);
grant usage on sequence public.spectator_lab_ordinal_seq to service_role;
notify pgrst, 'reload schema';
commit;
