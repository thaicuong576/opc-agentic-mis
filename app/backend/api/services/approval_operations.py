"""Founder approval transitions and revision-composer contracts."""

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, model_validator

from backend.api.services.audit import append_audit
from backend.api.services.runtime_state import RUN_EVENTS
from opc_mis.contracts import DashboardPayload
from opc_mis.governance import now_iso
from opc_mis.persistence import get_persistence_store
from opc_mis.runtime_events import RuntimeEvent, RuntimeEventEmitter


class FounderApprovalRequest(BaseModel):
    run_id: str
    action: str
    note: str | None = None
    acted_by: str = "founder"

    @model_validator(mode="after")
    def require_action_note(self) -> "FounderApprovalRequest":
        if self.action in {"reject", "request_revision"} and not (self.note or "").strip():
            raise ValueError("A note is required for rejection or revision request.")
        return self


SUPPORTED_REVISION_CHANGES = [
    {"change_type": "deadline_change", "fields": ["deadline_change_days", "expected_start_date", "delivery_deadline", "deadline_days"], "affected_from": "risk"},
    {"change_type": "cost_change", "fields": ["cost_change_vnd", "cost_change_percent", "estimated_cost", "direct_cost"], "affected_from": "finance"},
    {"change_type": "payment_change", "fields": ["payment_delay_days", "payment_terms", "payment_due_date", "payment_percentage"], "affected_from": "finance"},
    {"change_type": "finance_condition_change", "fields": ["collateral_ratio_delta", "interest_rate", "fee", "collateral", "financing_requirements"], "affected_from": "decision"},
    {"change_type": "scope_change", "fields": ["province_count", "location_scope", "quantity", "provinces", "orders", "opportunity_description"], "affected_from": "finance"},
]


def revision_composer_contract(*, case_id: str, parent_revision_id: str | None, decision_version: int | None, status: str = "awaiting_founder_changes") -> dict[str, Any]:
    return {"status": status, "case_id": case_id, "parent_revision_id": parent_revision_id, "decision_version": decision_version, "supported_changes": SUPPORTED_REVISION_CHANGES, "confirmation_endpoint": f"/cases/{case_id}/revisions"}


def pending_founder_revision_composer(store: Any, case_id: str) -> dict[str, Any] | None:
    """Restore a persisted Founder revision request until its child exists."""
    revisions = store.revisions_for_case(case_id)
    if not revisions:
        return None
    latest_revision = revisions[0]
    for run in store.runs_for_case(case_id):
        payload = run.get("result_payload") or {}
        if payload.get("status", {}).get("approval_status") != "revision_requested":
            continue
        report = payload.get("zone_decision_dashboard", {}).get("decision_report") or {}
        decision_version = int(report.get("decision_version") or (store.revision_for_case(case_id, run.get("revision_id")) or {}).get("revision_number") or 1)
        if int(latest_revision["revision_number"]) > decision_version:
            return None
        return revision_composer_contract(case_id=case_id, parent_revision_id=run.get("revision_id") or latest_revision["revision_id"], decision_version=decision_version)
    return None


