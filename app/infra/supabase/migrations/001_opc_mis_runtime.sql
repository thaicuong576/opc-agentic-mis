-- OPC Agentic MIS semifinal persistence, storage, and access-control baseline.
create extension if not exists pgcrypto;

create table if not exists public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  access_role text not null check (access_role in ('admin', 'judge_viewer')),
  display_name text,
  created_at timestamptz not null default now()
);

create table if not exists public.cases (
  id text primary key,
  title text not null,
  request_type text not null,
  requested_action text not null,
  customer_hint text not null,
  operator_note text,
  created_by text not null,
  created_at timestamptz not null,
  current_status text not null
);

create table if not exists public.case_documents (
  id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  filename text not null,
  mime_type text not null,
  storage_path text not null,
  document_role text not null,
  uploaded_by text not null,
  uploaded_at timestamptz not null,
  extraction_status text not null,
  extracted_text text,
  extracted_text_summary text,
  sha256 text not null default '',
  extractor text not null default 'pending',
  blocks_json jsonb not null default '[]'::jsonb,
  warnings_json jsonb not null default '[]'::jsonb
);

create table if not exists public.intake_drafts (
  id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  version integer not null,
  draft_payload jsonb not null,
  evidence_map jsonb not null default '{}'::jsonb,
  missing_fields jsonb not null default '[]'::jsonb,
  confidence_flags jsonb not null default '[]'::jsonb,
  field_confidence jsonb not null default '{}'::jsonb,
  conflicting_fields jsonb not null default '[]'::jsonb,
  extraction_notes jsonb not null default '[]'::jsonb,
  created_by_model text not null,
  created_at timestamptz not null,
  status text not null,
  unique(case_id, version)
);

create table if not exists public.confirmed_intakes (
  id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  draft_id text not null references public.intake_drafts(id),
  intake_payload jsonb not null,
  evidence_map jsonb not null default '{}'::jsonb,
  corrections jsonb not null default '[]'::jsonb,
  confirmed_by text not null,
  confirmed_at timestamptz not null
);

create table if not exists public.workflow_runs (
  id text primary key,
  case_id text not null,
  intake_id text,
  trace_id text not null unique,
  run_status text not null,
  provider text,
  model_route text,
  reasoning_tier text,
  estimated_complexity text,
  estimated_risk_level text,
  route_metadata jsonb not null default '{}'::jsonb,
  result_payload jsonb,
  started_at timestamptz not null,
  finished_at timestamptz
);

create table if not exists public.finance_input_snapshots (
  case_id text not null,
  run_id text not null,
  snapshot_payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  primary key (case_id, run_id)
);

create index if not exists idx_finance_input_snapshots_case_id
on public.finance_input_snapshots(case_id, created_at desc);

create table if not exists public.workflow_events (
  id bigint generated always as identity primary key,
  run_id text not null references public.workflow_runs(id) on delete cascade,
  trace_id text not null,
  stage text not null,
  event_type text not null,
  status text not null,
  summary text not null,
  sequence_no integer not null default 0,
  payload jsonb not null,
  created_at timestamptz not null
);

create table if not exists public.api_calls (
  id text primary key,
  run_id text not null,
  trace_id text not null,
  call_payload jsonb not null,
  created_at timestamptz not null
);

create table if not exists public.agent_outputs (
  id bigint generated always as identity primary key,
  run_id text not null references public.workflow_runs(id) on delete cascade,
  agent_name text not null,
  output_payload jsonb not null,
  openai_used boolean not null,
  created_at timestamptz not null
);

create table if not exists public.decision_cards (
  id bigint generated always as identity primary key,
  run_id text not null references public.workflow_runs(id) on delete cascade,
  recommended_decision text not null,
  confidence text not null,
  decision_payload jsonb not null,
  created_at timestamptz not null
);

create table if not exists public.approval_actions (
  id bigint generated always as identity primary key,
  run_id text not null references public.workflow_runs(id) on delete cascade,
  action text not null,
  note text,
  acted_by text not null,
  acted_at timestamptz not null
);

create table if not exists public.governance_rule_sets (
  id text primary key,
  version integer not null unique,
  status text not null check (status in ('active', 'superseded')),
  rules_payload jsonb not null,
  source_workbook_sha256 text not null,
  rules_sha256 text not null,
  created_by text not null,
  created_at timestamptz not null,
  published_by text not null,
  published_at timestamptz not null,
  change_note text not null
);

create unique index if not exists governance_rule_sets_one_active
on public.governance_rule_sets(status) where status = 'active';

create table if not exists public.audit_events (
  audit_event_id text primary key,
  occurred_at timestamptz not null,
  actor_id text not null,
  actor_role text not null check (actor_role in ('admin', 'judge_viewer', 'system')),
  action text not null,
  resource_type text not null,
  resource_id text not null,
  case_id text,
  run_id text,
  trace_id text,
  summary text not null,
  metadata jsonb not null default '{}'::jsonb,
  masked_fields jsonb not null default '[]'::jsonb
);

create table if not exists public.security_redaction_versions (
  id text primary key,
  case_id text not null references public.cases(id) on delete cascade,
  status text not null check (status in ('draft', 'confirmed', 'security_review_required')),
  policy_source jsonb not null default '{}'::jsonb,
  document_sha256 jsonb not null default '{}'::jsonb,
  review_payload jsonb not null,
  token_mapping jsonb not null default '{}'::jsonb,
  masked_fields jsonb not null default '[]'::jsonb,
  detection_summary jsonb not null default '{}'::jsonb,
  token_count integer not null default 0,
  redaction_count integer not null default 0,
  created_at timestamptz not null,
  approved_by text,
  approved_at timestamptz
);

create index if not exists security_redaction_versions_case_idx
on public.security_redaction_versions(case_id, created_at desc);

