-- Persist safe canonicalization provenance; values/content are never stored here.
alter table public.intake_drafts
  add column if not exists canonicalization_events jsonb not null default '[]'::jsonb;
