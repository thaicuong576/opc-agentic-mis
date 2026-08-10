-- Atomic, admin-service cleanup for one demo case and all of its artifacts.
-- The retained audit event intentionally has no raw case or run id: resource_id
-- is supplied by the API as a tokenized deletion reference.
create or replace function public.delete_case_with_dependents(
  p_case_id text,
  p_audit_event jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = public, storage
as $$
declare
  v_run_ids text[];
  v_artifact_ids text[];
begin
  if not exists (select 1 from public.cases where id = p_case_id) then
    raise exception 'CASE_NOT_FOUND';
  end if;

  if exists (
    select 1 from public.cases
    where id = p_case_id and lower(current_status) in ('running', 'processing')
  ) or exists (
    select 1 from public.workflow_runs
    where case_id = p_case_id and lower(run_status) in ('running', 'processing')
  ) then
    raise exception 'CASE_DELETE_RUNNING';
  end if;

  select coalesce(array_agg(id), array[]::text[])
  into v_run_ids
  from public.workflow_runs
  where case_id = p_case_id;

  select coalesce(array_agg(artifact_id), array[p_case_id])
  into v_artifact_ids
  from (
    select p_case_id as artifact_id
    union all select id from public.case_documents where case_id = p_case_id
    union all select id from public.intake_drafts where case_id = p_case_id
    union all select id from public.confirmed_intakes where case_id = p_case_id
    union all select id from public.security_redaction_versions where case_id = p_case_id
  ) artifacts;

  insert into public.audit_events (
    audit_event_id, occurred_at, actor_id, actor_role, action, resource_type,
    resource_id, case_id, run_id, trace_id, summary, metadata, masked_fields
  ) values (
    p_audit_event->>'audit_event_id', (p_audit_event->>'occurred_at')::timestamptz,
    p_audit_event->>'actor_id', p_audit_event->>'actor_role', p_audit_event->>'action',
    p_audit_event->>'resource_type', p_audit_event->>'resource_id',
    null, null, null, p_audit_event->>'summary',
    coalesce(p_audit_event->'metadata', '{}'::jsonb),
    coalesce(p_audit_event->'masked_fields', '[]'::jsonb)
  );

  delete from public.audit_events
  where case_id = p_case_id
    or resource_id = any(v_artifact_ids)
    or (array_length(v_run_ids, 1) is not null and run_id = any(v_run_ids));
  delete from public.api_calls where array_length(v_run_ids, 1) is not null and run_id = any(v_run_ids);
  delete from storage.objects
  where bucket_id = 'case-documents' and name like p_case_id || '/%';
  delete from public.workflow_runs where case_id = p_case_id;
  delete from public.cases where id = p_case_id;

  return jsonb_build_object('case_id', p_case_id, 'run_ids', v_run_ids);
end;
$$;

revoke all on function public.delete_case_with_dependents(text, jsonb) from public;
grant execute on function public.delete_case_with_dependents(text, jsonb) to service_role;
