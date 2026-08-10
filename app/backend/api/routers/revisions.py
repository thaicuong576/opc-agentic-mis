from __future__ import annotations

import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from queue import Empty, Queue
from threading import Thread
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from backend.api.dependencies import load_repository, source_workbook_name, workbook_path
from backend.api.services.audit import append_audit
from backend.api.services.runtime_state import RUN_EVENTS, RUN_TRACE_IDS
from backend.api.services import revision_operations
from backend.api.services.streaming import sse_message
from opc_mis.access_control import require_admin, require_viewer
from opc_mis.audit import audit_event
from opc_mis.case_revisions import FactChange, RevisionCandidate, route_impact
from opc_mis.contracts import CaseIntake, DecisionReport
from opc_mis.decision_comparison import compare_decision_reports
from opc_mis.fact_deltas import apply_fact_changes, detect_revision_candidate, facts_for_revision_input, snapshot_from_confirmed_intake, validate_candidate
from opc_mis.finals_runner import execute_case_revision, resolve_revision_artifact_records
from opc_mis.configuration import runtime_configuration_snapshot
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.persistence import get_persistence_store
from opc_mis.revision_conversation import DecisionRevisionInterpreter, RevisionInterpretation
from opc_mis.runtime_events import RuntimeEvent, RuntimeEventEmitter
from opc_mis.runtime_trace import new_trace_id
from opc_mis.agents.finance.production import ProductionFinanceExecutor
from opc_mis.agents.risk.production import ProductionRiskExecutor
from opc_mis.agents.decision.production import ProductionDecisionExecutor


router = APIRouter()


class RevisionCandidateRequest(BaseModel):
    parent_revision_id: str = Field(min_length=1)
    source: Literal["new_document", "founder_revision", "crisis_card"]
    changes: list[FactChange] = Field(min_length=1)
    candidate_intake_id: str | None = None


class ConfirmRevisionRequest(RevisionCandidateRequest):
    confirmed_by: str = Field(default="founder", min_length=1)


class RevisionConversationStartRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    run_id: str | None = None


class RevisionConversationMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _run_id() -> str:
    return f"RUN-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"


def _sse(event_name: str, payload: dict | str, event_id: int | None = None) -> str:
    return sse_message(event_name, payload, event_id=event_id)


def _preview(case_id: str, request: RevisionCandidateRequest):
    return revision_operations.preview_candidate(get_persistence_store(), case_id, request)


def _persisted_upload_candidate(store: Any, case_id: str) -> dict[str, Any] | None:
    return revision_operations.persisted_upload_candidate(store, case_id)


def _confirm(case_id: str, request: ConfirmRevisionRequest, principal: Any) -> dict[str, Any]:
    store = get_persistence_store()
    candidate, snapshot, impact = _preview(case_id, request)
    history = store.revisions_for_case(case_id)
    now = _now()
    revision = {"revision_id": f"REV-{uuid.uuid4().hex[:12].upper()}", "case_id": case_id, "revision_number": int(history[0]["revision_number"]) + 1, "parent_revision_id": candidate.parent_revision_id, "source": candidate.source, "status": "confirmed", "created_by": request.confirmed_by or principal.subject, "created_at": now, "confirmed_at": now}
    facts = apply_fact_changes(snapshot["facts"], candidate.changes)
    evidence = {key: list(value) for key, value in (snapshot.get("evidence_map") or {}).items()}
    for change in candidate.changes:
        evidence[change.field] = list(change.source_refs)
    try:
        store.append_confirmed_revision(revision=revision, facts=facts, evidence_map=evidence, deltas=[change.model_dump(mode="json") for change in candidate.changes], created_at=now, candidate_intake_id=request.candidate_intake_id if candidate.source == "new_document" else None)
    except (ValueError, ValidationError) as error:
        raise HTTPException(409, str(error)) from error
    store.update_case_status(case_id, "revision_confirmed")
    append_audit(principal, action="case_revision_confirmed", resource_type="case_revision", resource_id=revision["revision_id"], case_id=case_id, summary=f"Confirmed case revision {revision['revision_number']}.", metadata={"revision_number": revision["revision_number"], "parent_revision_id": candidate.parent_revision_id, "change_types": impact.change_types, "starting_stage": impact.earliest_stage, "candidate_intake_id": request.candidate_intake_id})
    return {"revision": revision, "fact_snapshot": facts, "fact_deltas": [change.model_dump(mode="json") for change in candidate.changes], "impact_plan": impact.model_dump(mode="json"), "rerun_required": True}