def founder_approval(request: FounderApprovalRequest, principal: Any) -> dict[str, Any]:
    if request.action not in {"approve_with_conditions", "reject", "request_revision"}:
        raise HTTPException(status_code=422, detail="Unsupported founder approval action.")
    store = get_persistence_store()
    run = store.get_run(request.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {request.run_id}")
    payload = run.get("result_payload")
    if not payload:
        raise HTTPException(status_code=409, detail="Run has no Decision Card to approve.")
    current_approval_status = payload.get("status", {}).get("approval_status")
    if request.action == "request_revision" and current_approval_status == "revision_requested":
        revisions = store.revisions_for_case(run.get("case_id"))
        report = payload.get("zone_decision_dashboard", {}).get("decision_report") or {}
        decision_version = int(report.get("decision_version") or (store.revision_for_case(run.get("case_id"), run.get("revision_id")) or {}).get("revision_number") or 1)
        parent_revision_id = run.get("revision_id") or (revisions[0]["revision_id"] if revisions else None)
        approval_panel = payload.get("zone_decision_dashboard", {}).get("approval_panel", {})
        return {"run_id": request.run_id, "approval_status": "revision_requested", "terminal_state": payload.get("status", {}).get("terminal_state", "approval_pending"), "human_approval_id": approval_panel.get("human_approval_id"), "payload": payload, "approval_history": store.approval_actions_for_run(request.run_id), "revision_composer": revision_composer_contract(case_id=run.get("case_id"), parent_revision_id=parent_revision_id, decision_version=decision_version), "idempotent_replay": True}
    if current_approval_status != "pending_founder_approval":
        raise HTTPException(status_code=409, detail="Run is not pending Founder approval.")
    status_by_action = {"approve_with_conditions": "approved_with_conditions", "reject": "rejected_by_founder", "request_revision": "revision_requested"}
    event_by_action = {"approve_with_conditions": "founder_approval_recorded", "reject": "founder_rejection_recorded", "request_revision": "revision_requested"}
    approval_status = status_by_action[request.action]
    terminal_state = "approval_pending" if request.action == "request_revision" else "decision_ready"
    status = payload["status"]
    status.update({"approval_status": approval_status, "terminal_state": terminal_state, "dashboard_status": terminal_state})
    decision_zone = payload["zone_decision_dashboard"]
    decision_zone["approval_panel"].update({"requires_human_approval": request.action == "request_revision", "approval_status": approval_status, "founder_action": request.action, "founder_note": request.note, "acted_by": principal.subject, "acted_at": now_iso(), "allowed_actions": []})
    decision_card = decision_zone.get("decision_card")
    if decision_card:
        decision_card["approval_status"] = approval_status
        if request.action == "reject":
            decision_card.update({"recommended_decision": "reject_or_no_recommendation", "required_actions": ["Close the current action path"], "top_reasons": [request.note or "Founder rejected the recommendation."]})
            status["recommended_decision"] = "reject_or_no_recommendation"
        elif request.action == "approve_with_conditions" and request.note:
            decision_card["required_actions"] = list(dict.fromkeys([*decision_card.get("required_actions", []), request.note]))
    payload = DashboardPayload.model_validate(payload).model_dump(mode="json")
    action_timestamp = now_iso()
    decision_version = int((decision_zone.get("decision_report") or {}).get("decision_version") or (store.revision_for_case(run.get("case_id"), run.get("revision_id")) or {}).get("revision_number") or 1)
    store.save_approval_action({**request.model_dump(), "acted_by": principal.subject, "acted_at": action_timestamp, "decision_version": decision_version})
    persisted_actions = store.approval_actions_for_run(request.run_id)
    action_row_id = (persisted_actions[-1] if persisted_actions else {}).get("id")
    human_approval_id = f"HUMAN-APPROVAL-{action_row_id}" if action_row_id is not None else f"HUMAN-APPROVAL-{request.run_id}-{action_timestamp.replace(':', '').replace('-', '')}"
    payload["zone_decision_dashboard"]["approval_panel"].update({"human_approval_id": human_approval_id, "approval_completed_at": action_timestamp})
    append_audit(principal, action=event_by_action[request.action], resource_type="approval_action", resource_id=request.run_id, case_id=run.get("case_id"), run_id=request.run_id, trace_id=run.get("trace_id"), summary=f"Founder action recorded: {request.action}.", metadata={"action": request.action, "approval_status": approval_status}, masked_fields=["acted_by"])
    store.update_run_result(request.run_id, run_status=terminal_state, result_payload=payload, finished_at=action_timestamp)
    store.save_outputs(request.run_id, payload, action_timestamp)
    def sync_approval_event(runtime_event: RuntimeEvent) -> None:
        RUN_EVENTS[request.run_id] = [*RUN_EVENTS.get(request.run_id, []), runtime_event]
    emitter = RuntimeEventEmitter(run_id=request.run_id, trace_id=run["trace_id"], store=store, sink=sync_approval_event)
    event_details = {"input_reference": "FounderApprovalRequest", "output_reference": "ApprovalDecision", "masked_fields": ["acted_by"], "human_approval_id": human_approval_id, "decision_card_version": f"DEC-{request.run_id}"}
    emitter.emit(event_by_action[request.action], stage="approval", status="completed", summary=f"Founder action recorded: {request.action}.", **event_details)
    emitter.emit("founder_action_recorded", stage="approval", status="completed", summary="Founder action recorded for the Decision Card.", **event_details)
    if request.action != "request_revision":
        emitter.emit("decision_card_finalized", stage="decision_card", status="completed", summary=f"Decision Card finalized after Founder action: {request.action}.", input_reference="ApprovalDecision", output_reference="DecisionCard", human_approval_id=human_approval_id, decision_card_version=f"DEC-{request.run_id}")
        emitter.emit("workflow_resumed", stage="workflow", status="running", summary="Workflow resumed after Founder approval to finish the final state.", input_reference="ApprovalDecision", output_reference="DashboardPayload", human_approval_id=human_approval_id, decision_card_version=f"DEC-{request.run_id}")
    emitter.emit("workflow_finished", stage="workflow", status="completed" if request.action != "request_revision" else "approval_pending", summary=f"Workflow finished with {terminal_state} after Founder action.", input_reference="ApprovalDecision", output_reference="DashboardPayload", human_approval_id=human_approval_id, decision_card_version=f"DEC-{request.run_id}")
    revisions = store.revisions_for_case(run.get("case_id")) if request.action == "request_revision" else []
    revision_composer = revision_composer_contract(case_id=run.get("case_id"), parent_revision_id=run.get("revision_id") or (revisions[0]["revision_id"] if revisions else None), decision_version=decision_version) if request.action == "request_revision" else None
    return {"run_id": request.run_id, "approval_status": approval_status, "terminal_state": terminal_state, "human_approval_id": human_approval_id, "payload": payload, "approval_history": store.approval_actions_for_run(request.run_id), "revision_composer": revision_composer, "idempotent_replay": False}