create index if not exists audit_events_time_idx on public.audit_events(occurred_at desc);
create index if not exists audit_events_case_idx on public.audit_events(case_id, occurred_at desc);
create index if not exists audit_events_run_idx on public.audit_events(run_id, occurred_at desc);

create or replace function public.publish_governance_rule_set(
  p_record jsonb,
  p_base_version integer,
  p_audit_event jsonb default null
)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  active_version integer;
begin
  select version into active_version
  from public.governance_rule_sets
  where status = 'active'
  for update;

  if active_version is distinct from p_base_version then
    raise exception 'GOVERNANCE_VERSION_CONFLICT active=%, base=%', active_version, p_base_version;
  end if;

  update public.governance_rule_sets set status = 'superseded' where status = 'active';
  insert into public.governance_rule_sets (
    id, version, status, rules_payload, source_workbook_sha256, rules_sha256,
    created_by, created_at, published_by, published_at, change_note
  ) values (
    p_record->>'id', (p_record->>'version')::integer, 'active', p_record->'rules_payload',
    p_record->>'source_workbook_sha256', p_record->>'rules_sha256',
    p_record->>'created_by', (p_record->>'created_at')::timestamptz,
    p_record->>'published_by', (p_record->>'published_at')::timestamptz,
    p_record->>'change_note'
  );

  if p_audit_event is not null then
    insert into public.audit_events (
      audit_event_id, occurred_at, actor_id, actor_role, action, resource_type,
      resource_id, case_id, run_id, trace_id, summary, metadata, masked_fields
    ) values (
      p_audit_event->>'audit_event_id', (p_audit_event->>'occurred_at')::timestamptz,
      p_audit_event->>'actor_id', p_audit_event->>'actor_role', p_audit_event->>'action',
      p_audit_event->>'resource_type', p_audit_event->>'resource_id',
      p_audit_event->>'case_id', p_audit_event->>'run_id', p_audit_event->>'trace_id',
      p_audit_event->>'summary', coalesce(p_audit_event->'metadata', '{}'::jsonb),
      coalesce(p_audit_event->'masked_fields', '[]'::jsonb)
    );
  end if;
end;
$$;

revoke all on function public.publish_governance_rule_set(jsonb, integer, jsonb) from public;
grant execute on function public.publish_governance_rule_set(jsonb, integer, jsonb) to service_role;

insert into storage.buckets (id, name, public)
values ('case-documents', 'case-documents', false),
       ('runtime-exports', 'runtime-exports', false)
on conflict (id) do nothing;

alter table public.profiles enable row level security;
alter table public.cases enable row level security;
alter table public.case_documents enable row level security;
alter table public.intake_drafts enable row level security;
alter table public.confirmed_intakes enable row level security;
alter table public.workflow_runs enable row level security;
alter table public.finance_input_snapshots enable row level security;
alter table public.workflow_events enable row level security;
alter table public.api_calls enable row level security;
alter table public.agent_outputs enable row level security;
alter table public.decision_cards enable row level security;
alter table public.approval_actions enable row level security;
alter table public.governance_rule_sets enable row level security;
alter table public.audit_events enable row level security;
alter table public.security_redaction_versions enable row level security;

create or replace function public.current_access_role()
returns text language sql stable security definer set search_path = public
as $$ select access_role from public.profiles where user_id = auth.uid() $$;

do $$
declare table_name text;
begin
  foreach table_name in array array[
    'cases', 'case_documents', 'intake_drafts', 'confirmed_intakes',
    'workflow_runs', 'finance_input_snapshots', 'workflow_events', 'api_calls', 'agent_outputs',
    'decision_cards', 'approval_actions', 'governance_rule_sets', 'security_redaction_versions'
  ] loop
    execute format(
      'drop policy if exists %I on public.%I',
      table_name || '_viewer_select', table_name
    );
    execute format(
      'create policy %I on public.%I for select to authenticated using (public.current_access_role() in (''admin'', ''judge_viewer''))',
      table_name || '_viewer_select', table_name
    );
    execute format(
      'drop policy if exists %I on public.%I',
      table_name || '_admin_all', table_name
    );
    execute format(
      'create policy %I on public.%I for all to authenticated using (public.current_access_role() = ''admin'') with check (public.current_access_role() = ''admin'')',
      table_name || '_admin_all', table_name
    );
  end loop;
end $$;

drop policy if exists "audit_events_viewer_select" on public.audit_events;
create policy "audit_events_viewer_select" on public.audit_events
for select to authenticated
using (public.current_access_role() in ('admin', 'judge_viewer'));

drop policy if exists "audit_events_admin_insert" on public.audit_events;
create policy "audit_events_admin_insert" on public.audit_events
for insert to authenticated
with check (public.current_access_role() = 'admin');

drop policy if exists "profiles_self_select" on public.profiles;
create policy "profiles_self_select" on public.profiles
for select to authenticated using (user_id = auth.uid());

drop policy if exists "case_documents_admin_storage" on storage.objects;
create policy "case_documents_admin_storage" on storage.objects
for all to authenticated
using (bucket_id = 'case-documents' and public.current_access_role() = 'admin')
with check (bucket_id = 'case-documents' and public.current_access_role() = 'admin');

drop policy if exists "runtime_exports_viewer_read" on storage.objects;
create policy "runtime_exports_viewer_read" on storage.objects
for select to authenticated
using (
  bucket_id = 'runtime-exports'
  and public.current_access_role() in ('admin', 'judge_viewer')
);

drop policy if exists "runtime_exports_admin_write" on storage.objects;
create policy "runtime_exports_admin_write" on storage.objects
for insert to authenticated
with check (bucket_id = 'runtime-exports' and public.current_access_role() = 'admin');