def _case_context(store: Any, case_id: str, parent: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    case = store.get_case(case_id) or {}
    history = []
    for revision in reversed(store.revisions_for_case(case_id)):
        changes = store.fact_deltas(case_id, revision["revision_id"])
        if changes:
            history.append({"revision_number": revision.get("revision_number"), "confirmed_changes": [{key: item.get(key) for key in ("change_type", "field", "before", "after", "unit")} for item in changes]})
    intake = (store.latest_confirmed_intake(case_id) or {}).get("intake", {})
    return {"business_request": {key: case.get(key) for key in ("case_title", "request_type", "requested_action", "customer_hint")}, "active_revision": int(parent.get("revision_number") or 1), "case_scope": {"customer_and_contract_bound": bool(intake.get("customer_id") and intake.get("contract_id")), "authorized_dependencies": ["contract, order, invoice and cashflow linked to this case", "risk rules applicable to this case", "financial product conditions applicable to this case"]}, "confirmed_change_history": history[-8:], "latest_decision": {"recommendation": report.get("recommendation"), "headline": report.get("headline"), "required_conditions": report.get("required_conditions") or []}}


def _conversation_event(conversation: dict[str, Any], summary: str, message_id: str, category: str = "agent") -> None:
    run_id = conversation.get("run_id")
    if not run_id or (run := get_persistence_store().get_run(run_id)) is None:
        return
    def sink(event: RuntimeEvent) -> None:
        RUN_EVENTS[run_id] = [*RUN_EVENTS.get(run_id, []), event]
    RuntimeEventEmitter(run_id=run_id, trace_id=run["trace_id"], store=get_persistence_store(), sink=sink).emit("terminal_message_completed", stage="decision", status="completed", summary=summary, message_id=message_id, terminal_category=category, terminal_text=summary)


_ENTITY_TOKEN = re.compile(r"\b(?:CUS|CON)-[A-Za-z0-9_-]+\b", re.IGNORECASE)


def _interpret(conversation: dict[str, Any], message: str) -> dict[str, Any]:
    return revision_operations.interpret_conversation(store=get_persistence_store(), conversation=conversation, message=message, interpreter_factory=DecisionRevisionInterpreter, runtime_events=RUN_EVENTS)


@router.post("/cases/{case_id}/revision-candidates")
def create_revision_candidate(case_id: str, request: RevisionCandidateRequest, _principal=Depends(require_admin)) -> dict[str, Any]:
    candidate, _snapshot, impact = _preview(case_id, request)
    return {"candidate": candidate.model_dump(mode="json"), "impact_plan": impact.model_dump(mode="json"), "mutated": False}


@router.post("/cases/{case_id}/revisions")
def confirm_case_revision(case_id: str, request: ConfirmRevisionRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    return _confirm(case_id, request, principal)


@router.post("/cases/{case_id}/revision-conversations")
def start_revision_conversation(case_id: str, request: RevisionConversationStartRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    store = get_persistence_store()
    if store.get_case(case_id) is None: raise HTTPException(404, f"Case not found: {case_id}")
    if request.run_id:
        run = store.get_run(request.run_id)
        if run is None: raise HTTPException(404, f"Run not found: {request.run_id}")
        if run.get("case_id") != case_id: raise HTTPException(409, "Run does not belong to this case.")
    revisions = store.revisions_for_case(case_id)
    if not revisions: raise HTTPException(409, "Case has no confirmed revision.")
    now = _now(); conversation = {"conversation_id": f"RCONV-{uuid.uuid4().hex[:12].upper()}", "case_id": case_id, "parent_revision_id": revisions[0]["revision_id"], "run_id": request.run_id, "status": "interpreting", "interpretation": {}, "confirmed_revision_id": None, "created_by": principal.subject, "created_at": now, "updated_at": now}
    store.create_revision_conversation(conversation)
    append_audit(principal, action="revision_conversation_started", resource_type="revision_conversation", resource_id=conversation["conversation_id"], case_id=case_id, run_id=request.run_id, summary="Founder started a Decision Agent revision conversation.", metadata={"parent_revision_id": conversation["parent_revision_id"]})
    return _interpret(conversation, request.message)


@router.post("/cases/{case_id}/revision-conversations/{conversation_id}/messages")
def continue_revision_conversation(case_id: str, conversation_id: str, request: RevisionConversationMessageRequest, _principal=Depends(require_admin)) -> dict[str, Any]:
    conversation = get_persistence_store().revision_conversation(case_id, conversation_id)
    if conversation is None: raise HTTPException(404, "Revision conversation not found.")
    if conversation["status"] == "confirmed": raise HTTPException(409, "Revision conversation is already confirmed.")
    return _interpret(conversation, request.message)


@router.get("/cases/{case_id}/revision-conversations/{conversation_id}")
def revision_conversation_detail(case_id: str, conversation_id: str, _principal=Depends(require_viewer)) -> dict[str, Any]:
    conversation = get_persistence_store().revision_conversation(case_id, conversation_id)
    if conversation is None: raise HTTPException(404, "Revision conversation not found.")
    return conversation


@router.post("/cases/{case_id}/revision-conversations/{conversation_id}/confirm")
def confirm_revision_conversation(case_id: str, conversation_id: str, principal=Depends(require_admin)) -> dict[str, Any]:
    store = get_persistence_store(); conversation = store.revision_conversation(case_id, conversation_id)
    if conversation is None: raise HTTPException(404, "Revision conversation not found.")
    if conversation.get("confirmed_revision_id"):
        return {"conversation": conversation, "revision": store.revision_for_case(case_id, conversation["confirmed_revision_id"]), "idempotent_replay": True}
    interpretation = RevisionInterpretation.model_validate(conversation.get("interpretation") or {})
    if interpretation.status != "ready" or not interpretation.changes: raise HTTPException(409, "Decision Agent still needs Founder clarification.")
    result = _confirm(case_id, ConfirmRevisionRequest(parent_revision_id=conversation["parent_revision_id"], source="founder_revision", changes=interpretation.changes, confirmed_by=principal.subject), principal)
    store.update_revision_conversation(conversation_id, status="confirmed", interpretation=interpretation.model_dump(mode="json"), updated_at=_now(), confirmed_revision_id=result["revision"]["revision_id"])
    return {**result, "conversation": store.revision_conversation(case_id, conversation_id), "idempotent_replay": False}


def _validate_run(case_id: str, revision_id: str) -> dict[str, Any]:
    return revision_operations.validate_revision_run(get_persistence_store(), case_id, revision_id)


def _record(store: Any, case_id: str, revision: dict[str, Any], run_id: str, trace_id: str) -> dict[str, Any]:
    return revision_operations.revision_run_record(store, case_id, revision, run_id, trace_id)


def _existing_run(store: Any, case_id: str, revision_id: str) -> dict[str, Any] | None:
    return next((run for run in store.runs_for_case(case_id) if run.get("revision_id") == revision_id), None)


def _run_response(run: dict[str, Any], revision: dict[str, Any], replay: bool) -> dict[str, Any]:
    return {"run_id": run["run_id"], "trace_id": run["trace_id"], "revision_id": revision["revision_id"], "decision_version": revision["revision_number"], "status": run.get("run_status", "running"), "idempotent_replay": replay, "retry_policy": "new_revision_required" if run.get("run_status") == "failed" else "single_attempt_per_revision"}


def _fail_run(store: Any, run_id: str, revision_id: str) -> None:
    if (run := store.get_run(run_id)) and run.get("run_status") == "running": store.finish_run(run_id, {"run_status": "failed", "result_payload": {"error_code": "REVISION_WORKFLOW_FAILED", "revision_id": revision_id}, "finished_at": _now()})


def _execute_revision(case_id: str, revision_id: str, run_id: str, trace_id: str, actor_id: str, actor_role: str, event_sink=None):
    return revision_operations.execute_revision_run(store=get_persistence_store(), case_id=case_id, revision_id=revision_id, run_id=run_id, trace_id=trace_id, actor_id=actor_id, actor_role=actor_role, event_sink=event_sink)


def _tail_run(store: Any, run_id: str, revision_id: str, resume_after: int = 0):
    cursor = resume_after; idle_polls = 0
    yield ": stream-open\n\n"; yield _sse("run_reused", {"run_id": run_id, "revision_id": revision_id, "idempotent_replay": True})
    while True:
        pending = [item for item in store.events_for_run(run_id) if item.get("sequence_no", 0) > cursor]
        for item in pending:
            cursor = item.get("sequence_no", cursor); yield _sse(item["event_type"], item, cursor)
        run = store.get_run(run_id)
        if run is None:
            yield _sse("stream_error", {"error_code": "RUN_NOT_FOUND", "run_id": run_id}); return
        if run.get("run_status") != "running" and not pending:
            if run.get("result_payload"): yield _sse("run_result", run["result_payload"])
            return
        idle_polls += 1
        if not pending and idle_polls % 4 == 0: yield ": heartbeat\n\n"
        time.sleep(0.25)


@router.post("/cases/{case_id}/revisions/{revision_id}/run", status_code=202)
def run_confirmed_revision(case_id: str, revision_id: str, principal=Depends(require_admin)) -> dict[str, Any]:
    store = get_persistence_store(); prior = _existing_run(store, case_id, revision_id)
    if prior:
        revision = store.revision_for_case(case_id, revision_id)
        if revision is None: raise HTTPException(404, "Revision not found.")
        return _run_response(prior, revision, True)
    revision = _validate_run(case_id, revision_id); run_id = _run_id(); trace_id = new_trace_id(); claimed_run, claimed = store.claim_revision_run(_record(store, case_id, revision, run_id, trace_id))
    if not claimed: return _run_response(claimed_run, revision, True)
    run_id, trace_id = claimed_run["run_id"], claimed_run["trace_id"]; RUN_TRACE_IDS[run_id] = trace_id
    def worker() -> None:
        try: _execute_revision(case_id=case_id, revision_id=revision_id, run_id=run_id, trace_id=trace_id, actor_id=principal.subject, actor_role=principal.role)
        except Exception: _fail_run(store, run_id, revision_id)
    Thread(target=worker, name=f"opc-mis-revision-{run_id}", daemon=True).start()
    return _run_response(claimed_run, revision, False)


@router.post("/cases/{case_id}/revisions/{revision_id}/run/stream")
def stream_confirmed_revision(case_id: str, revision_id: str, after_sequence: int = Query(default=0, ge=0), last_event_id: str | None = Header(default=None, alias="Last-Event-ID"), principal=Depends(require_admin)) -> StreamingResponse:
    try: resume_after = max(after_sequence, int(last_event_id or 0))
    except ValueError: resume_after = after_sequence
    store = get_persistence_store(); prior = _existing_run(store, case_id, revision_id)
    if prior:
        return StreamingResponse(_tail_run(store, prior["run_id"], revision_id, resume_after), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Run-Id": prior["run_id"], "X-Trace-Id": prior["trace_id"]})
    revision = _validate_run(case_id, revision_id); run_id = _run_id(); trace_id = new_trace_id(); claimed_run, claimed = store.claim_revision_run(_record(store, case_id, revision, run_id, trace_id))
    if not claimed:
        return StreamingResponse(_tail_run(store, claimed_run["run_id"], revision_id, resume_after), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Run-Id": claimed_run["run_id"], "X-Trace-Id": claimed_run["trace_id"]})
    run_id, trace_id = claimed_run["run_id"], claimed_run["trace_id"]; RUN_TRACE_IDS[run_id] = trace_id
    def stream():
        yield ": stream-open\n\n"; queue: Queue[dict[str, Any]] = Queue()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_execute_revision, case_id=case_id, revision_id=revision_id, run_id=run_id, trace_id=trace_id, actor_id=principal.subject, actor_role=principal.role, event_sink=queue.put)
            while not future.done() or not queue.empty():
                try:
                    item = queue.get(timeout=1); yield _sse(item["event_type"], item, item["sequence_no"])
                except Empty: yield ": heartbeat\n\n"
            try: result = future.result()
            except Exception:
                _fail_run(store, run_id, revision_id); yield _sse("stream_error", {"run_id": run_id, "error_code": "REVISION_WORKFLOW_FAILED", "user_safe_message": "Unable to complete the revision workflow. Review the technical trace for the blocked stage."}); return
            yield _sse("run_result", result.model_dump(mode="json"))
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no", "X-Run-ID": run_id})


@router.get("/cases/{case_id}/revisions")
def case_revisions(case_id: str, _principal=Depends(require_viewer)) -> dict[str, Any]:
    store = get_persistence_store()
    if store.get_case(case_id) is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return {"items": store.revisions_for_case(case_id)}


@router.get("/cases/{case_id}/revisions/{revision_id}")
def case_revision_detail(
    case_id: str, revision_id: str, _principal=Depends(require_viewer)
) -> dict[str, Any]:
    store = get_persistence_store()
    revision = store.revision_for_case(case_id, revision_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Revision not found.")
    snapshot = store.fact_snapshot(case_id, revision_id)
    if snapshot is not None:
        snapshot = {**snapshot, "facts": facts_for_revision_input(snapshot["facts"])}
    return {
        "revision": revision,
        "fact_snapshot": snapshot,
        "fact_deltas": store.fact_deltas(case_id, revision_id),
        "artifacts": store.artifacts_for_revision(case_id, revision_id),
    }


@router.get("/cases/{case_id}/decision-reports")
def case_decision_reports(
    case_id: str, _principal=Depends(require_viewer)
) -> dict[str, Any]:
    store = get_persistence_store()
    if store.get_case(case_id) is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    items = store.decision_reports_for_case(case_id)
    parsed_reports: list[tuple[dict[str, Any], DecisionReport]] = []
    for item in sorted(items, key=lambda value: int(value.get("decision_version") or 0)):
        try:
            report = DecisionReport.model_validate(item.get("report_payload") or {})
            parsed_reports.append((item, report))
        except (ValidationError, ValueError, TypeError, KeyError):
            continue
    for index, (item, report) in enumerate(parsed_reports):
        if index == 0:
            continue
        comparison = compare_decision_reports(
            parsed_reports[index - 1][1],
            report,
            store.fact_deltas(case_id, report.revision_id),
            history=[candidate for _, candidate in parsed_reports[: index + 1]],
        )
        item["comparison"] = comparison.model_dump(mode="json")
    return {"items": items}


@router.get("/cases/{case_id}/decision-reports/{decision_version}")
def case_decision_report_version(
    case_id: str, decision_version: int, _principal=Depends(require_viewer)
) -> dict[str, Any]:
    report = get_persistence_store().decision_report_by_version(case_id, decision_version)
    if report is None:
        raise HTTPException(status_code=404, detail="Decision Report not found.")
    return report
