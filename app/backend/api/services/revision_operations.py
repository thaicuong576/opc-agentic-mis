"""Domain operations shared by revision routes and tests."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from backend.api.dependencies import load_repository, source_workbook_name, workbook_path
from backend.api.services.streaming import sse_message
from backend.api.services.audit import append_audit
from opc_mis.agents.decision.production import ProductionDecisionExecutor
from opc_mis.agents.finance.production import ProductionFinanceExecutor
from opc_mis.agents.risk.production import ProductionRiskExecutor
from opc_mis.audit import audit_event
from opc_mis.case_revisions import FactChange, RevisionCandidate, route_impact
from opc_mis.configuration import runtime_configuration_snapshot
from opc_mis.contracts import CaseIntake
from opc_mis.finals_runner import execute_case_revision, resolve_revision_artifact_records
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.fact_deltas import apply_fact_changes, detect_revision_candidate, snapshot_from_confirmed_intake, validate_candidate
from opc_mis.revision_conversation import RevisionInterpretation
from opc_mis.runtime_events import RuntimeEvent, RuntimeEventEmitter
from pydantic import ValidationError


_CASE_ENTITY_TOKEN = re.compile(r"\b(?:CUS|CON)-[A-Za-z0-9_-]+\b", re.IGNORECASE)


def unrelated_revision_scope_reason(
    *, message: str, confirmed_intake: dict[str, Any] | None
) -> str | None:
    """Return a safe explanation when a revision explicitly targets another case."""
    intake = (confirmed_intake or {}).get("intake") or {}
    current = {
        str(intake.get(field) or "").strip().casefold()
        for field in ("customer_id", "contract_id")
        if str(intake.get(field) or "").strip()
    }
    foreign = {token.casefold() for token in _CASE_ENTITY_TOKEN.findall(message)} - current
    if not foreign:
        return None
    return (
        "Yêu cầu đang nêu mã khách hàng hoặc hợp đồng không thuộc hồ sơ đang mở. "
        "Hệ thống không thể áp crisis này vào case hiện tại vì không có liên kết "
        "bằng chứng giữa dữ kiện đó và customer/contract của hồ sơ."
    )


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def persisted_upload_candidate(store: Any, case_id: str) -> dict[str, Any] | None:
    candidate_intake, confirmed, revisions = store.latest_candidate_intake(case_id), store.latest_confirmed_intake(case_id), store.revisions_for_case(case_id)
    if candidate_intake is None or not revisions or (confirmed and candidate_intake.get("draft_id") == confirmed.get("draft_id") and candidate_intake.get("intake", {}) == confirmed.get("intake", {}) and candidate_intake.get("evidence_map", {}) == confirmed.get("evidence_map", {})):
        return None
    parent = revisions[0]
    try:
        if datetime.fromisoformat(str(candidate_intake["confirmed_at"])) <= datetime.fromisoformat(str(parent["confirmed_at"])):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    snapshot = store.fact_snapshot(case_id, parent["revision_id"])
    if snapshot is None:
        return None
    after = snapshot_from_confirmed_intake(candidate_intake.get("intake", {}))
    changed = [field for field, value in after.items() if field in snapshot["facts"] and snapshot["facts"][field] != value]
    try:
        business = list(detect_revision_candidate(case_id=case_id, parent_revision_id=parent["revision_id"], source="new_document", before_facts=snapshot["facts"], after_facts={field: after[field] for field in changed}, evidence_map=candidate_intake.get("evidence_map", {})).changes) if changed else []
        dossier = FactChange(change_type="evidence_change", field="dossier_version", before=(confirmed or {}).get("confirmed_intake_id") or f"REVISION:{parent['revision_id']}", after=candidate_intake["confirmed_intake_id"], unit="version", source_refs=[candidate_intake["confirmed_intake_id"]])
        candidate = RevisionCandidate(case_id=case_id, parent_revision_id=parent["revision_id"], source="new_document", changes=[*business, dossier])
    except (ValueError, ValidationError):
        return None
    return {"candidate": candidate.model_dump(mode="json"), "candidate_intake_id": candidate_intake["confirmed_intake_id"]}


def preview_candidate(store: Any, case_id: str, request: Any):
    if store.get_case(case_id) is None:
        raise HTTPException(404, f"Case not found: {case_id}")
    parent = store.revision_for_case(case_id, request.parent_revision_id)
    if parent is None:
        raise HTTPException(404, "Parent revision not found.")
    history = store.revisions_for_case(case_id)
    if not history or history[0]["revision_id"] != request.parent_revision_id:
        raise HTTPException(409, "Revision candidate must use the latest confirmed revision.")
    snapshot = store.fact_snapshot(case_id, request.parent_revision_id)
    if snapshot is None:
        raise HTTPException(409, "Parent revision has no fact snapshot.")
    facts = dict(snapshot["facts"])
    if request.source == "new_document":
        facts.setdefault("dossier_version", (store.latest_confirmed_intake(case_id) or {}).get("confirmed_intake_id") or f"REVISION:{request.parent_revision_id}")
    try:
        changes = validate_candidate(request.changes, facts)
        candidate = RevisionCandidate(case_id=case_id, parent_revision_id=request.parent_revision_id, source=request.source, changes=changes)
    except (ValueError, ValidationError) as error:
        raise HTTPException(422, str(error)) from error
    if request.source == "new_document":
        persisted = persisted_upload_candidate(store, case_id)
        if not persisted or not request.candidate_intake_id or persisted["candidate_intake_id"] != request.candidate_intake_id:
            raise HTTPException(409, "Upload revision must reference the current candidate intake.")
        expected = [FactChange.model_validate(item).model_dump(mode="json") for item in persisted["candidate"]["changes"]]
        if [item.model_dump(mode="json") for item in changes] != expected:
            raise HTTPException(409, "Upload revision changes must match the persisted dossier diff.")
    return candidate, {**snapshot, "facts": facts}, route_impact(candidate.changes)


def validate_revision_run(store: Any, case_id: str, revision_id: str) -> dict[str, Any]:
    if store.get_case(case_id) is None:
        raise HTTPException(404, f"Case not found: {case_id}")
    revision = store.revision_for_case(case_id, revision_id)
    if revision is None:
        raise HTTPException(404, "Revision not found.")
    latest = store.revisions_for_case(case_id)
    if not latest or latest[0]["revision_id"] != revision_id:
        raise HTTPException(409, "Only the latest confirmed revision can be run.")
    if not revision.get("parent_revision_id"):
        raise HTTPException(409, "Use the baseline run endpoint for revision 1.")
    if store.decision_report_by_version(case_id, int(revision["revision_number"])):
        raise HTTPException(409, "This revision already has an immutable Decision Report.")
    kinds = set(resolve_revision_artifact_records(store, case_id, str(revision["parent_revision_id"])))
    if not {"finance_assessment", "risk_assessment"}.issubset(kinds):
        raise HTTPException(409, "Parent revision must contain validated Finance and Risk assessments before a selective rerun can start.")
    return revision


def revision_run_record(store: Any, case_id: str, revision: dict[str, Any], run_id: str, trace_id: str) -> dict[str, Any]:
    changes = [FactChange.model_validate(item) for item in store.fact_deltas(case_id, revision["revision_id"])]
    impact = route_impact(changes)
    parent_report = store.decision_report_by_version(case_id, int(revision["revision_number"]) - 1)
    return {"run_id": run_id, "case_id": case_id, "intake_id": (store.latest_confirmed_intake(case_id) or {}).get("confirmed_intake_id"), "trace_id": trace_id, "run_status": "running", "revision_id": revision["revision_id"], "parent_run_id": (parent_report or {}).get("run_id"), "rerun_reason": ",".join(change.change_type for change in changes), "starting_stage": impact.earliest_stage, "started_at": now_iso()}


def execute_revision_run(*, store: Any, case_id: str, revision_id: str, run_id: str, trace_id: str, actor_id: str, actor_role: str, event_sink=None):
    revision = store.revision_for_case(case_id, revision_id)
    if revision is None or not revision.get("parent_revision_id"):
        raise HTTPException(409, "Run requires a confirmed child revision.")
    if store.decision_report_by_version(case_id, int(revision["revision_number"])):
        raise HTTPException(409, "This revision already has an immutable Decision Report.")
    confirmed = store.latest_confirmed_intake(case_id)
    if confirmed is None:
        raise HTTPException(409, "Confirm the normalized intake before running a revision.")
    snapshot = store.fact_snapshot(case_id, revision_id)
    if snapshot is None:
        raise HTTPException(409, "Revision fact snapshot is missing.")
    intake_data = dict(confirmed["intake"])
    for field, value in snapshot["facts"].items():
        if field in CaseIntake.model_fields:
            intake_data[field] = value
    intake = CaseIntake.model_validate(intake_data)
    repository = load_repository()
    config = runtime_configuration_snapshot(store, repository, workbook_path())
    documents = store.documents_for_case(case_id)
    package = build_case_package(intake, repository, resolve_match(intake, repository), evidence_map=confirmed.get("evidence_map", {}), source_documents=documents, source_workbook=source_workbook_name(), governance_snapshot=config["governance"], partner_catalog_snapshot=config["partners"], api_governance_snapshot=config["api_governance"])
    result = execute_case_revision(store=store, persistence_case_id=case_id, case_package=package, intake=intake, revision_id=revision_id, run_id=run_id, trace_id=trace_id, source_documents=documents, source_workbook=source_workbook_name(), finance_executor=ProductionFinanceExecutor(), risk_executor=ProductionRiskExecutor(), decision_executor=ProductionDecisionExecutor(), created_at=now_iso(), event_sink=event_sink)
    store.append_audit_event(audit_event(actor_id=actor_id, actor_role=actor_role, action="case_revision_workflow_completed", resource_type="case_revision", resource_id=revision_id, case_id=case_id, run_id=run_id, trace_id=trace_id, summary=f"Revision {revision['revision_number']} completed at {result.payload.status.terminal_state}.", metadata={"revision_number": revision["revision_number"], "starting_stage": store.get_run(run_id).get("starting_stage")}))
    return result


def conversation_case_context(store: Any, case_id: str, parent: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    case = store.get_case(case_id) or {}
    history = []
    for revision in reversed(store.revisions_for_case(case_id)):
        changes = store.fact_deltas(case_id, revision["revision_id"])
        if changes:
            history.append({"revision_number": revision.get("revision_number"), "confirmed_changes": [{key: item.get(key) for key in ("change_type", "field", "before", "after", "unit")} for item in changes]})
    intake = (store.latest_confirmed_intake(case_id) or {}).get("intake", {})
    return {"business_request": {key: case.get(key) for key in ("case_title", "request_type", "requested_action", "customer_hint")}, "active_revision": int(parent.get("revision_number") or 1), "case_scope": {"customer_and_contract_bound": bool(intake.get("customer_id") and intake.get("contract_id")), "authorized_dependencies": ["contract, order, invoice and cashflow linked to this case", "risk rules applicable to this case", "financial product conditions applicable to this case"]}, "confirmed_change_history": history[-8:], "latest_decision": {"recommendation": report.get("recommendation"), "headline": report.get("headline"), "required_conditions": report.get("required_conditions") or []}}


def interpret_conversation(*, store: Any, conversation: dict[str, Any], message: str, interpreter_factory: Any, runtime_events: dict[str, list[RuntimeEvent]]) -> dict[str, Any]:
    snapshot = store.fact_snapshot(conversation["case_id"], conversation["parent_revision_id"])
    if snapshot is None:
        raise HTTPException(409, "Parent revision has no fact snapshot.")
    now = now_iso(); store.append_revision_conversation_message({"conversation_id": conversation["conversation_id"], "role": "founder", "content": message, "payload": {}, "created_at": now})
    persisted = store.revision_conversation(conversation["case_id"], conversation["conversation_id"]) or conversation
    parent = store.revision_for_case(conversation["case_id"], conversation["parent_revision_id"]) or {}
    report = (store.decision_report_by_version(conversation["case_id"], int(parent.get("revision_number") or 1)) or {}).get("report_payload") or {}
    scope_reason = unrelated_revision_scope_reason(message=message, confirmed_intake=store.latest_confirmed_intake(conversation["case_id"]))
    if scope_reason:
        interpretation = RevisionInterpretation(status="clarification_required", agent_message=scope_reason, public_narration="The crisis request is outside the confirmed case scope, so no rerun was created.")
    else:
        try:
            interpretation = interpreter_factory().interpret(message=message, current_facts=snapshot["facts"], prior_messages=persisted.get("messages", [])[:-1], current_decision_summary={key: report.get(key) for key in ("recommendation", "headline", "executive_rationale", "required_conditions")}, case_context=conversation_case_context(store, conversation["case_id"], parent, report))
        except Exception as error:
            raise HTTPException(502, {"error_code": "REVISION_CONVERSATION_MODEL_FAILED", "message": "Decision Agent could not interpret the revision request."}) from error
    payload = interpretation.model_dump(mode="json"); store.append_revision_conversation_message({"conversation_id": conversation["conversation_id"], "role": "decision_agent", "content": interpretation.agent_message, "payload": payload, "created_at": now}); store.update_revision_conversation(conversation["conversation_id"], status=interpretation.status, interpretation=payload, updated_at=now)
    run_id = conversation.get("run_id")
    if run_id and (run := store.get_run(run_id)):
        def emit(summary: str, message_id: str, category: str = "agent") -> None:
            def sink(event: RuntimeEvent) -> None: runtime_events[run_id] = [*runtime_events.get(run_id, []), event]
            RuntimeEventEmitter(run_id=run_id, trace_id=run["trace_id"], store=store, sink=sink).emit("terminal_message_completed", stage="decision", status="completed", summary=summary, message_id=message_id, terminal_category=category, terminal_text=summary)
        ordinal = len(persisted.get("messages", [])) + 1
        if interpretation.public_narration.strip(): emit(interpretation.public_narration.strip(), f"{conversation['conversation_id']}:{ordinal}:narration")
        emit(interpretation.agent_message, f"{conversation['conversation_id']}:{ordinal}:response")
    return store.revision_conversation(conversation["case_id"], conversation["conversation_id"]) or conversation
