"""Application service for executing and streaming live workflow runs.

The provider object is deliberately explicit: route tests can replace a
dependency without importing the legacy demo application or changing global
production configuration.
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from queue import Empty, Queue
from typing import Any, Callable

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.api.dependencies import load_repository, source_workbook_name, workbook_path
from backend.api.services.runtime_state import RUN_EVENTS, RUN_TRACE_IDS
from backend.api.services.streaming import sse_message
from opc_mis.agents.decision.production import ProductionDecisionExecutor
from opc_mis.agents.finance.production import ProductionFinanceExecutor
from opc_mis.agents.risk.production import ProductionRiskExecutor
from opc_mis.audit import audit_event
from opc_mis.case_lifecycle import ensure_initial_revision, persist_baseline_result
from opc_mis.case_revisions import FactChange, RevisionCandidate, route_impact
from opc_mis.configuration import runtime_configuration_snapshot
from opc_mis.contracts import CaseIntake, DashboardPayload, NormalizedIntakeDraft, RawCaseSubmission
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.fact_deltas import detect_revision_candidate, snapshot_from_confirmed_intake
from opc_mis.graph import AgentBundle
from opc_mis.intake_readiness import evaluate_intake_readiness
from opc_mis.llm_provider import load_provider_config
from opc_mis.persistence import get_persistence_store
from opc_mis.run_case import build_default_agent_bundle, run_case_from_repository
from opc_mis.runtime_events import RuntimeEvent, RuntimeEventEmitter, runtime_event_context
from opc_mis.runtime_trace import APICallRecord, TraceRecorder, new_trace_id, trace_context
from opc_mis.workbench_events import WorkbenchEmitter


class RunCaseRequest(BaseModel):
    """Ad-hoc execution input; persisted cases run through /cases/{case_id}/run."""

    intake: CaseIntake


class RunCaseResponse(BaseModel):
    run_id: str
    trace_id: str
    payload: DashboardPayload
    events: list[RuntimeEvent]


@dataclass
class LiveRunProviders:
    """Replaceable production seams used by the live-run service."""

    load_repository: Callable[[], Any] = load_repository
    agent_bundle: Callable[[], AgentBundle] = build_default_agent_bundle
    finance_executor: Callable[[], Any] = ProductionFinanceExecutor
    risk_executor: Callable[[], Any] = ProductionRiskExecutor
    decision_executor: Callable[[], Any] = ProductionDecisionExecutor
    store: Callable[[], Any] = get_persistence_store
    new_trace: Callable[[], str] = new_trace_id


providers = LiveRunProviders()


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_run_id() -> str:
    return f"RUN-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"


def load_raw_case(case_id: str) -> RawCaseSubmission:
    record = providers.store().get_case(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return RawCaseSubmission.model_validate(record)


def execute_run(
    request: RunCaseRequest,
    *, run_id: str | None = None, trace_id: str | None = None,
    case_submission_id: str | None = None, confirmed_intake_id: str | None = None,
    prior_api_calls: list[dict[str, Any]] | None = None,
    normalization_fallbacks: list[dict[str, str]] | None = None,
    canonicalization_events: list[dict[str, str]] | None = None,
    readiness: Any | None = None, safe_business_context: dict[str, Any] | None = None,
    evidence_map: dict[str, list[str]] | None = None, source_documents: list[dict[str, Any]] | None = None,
    event_sink: Callable[[RuntimeEvent], None] | None = None,
    actor_id: str = "system", actor_role: str = "system",
) -> RunCaseResponse:
    intake = request.intake
    active_run_id, active_trace_id = run_id or new_run_id(), trace_id or providers.new_trace()
    RUN_TRACE_IDS[active_run_id] = active_trace_id
    store = providers.store()
    active_revision = None
    if case_submission_id:
        history = store.revisions_for_case(case_submission_id)
        active_revision = history[0] if history else ensure_initial_revision(
            store=store, case_id=case_submission_id,
            intake=intake.model_dump(mode="json", exclude_none=True), evidence_map=evidence_map or {},
            actor_id=actor_id, created_at=now_iso(),
        )
        if int(active_revision["revision_number"]) != 1:
            raise HTTPException(status_code=409, detail="A confirmed child revision must run through the revision workflow endpoint.")
    repository = providers.load_repository()
    configuration_snapshot = runtime_configuration_snapshot(store, repository, workbook_path())
    try:
        provider = load_provider_config().provider
    except ValueError:
        provider = os.getenv("LLM_PROVIDER", "openai")
    store.create_run({"run_id": active_run_id, "case_id": case_submission_id or intake.case_id,
        "intake_id": confirmed_intake_id, "trace_id": active_trace_id, "run_status": "running",
        "revision_id": active_revision["revision_id"] if active_revision else None,
        "starting_stage": "finance" if active_revision else None, "provider": provider,
        "route_metadata": configuration_snapshot["route_metadata"], "started_at": now_iso()})
    store.append_audit_event(audit_event(actor_id=actor_id, actor_role=actor_role, action="workflow_run_started",
        resource_type="workflow_run", resource_id=active_run_id, case_id=case_submission_id or intake.case_id,
        run_id=active_run_id, trace_id=active_trace_id, summary=f"Workflow run {active_run_id} started.",
        metadata=configuration_snapshot["route_metadata"]))
    recorder = TraceRecorder(active_trace_id)
    for call in prior_api_calls or []:
        item = dict(call, call_id=f"CALL-{uuid.uuid4().hex[:16].upper()}", trace_id=active_trace_id)
        recorder.api_calls.append(APICallRecord.model_validate(item))
    RUN_EVENTS[active_run_id] = []

    def record(runtime_event: RuntimeEvent) -> None:
        RUN_EVENTS[active_run_id] = [*RUN_EVENTS.get(active_run_id, []), runtime_event]
        if event_sink:
            event_sink(runtime_event)

    emitter = RuntimeEventEmitter(run_id=active_run_id, trace_id=active_trace_id, store=store, sink=record)
    emitter.emit("workflow_started", stage="workflow", status="running", summary=f"Workflow started for confirmed intake {intake.case_id}.", input_reference="ConfirmedIntake")
    if case_submission_id:
        emitter.emit("intake_confirmed", stage="normalization", status="completed", summary="Human-confirmed intake is ready for the Data Readiness & Evidence Gate.", input_reference="NormalizedIntakeDraft", output_reference="ConfirmedIntake", evidence_refs=[ref for refs in (evidence_map or {}).values() for ref in refs])
    for fallback in normalization_fallbacks or []:
        if fallback.get("field") and fallback.get("rule_id") and fallback.get("evidence_id"):
            emitter.emit("normalization_fallback_applied", stage="normalization", status="completed", summary=f"Applied evidence-backed fallback for {fallback['field']}.", input_reference="SafeIntakePayload v2", output_reference=fallback["rule_id"], evidence_refs=[fallback["evidence_id"]])
    if readiness is not None:
        data = readiness.model_dump() if hasattr(readiness, "model_dump") else dict(readiness)
        emitter.emit("readiness_evaluated", stage="normalization", status="completed" if data.get("can_start_analysis") else "blocked", summary="Readiness policy evaluated as ready." if data.get("can_start_analysis") else "Readiness policy found required evidence or data still missing.", input_reference=str(data.get("policy_version") or "readiness-policy"), output_reference=str(data.get("status") or "need_more_data"))
    try:
        with trace_context(recorder), runtime_event_context(emitter):
            payload = run_case_from_repository(intake=intake, repository=repository, agents=providers.agent_bundle(),
                finance_executor=providers.finance_executor(), risk_executor=providers.risk_executor(), decision_executor=providers.decision_executor(),
                source_workbook=source_workbook_name(), evidence_map=evidence_map, source_documents=source_documents,
                emitter=emitter, workbench_emitter=WorkbenchEmitter(run_id=active_run_id), governance_snapshot=configuration_snapshot["governance"],
                partner_catalog_snapshot=configuration_snapshot["partners"], api_governance_snapshot=configuration_snapshot["api_governance"])
            if active_revision is not None and payload.zone_decision_dashboard.decision_report is not None:
                payload.zone_decision_dashboard.decision_report = persist_baseline_result(store=store, case_id=case_submission_id, revision=active_revision, run_id=active_run_id, payload=payload, created_at=now_iso())
            emitter.emit("workflow_finished", stage="workflow", status=payload.status.terminal_state, summary=f"Workflow finished at {payload.status.terminal_state}.", output_reference="DashboardPayload")
    except Exception as error:
        diagnostic = capture_diagnostic(error, error_code="WORKFLOW_EXECUTION_FAILED", stage="workflow", operation="run_case_from_repository", safe_message="Workflow stopped because of a technical error.", case_id=case_submission_id or intake.case_id, revision_id=active_revision.get("revision_id") if active_revision else None, run_id=active_run_id, trace_id=active_trace_id)
        emitter.emit("workflow_failed", stage="workflow", status="failed", summary="Workflow stopped because of a technical error; existing trace was preserved.", **diagnostic.runtime_fields())
        store.finish_run(active_run_id, {"run_status": "failed", "provider": provider, "route_metadata": {**configuration_snapshot["route_metadata"], **recorder.route_metadata()}, "finished_at": now_iso()})
        store.save_api_calls(active_run_id, [item.model_dump() for item in recorder.api_calls])
        raise
    events, route_metadata = emitter.events, {**configuration_snapshot["route_metadata"], **recorder.route_metadata()}
    route_items = route_metadata["routes"]
    store.finish_run(active_run_id, {"run_status": payload.status.terminal_state, "provider": provider,
        "model_route": ",".join(dict.fromkeys(item.get("model_route") or "" for item in route_items)).strip(","),
        "route_metadata": route_metadata, "result_payload": payload.model_dump(mode="json"), "finished_at": now_iso()})
    store.save_events(active_run_id, [item.model_dump(mode="json") for item in events])
    store.save_api_calls(active_run_id, [item.model_dump() for item in recorder.api_calls])
    store.save_outputs(active_run_id, payload.model_dump(mode="json"), now_iso())
    store.append_audit_event(audit_event(actor_id=actor_id, actor_role=actor_role, action="workflow_run_completed", resource_type="workflow_run", resource_id=active_run_id, case_id=case_submission_id or intake.case_id, run_id=active_run_id, trace_id=active_trace_id, summary=f"Workflow run {active_run_id} finished at {payload.status.terminal_state}.", metadata={"terminal_state": payload.status.terminal_state, **configuration_snapshot["route_metadata"]}))
    return RunCaseResponse(run_id=active_run_id, trace_id=active_trace_id, payload=payload, events=events)


def persisted_upload_revision_candidate(store: Any, case_id: str, active_confirmed: dict[str, Any] | None = None) -> dict[str, Any] | None:
    confirmed, active_confirmed, revisions = store.latest_candidate_intake(case_id), active_confirmed or store.latest_confirmed_intake(case_id), store.revisions_for_case(case_id)
    if confirmed is None or not revisions or (active_confirmed is not None and confirmed.get("draft_id") == active_confirmed.get("draft_id") and confirmed.get("intake", {}) == active_confirmed.get("intake", {}) and confirmed.get("evidence_map", {}) == active_confirmed.get("evidence_map", {})):
        return None
    parent = revisions[0]
    try:
        if datetime.fromisoformat(str(confirmed["confirmed_at"])) <= datetime.fromisoformat(str(parent["confirmed_at"])):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    snapshot = store.fact_snapshot(case_id, parent["revision_id"])
    if snapshot is None:
        return None
    after = snapshot_from_confirmed_intake(confirmed.get("intake", {}))
    changed = [field for field, value in after.items() if field in snapshot["facts"] and snapshot["facts"][field] != value]
    try:
        business = list(detect_revision_candidate(case_id=case_id, parent_revision_id=parent["revision_id"], source="new_document", before_facts=snapshot["facts"], after_facts={field: after[field] for field in changed}, evidence_map=confirmed.get("evidence_map", {})).changes) if changed else []
        candidate = RevisionCandidate(case_id=case_id, parent_revision_id=parent["revision_id"], source="new_document", changes=[*business, FactChange(change_type="evidence_change", field="dossier_version", before=(active_confirmed or {}).get("confirmed_intake_id") or f"REVISION:{parent['revision_id']}", after=confirmed["confirmed_intake_id"], unit="version", source_refs=[confirmed["confirmed_intake_id"]])])
    except ValueError:
        return None
    impact = route_impact(candidate.changes)
    before_docs, after_docs = set((active_confirmed or {}).get("intake", {}).get("attached_documents") or []), set(confirmed.get("intake", {}).get("attached_documents") or [])
    return {"candidate": candidate.model_dump(mode="json"), "candidate_intake_id": confirmed["confirmed_intake_id"], "document_diff": {"added": sorted(after_docs - before_docs), "removed": sorted(before_docs - after_docs), "retained": sorted(before_docs & after_docs)}, "impact_explanation": f"Dossier version changed; {len(impact.stages_to_run)} agents must rerun from {impact.earliest_stage}.", "impact_plan": impact.model_dump(mode="json"), "no_material_change": False, "mutated": False}


def confirmed_case_run_arguments(case_id: str, principal: Any) -> dict[str, Any]:
    store = providers.store(); load_raw_case(case_id)
    confirmed = store.latest_confirmed_intake(case_id)
    candidate = persisted_upload_revision_candidate(store, case_id, confirmed)
    if candidate is not None:
        raise HTTPException(status_code=409, detail={"error_code": "REVISION_CONFIRMATION_REQUIRED", "revision_candidate": candidate})
    if confirmed is None:
        raise HTTPException(status_code=409, detail="Confirm the normalized intake before running agents.")
    draft_record = store.latest_draft(case_id)
    if draft_record is None or confirmed["draft_id"] != draft_record["draft_id"]:
        raise HTTPException(status_code=409, detail="Confirm the latest normalized intake before running agents.")
    draft = NormalizedIntakeDraft.model_validate(draft_record)
    readiness = evaluate_intake_readiness(confirmed["intake"], documents=store.documents_for_case(case_id), evidence_map=confirmed.get("evidence_map", {}), conflicting_fields=draft.conflicting_fields, correction_reasons={item.get("field", ""): item.get("reason", "confirmed") for item in confirmed.get("corrections", [])})
    if not readiness.can_start_analysis:
        raise HTTPException(status_code=409, detail={"error_code": "INTAKE_NOT_READY", "readiness": readiness.model_dump()})
    return {"request": RunCaseRequest(intake=CaseIntake.model_validate(confirmed["intake"])), "case_submission_id": case_id, "confirmed_intake_id": confirmed["confirmed_intake_id"], "prior_api_calls": store.api_calls_for_run(f"NORMALIZE-{confirmed['draft_id']}"), "normalization_fallbacks": draft.normalization_fallbacks, "canonicalization_events": draft.canonicalization_events, "readiness": readiness, "safe_business_context": (store.latest_security_redaction_version(case_id) or {}).get("safe_intake_payload", {}).get("safe_business_context", {}), "evidence_map": confirmed.get("evidence_map", {}), "source_documents": store.documents_for_case(case_id), "actor_id": principal.subject, "actor_role": principal.role}


def stream_case_response(request: RunCaseRequest, **arguments: Any) -> StreamingResponse:
    run_id, trace_id = new_run_id(), providers.new_trace(); RUN_TRACE_IDS[run_id] = trace_id
    def stream():
        yield ": stream-open\n\n"; queue: Queue[RuntimeEvent] = Queue()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(execute_run, request, run_id=run_id, trace_id=trace_id, event_sink=queue.put, **arguments)
            while not future.done() or not queue.empty():
                try:
                    item = queue.get(timeout=1); yield sse_message(item.event_type, item.model_dump(mode="json"), event_id=item.sequence_no)
                except Empty:
                    yield ": heartbeat\n\n"
            try:
                result = future.result()
            except Exception:
                yield sse_message("stream_error", {"run_id": run_id, "error_code": "WORKFLOW_EXECUTION_FAILED", "user_safe_message": "Unable to complete the workflow. Please try again."}); return
            yield sse_message("run_result", result.model_dump(mode="json"))
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no", "X-Run-ID": run_id})
