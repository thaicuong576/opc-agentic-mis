-- Upgrade hardening for installations that already applied migrations 004/005.

alter table public.case_revisions enable row level security;
alter table public.case_fact_snapshots enable row level security;
alter table public.case_fact_deltas enable row level security;
alter table public.agent_artifacts enable row level security;
alter table public.decision_reports enable row level security;
alter table public.revision_conversations enable row level security;
alter table public.revision_conversation_messages enable row level security;

do $$
declare table_name text;
begin
  foreach table_name in array array[
    'case_revisions',
    'case_fact_snapshots',
    'case_fact_deltas',
    'agent_artifacts',
    'decision_reports'
  ] loop
    execute format('drop policy if exists %I on public.%I', table_name || '_read', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_write', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_append_only_read', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_append_only_insert', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_viewer_select', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_admin_all', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_admin_insert', table_name);
    execute format(
      'create policy %I on public.%I for select to authenticated using (public.current_access_role() in (''admin'', ''judge_viewer''))',
      table_name || '_viewer_select', table_name
    );
    execute format(
      'create policy %I on public.%I for insert to authenticated with check (public.current_access_role() = ''admin'')',
      table_name || '_admin_insert', table_name
    );
  end loop;

  foreach table_name in array array[
    'revision_conversations',
    'revision_conversation_messages'
  ] loop
    execute format('drop policy if exists %I on public.%I', table_name || '_read', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_write', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_append_only_read', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_append_only_insert', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_viewer_select', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_admin_all', table_name);
    execute format('drop policy if exists %I on public.%I', table_name || '_admin_insert', table_name);
    execute format(
      'create policy %I on public.%I for select to authenticated using (public.current_access_role() in (''admin'', ''judge_viewer''))',
      table_name || '_viewer_select', table_name
    );
    execute format(
      'create policy %I on public.%I for all to authenticated using (public.current_access_role() = ''admin'') with check (public.current_access_role() = ''admin'')',
      table_name || '_admin_all', table_name
    );
  end loop;
end $$;

drop function if exists public.append_confirmed_case_revision(
  jsonb, jsonb, jsonb, jsonb, timestamptz
);
drop function if exists public.append_confirmed_case_revision(
  jsonb, jsonb, jsonb, jsonb, timestamptz, text
);

create function public.append_confirmed_case_revision(
  p_revision jsonb,
  p_facts jsonb,
  p_evidence_map jsonb,
  p_deltas jsonb,
  p_created_at timestamptz,
  p_candidate_intake_id text default null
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
  if coalesce(auth.role(), '') <> 'service_role' then
    raise insufficient_privilege
      using message = 'append_confirmed_case_revision requires service role';
  end if;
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

  if p_candidate_intake_id is not null and not exists (
    select 1 from public.confirmed_intakes
    where id = p_candidate_intake_id
      and case_id = p_revision->>'case_id'
      and lifecycle_status = 'candidate'
  ) then
    raise exception 'Upload candidate intake was not found.';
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

  if p_candidate_intake_id is not null then
    update public.confirmed_intakes
    set lifecycle_status = 'superseded'
    where case_id = p_revision->>'case_id'
      and lifecycle_status = 'active';

    update public.confirmed_intakes
    set lifecycle_status = 'active'
    where id = p_candidate_intake_id
      and case_id = p_revision->>'case_id';
  end if;
end;
$$;

revoke execute on function public.append_confirmed_case_revision(
  jsonb, jsonb, jsonb, jsonb, timestamptz, text
) from public, anon, authenticated;
grant execute on function public.append_confirmed_case_revision(
  jsonb, jsonb, jsonb, jsonb, timestamptz, text
) to service_role;

create or replace function public.promote_upload_candidate_intake(
  p_case_id text,
  p_candidate_intake_id text
) returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if coalesce(auth.role(), '') <> 'service_role' then
    raise insufficient_privilege
      using message = 'promote_upload_candidate_intake requires service role';
  end if;
  if not exists (
    select 1 from public.confirmed_intakes
    where id = p_candidate_intake_id
      and case_id = p_case_id
      and lifecycle_status = 'candidate'
  ) then
    raise exception 'Upload candidate intake was not found.';
  end if;

  update public.confirmed_intakes
  set lifecycle_status = 'superseded'
  where case_id = p_case_id
    and lifecycle_status = 'active';

  update public.confirmed_intakes
  set lifecycle_status = 'active'
  where id = p_candidate_intake_id
    and case_id = p_case_id;
end;
$$;

revoke execute on function public.promote_upload_candidate_intake(text, text)
from public, anon, authenticated;
grant execute on function public.promote_upload_candidate_intake(text, text)
to service_role;

create or replace function public.claim_case_revision_run(
  p_run jsonb
) returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  existing_run public.workflow_runs%rowtype;
begin
  if coalesce(auth.role(), '') <> 'service_role' then
    raise insufficient_privilege
      using message = 'claim_case_revision_run requires service role';
  end if;
  if nullif(p_run->>'revision_id', '') is null then
    raise exception 'Revision run claims require revision_id.';
  end if;

  perform pg_advisory_xact_lock(
    hashtextextended(p_run->>'revision_id', 0)
  );
  select * into existing_run
  from public.workflow_runs
  where case_id = p_run->>'case_id'
    and revision_id = p_run->>'revision_id'
  order by started_at asc
  limit 1;

  if found then
    return jsonb_build_object(
      'claimed', false,
      'run', to_jsonb(existing_run)
    );
  end if;

  insert into public.workflow_runs (
    id, case_id, intake_id, trace_id, run_status, route_metadata,
    result_payload, started_at, finished_at, revision_id, parent_run_id,
    rerun_reason, starting_stage
  ) values (
    p_run->>'run_id',
    p_run->>'case_id',
    nullif(p_run->>'intake_id', ''),
    p_run->>'trace_id',
    coalesce(p_run->>'run_status', 'running'),
    coalesce(p_run->'route_metadata', '{}'::jsonb),
    p_run->'result_payload',
    (p_run->>'started_at')::timestamptz,
    nullif(p_run->>'finished_at', '')::timestamptz,
    p_run->>'revision_id',
    nullif(p_run->>'parent_run_id', ''),
    nullif(p_run->>'rerun_reason', ''),
    nullif(p_run->>'starting_stage', '')
  )
  returning * into existing_run;

  return jsonb_build_object(
    'claimed', true,
    'run', to_jsonb(existing_run)
  );
end;
$$;

revoke execute on function public.claim_case_revision_run(jsonb)
from public, anon, authenticated;
grant execute on function public.claim_case_revision_run(jsonb)
to service_role;
