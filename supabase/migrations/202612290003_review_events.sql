-- Preserve v1 snapshots, including prior decisions. Only the review context is versioned.
begin;
alter table public.spectator_lab
  drop constraint if exists spectator_lab_revision_check;
alter table public.spectator_lab
  add constraint spectator_lab_revision_check check (revision >= 1),
  add column if not exists review_events jsonb not null default '[]'::jsonb
    check (jsonb_typeof(review_events) = 'array'),
  add column if not exists assignee text check (assignee in ('Demo reviewer', 'Review lead')),
  add column if not exists first_browser text,
  add column if not exists escalated boolean not null default false;

-- A single conditional PATCH must advance the version and append a new event.
-- Allow populated v1 rows to acquire an initial historical prefix on first edit.
create or replace function public.spectator_keep_history() returns trigger
  language plpgsql set search_path = '' as $$
begin
  if old.review_events <> '[]'::jsonb and (
    new.review_events - (-1) is distinct from old.review_events
    or new.note_version <> old.note_version + 1
    or new.package is distinct from old.package
    or new.revision not between old.revision and old.revision + 1
  ) then
    raise exception 'Review history must advance by one event';
  end if;
  return new;
end;
$$;
revoke all on function public.spectator_keep_history() from public, anon, authenticated;
drop trigger if exists spectator_keep_history on public.spectator_lab;
create trigger spectator_keep_history before update on public.spectator_lab
  for each row execute function public.spectator_keep_history();
notify pgrst, 'reload schema';
commit;
