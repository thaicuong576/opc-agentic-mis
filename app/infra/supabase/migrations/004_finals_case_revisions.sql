-- MIS Talent finals: immutable case revisions, deltas, artifacts and reports.

alter table public.workflow_runs
  add column if not exists revision_id text,
  add column if not exists parent_run_id text,
  add column if not exists rerun_reason text,
  add column if not exists starting_stage text;

alter table public.approval_actions
  add column if not exists decision_version integer;

create table if not exists public.case_revisions (
  id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  revision_number integer not null check (revision_number >= 1),
  parent_revision_id text references public.case_revisions(id),
  source text not null check (
    source in ('initial_upload', 'new_document', 'founder_revision', 'crisis_card')
  ),
  status text not null check (status in ('candidate', 'confirmed', 'running', 'completed', 'blocked')),
  created_by text not null,
  created_at timestamptz not null,
  confirmed_at timestamptz,
  unique (case_id, revision_number)
);

create table if not exists public.case_fact_snapshots (
  revision_id text primary key references public.case_revisions(id) on delete cascade,
  case_id text not null references public.cases(id) on delete cascade,
  facts_payload jsonb not null,
  evidence_map jsonb not null default '{}'::jsonb,
  created_at timestamptz not null
);

create table if not exists public.case_fact_deltas (
  id bigint generated always as identity primary key,
  case_id text not null references public.cases(id) on delete cascade,
  revision_id text not null references public.case_revisions(id) on delete cascade,
  ordinal integer not null check (ordinal between 1 and 2),
  change_type text not null check (
    change_type in (
      'deadline_change', 'cost_change', 'payment_change',
      'finance_condition_change', 'scope_change'
    )
  ),
  field_name text not null,
  before_payload jsonb not null,
  after_payload jsonb not null,
  unit text not null,
  source_refs jsonb not null,
  created_at timestamptz not null,
  unique (revision_id, ordinal),
  unique (revision_id, field_name)
);

create table if not exists public.agent_artifacts (
  artifact_id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  revision_id text not null references public.case_revisions(id) on delete cascade,
  run_id text,
  kind text not null,
  produced_by text not null,
  version integer not null check (version >= 1),
  supersedes_artifact_id text references public.agent_artifacts(artifact_id),
  evidence_refs jsonb not null default '[]'::jsonb,
  artifact_payload jsonb not null,
  created_at timestamptz not null,
  unique (case_id, kind, version)
);

create table if not exists public.decision_reports (
  report_id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  revision_id text not null unique references public.case_revisions(id) on delete cascade,
  run_id text,
  decision_version integer not null check (decision_version >= 1),
  report_payload jsonb not null,
  created_at timestamptz not null,
  unique (case_id, decision_version)
);

create index if not exists case_revisions_case_idx
  on public.case_revisions(case_id, revision_number desc);
create index if not exists case_fact_deltas_revision_idx
  on public.case_fact_deltas(case_id, revision_id, ordinal);
create index if not exists agent_artifacts_revision_idx
  on public.agent_artifacts(case_id, revision_id, kind);
create index if not exists decision_reports_case_idx
  on public.decision_reports(case_id, decision_version desc);

create or replace function public.append_confirmed_case_revision(
  p_revision jsonb,
  p_facts jsonb,
  p_evidence_map jsonb,
  p_deltas jsonb,
  p_created_at timestamptz
) returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  delta_count integer := jsonb_array_length(p_deltas);
  parent_number integer;
  delta jsonb;
  ordinal_no integer := 0;
begin
  if delta_count < 1 then
    raise exception 'A revision requires at least one fact delta.';
  end if;

  select revision_number into parent_number
  from public.case_revisions
  where id = p_revision->>'parent_revision_id'
    and case_id = p_revision->>'case_id';

  if parent_number is null
     or parent_number + 1 <> (p_revision->>'revision_number')::integer then
    raise exception 'Revision parent must be the immediately previous revision.';
  end if;

  insert into public.case_revisions (
    id, case_id, revision_number, parent_revision_id, source, status,
    created_by, created_at, confirmed_at
  ) values (
    p_revision->>'revision_id',
    p_revision->>'case_id',
    (p_revision->>'revision_number')::integer,
    p_revision->>'parent_revision_id',
    p_revision->>'source',
    coalesce(p_revision->>'status', 'confirmed'),
    p_revision->>'created_by',
    (p_revision->>'created_at')::timestamptz,
    nullif(p_revision->>'confirmed_at', '')::timestamptz
  );

  insert into public.case_fact_snapshots (
    revision_id, case_id, facts_payload, evidence_map, created_at
  ) values (
    p_revision->>'revision_id',
    p_revision->>'case_id',
    p_facts,
    coalesce(p_evidence_map, '{}'::jsonb),
    p_created_at
  );

  for delta in select value from jsonb_array_elements(p_deltas)
  loop
    ordinal_no := ordinal_no + 1;
    insert into public.case_fact_deltas (
      case_id, revision_id, ordinal, change_type, field_name,
      before_payload, after_payload, unit, source_refs, created_at
    ) values (
      p_revision->>'case_id',
      p_revision->>'revision_id',
      ordinal_no,
      delta->>'change_type',
      delta->>'field',
      delta->'before',
      delta->'after',
      delta->>'unit',
      coalesce(delta->'source_refs', '[]'::jsonb),
      p_created_at
    );
  end loop;
end;
$$;

alter table public.case_revisions enable row level security;
alter table public.case_fact_snapshots enable row level security;
alter table public.case_fact_deltas enable row level security;
alter table public.agent_artifacts enable row level security;
alter table public.decision_reports enable row level security;

do $$
declare
  table_name text;
begin
  foreach table_name in array array[
    'case_revisions',
    'case_fact_snapshots',
    'case_fact_deltas',
    'agent_artifacts',
    'decision_reports'
  ]
  loop
    if not exists (
      select 1 from pg_policies
      where schemaname = 'public'
        and tablename = table_name
        and policyname = table_name || '_append_only_read'
    ) then
      execute format(
        'create policy %I on public.%I for select to authenticated using (public.current_access_role() in (''admin'', ''judge_viewer''))',
        table_name || '_append_only_read',
        table_name
      );
    end if;
    if not exists (
      select 1 from pg_policies
      where schemaname = 'public'
        and tablename = table_name
        and policyname = table_name || '_append_only_insert'
    ) then
      execute format(
        'create policy %I on public.%I for insert to authenticated with check (public.current_access_role() = ''admin'')',
        table_name || '_append_only_insert',
        table_name
      );
    end if;
  end loop;
end;
$$;
