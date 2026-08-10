"""Readiness and conflict-resolution operations for intake routes."""

from datetime import datetime, timezone
from typing import Any, Literal
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError

from backend.api.services.audit import append_audit
from backend.api.dependencies import load_repository, source_workbook_name
from backend.api.services.workflow_execution import persisted_upload_revision_candidate
from opc_mis.case_lifecycle import ensure_initial_revision
from opc_mis.contracts import CaseIntake, ConfirmedIntake, ConfirmIntakeRequest, EvidenceGateResult, IntakeDraftPayload, NormalizedIntakeDraft
from opc_mis.fact_deltas import detect_revision_candidate, snapshot_from_confirmed_intake
from opc_mis.intake_readiness import evaluate_intake_readiness
from opc_mis.persistence import get_persistence_store
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package


class IntakeReadinessRequest(BaseModel):
    intake: IntakeDraftPayload | None = None
    correction_reasons: dict[str, str] = Field(default_factory=dict)
    evidence_map: dict[str, list[str]] | None = None


class ConflictResolutionRequest(BaseModel):
    field: str
    resolution_type: Literal["accept_suggestion", "alternative_value", "request_documents"]
    selected_value: Any | None = None
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)


class EntityResolutionSelection(BaseModel):
    customer_id: str
    contract_id: str | None = None
    confirmed_by: str = "operator"


def draft_with_readiness(
    draft: NormalizedIntakeDraft | dict[str, Any],
    documents: list[dict[str, Any]],
    correction_reasons: dict[str, str] | None = None,
) -> NormalizedIntakeDraft:
    normalized = NormalizedIntakeDraft.model_validate(draft)
    readiness = evaluate_intake_readiness(
        normalized.normalized_intake,
        documents=documents,
        evidence_map=normalized.evidence_map,
        conflicting_fields=normalized.conflicting_fields,
        correction_reasons=correction_reasons,
    )
    return normalized.model_copy(update={"readiness": readiness})


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def confirm_case_intake(
    case_id: str,
    request: ConfirmIntakeRequest,
    principal: Any,
) -> ConfirmedIntake:
    store = get_persistence_store()
    _case_exists(case_id)
    active_confirmed = store.latest_confirmed_intake(case_id)
    draft_record = store.latest_draft(case_id)
    if draft_record is None:
        raise HTTPException(status_code=409, detail="Normalize the case before confirming intake.")
    draft = NormalizedIntakeDraft.model_validate(draft_record)
    candidate = request.intake or draft.normalized_intake
    unresolved_conflicts = [
        conflict
        for conflict in draft.conflicting_fields
        if conflict.get("requires_resolution", True)
        and conflict.get("field") not in request.correction_reasons
    ]
    if unresolved_conflicts:
        raise HTTPException(status_code=422, detail={"error_code": "INTAKE_CONFLICTS_UNRESOLVED", "user_safe_message": "Resolve required field conflicts before confirming intake.", "conflicting_fields": unresolved_conflicts})
    documents = store.documents_for_case(case_id)
    evidence_map = _evidence_map(request.evidence_map, documents) if request.evidence_map is not None else draft.evidence_map
    readiness = evaluate_intake_readiness(candidate, documents=documents, evidence_map=evidence_map, conflicting_fields=draft.conflicting_fields, correction_reasons=request.correction_reasons)
    if not readiness.can_start_analysis:
        raise HTTPException(status_code=422, detail={"error_code": "INTAKE_NOT_READY", "user_safe_message": "Báº£n intake chÆ°a Ä‘á»§ Ä‘iá»u kiá»‡n Ä‘á»ƒ xÃ¡c nháº­n.", "readiness": readiness.model_dump()})
    try:
        intake = CaseIntake.model_validate(candidate.model_dump(exclude_none=True))
    except ValidationError as error:
        raise HTTPException(status_code=422, detail="Báº£n intake khÃ´ng há»£p lá»‡.") from error
    revision_history = store.revisions_for_case(case_id)
    intake_payload = intake.model_dump(mode="json", exclude_none=True)
    if active_confirmed is not None and active_confirmed.get("draft_id") == draft.draft_id and CaseIntake.model_validate(active_confirmed.get("intake", {})).model_dump(mode="json", exclude_none=True) == intake_payload and active_confirmed.get("evidence_map", {}) == evidence_map:
        baseline_revision = revision_history[0] if revision_history else ensure_initial_revision(store=store, case_id=case_id, intake=intake_payload, evidence_map=evidence_map, actor_id=request.confirmed_by or principal.subject, created_at=str(active_confirmed["confirmed_at"]))
        return ConfirmedIntake.model_validate({**active_confirmed, "active_revision_id": baseline_revision["revision_id"], "revision_candidate": None})
    original = draft.normalized_intake.model_dump()
    corrected = candidate.model_dump()
    resolved_conflict_fields = {str(conflict.get("field")) for conflict in draft.conflicting_fields if conflict.get("requires_resolution", True) and conflict.get("field") in request.correction_reasons}
    corrections = [{"field": field, "before": original.get(field), "after": value, "reason": request.correction_reasons.get(field, "operator_confirmation"), "source_evidence_ids": list(evidence_map.get(field, [])), "edited_by": request.confirmed_by, "edited_at": now_iso()} for field, value in corrected.items() if value != original.get(field) or field in resolved_conflict_fields]
    confirmed = ConfirmedIntake(confirmed_intake_id=f"INTAKE-{uuid.uuid4().hex[:12].upper()}", case_submission_id=case_id, draft_id=draft.draft_id, intake=intake, confirmed_by=request.confirmed_by, confirmed_at=datetime.now(timezone.utc).astimezone(), evidence_map=evidence_map, corrections=corrections)
    if revision_history:
        parent_revision = revision_history[0]
        parent_snapshot = store.fact_snapshot(case_id, parent_revision["revision_id"])
        if parent_snapshot is not None:
            after_facts = snapshot_from_confirmed_intake(intake.model_dump(mode="json", exclude_none=True))
            changed_fields = [field for field, after in after_facts.items() if field in parent_snapshot["facts"] and parent_snapshot["facts"][field] != after]
            if changed_fields:
                try:
                    detect_revision_candidate(case_id=case_id, parent_revision_id=parent_revision["revision_id"], source="new_document", before_facts=parent_snapshot["facts"], after_facts={field: after_facts[field] for field in changed_fields}, evidence_map=evidence_map)
                except (ValueError, ValidationError) as error:
                    raise HTTPException(status_code=422, detail={"error_code": "REVISION_CANDIDATE_INVALID", "user_safe_message": "TÃ i liá»‡u má»›i cÃ³ thay Ä‘á»•i chÆ°a há»£p lá»‡ hoáº·c chÆ°a cÃ³ nguá»“n xÃ¡c nháº­n cho dá»¯ kiá»‡n thay Ä‘á»•i.", "detail": str(error)}) from error
    lifecycle_status = "candidate" if revision_history else "active"
    confirmed = confirmed.model_copy(update={"lifecycle_status": lifecycle_status})
    store.save_confirmed_intake(confirmed.model_dump())
    baseline_revision = revision_history[0] if revision_history else ensure_initial_revision(store=store, case_id=case_id, intake=intake.model_dump(mode="json", exclude_none=True), evidence_map=evidence_map, actor_id=request.confirmed_by or principal.subject, created_at=confirmed.confirmed_at.isoformat(timespec="seconds"))
    upload_candidate_payload = persisted_upload_revision_candidate(store, case_id, active_confirmed) if lifecycle_status == "candidate" else None
    confirmed = confirmed.model_copy(update={"active_revision_id": baseline_revision["revision_id"], "revision_candidate": upload_candidate_payload})
    store.update_case_status(case_id, "revision_preview_ready" if lifecycle_status == "candidate" else "intake_confirmed")
    append_audit(principal, action="upload_revision_candidate_prepared" if lifecycle_status == "candidate" else "intake_confirmed", resource_type="confirmed_intake", resource_id=confirmed.confirmed_intake_id, case_id=case_id, summary=f"Confirmed normalized intake for case {case_id}.", metadata={"draft_id": draft.draft_id, "correction_count": len(corrections), "revision_id": baseline_revision["revision_id"], "decision_version": baseline_revision["revision_number"], "lifecycle_status": lifecycle_status}, masked_fields=["customer_id", "contract_id", "opportunity_id"])
    return confirmed


def _case_exists(case_id: str) -> None:
    if get_persistence_store().get_case(case_id) is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")


def _evidence_map(evidence_map: dict[str, list[str]], documents: list[dict[str, Any]]) -> dict[str, list[str]]:
    valid = {str(block.get("evidence_id")) for document in documents for block in document.get("blocks", []) if block.get("evidence_id")}
    if any(str(reference) not in valid for refs in evidence_map.values() for reference in refs):
        raise HTTPException(status_code=422, detail={"error_code": "INVALID_EVIDENCE_REFERENCE", "user_safe_message": "Báº±ng chá»©ng Ä‘Æ°á»£c chá»n khÃ´ng thuá»™c há»“ sÆ¡ hiá»‡n táº¡i."})
    return {str(field): [str(reference) for reference in refs] for field, refs in evidence_map.items()}


def get_readiness(case_id: str) -> dict[str, Any]:
    store = get_persistence_store(); _case_exists(case_id)
    draft = store.latest_draft(case_id)
    if draft is None: raise HTTPException(status_code=404, detail="No normalized intake draft was found.")
    normalized = NormalizedIntakeDraft.model_validate(draft)
    reasons = {item["field"]: item["reason"] for item in draft.get("conflict_resolutions") or [] if item.get("resolution_type") in {"accept_suggestion", "alternative_value"}}
    return evaluate_intake_readiness(normalized.normalized_intake, documents=store.documents_for_case(case_id), evidence_map=normalized.evidence_map, conflicting_fields=normalized.conflicting_fields, correction_reasons=reasons).model_dump()


def latest_draft(case_id: str) -> NormalizedIntakeDraft:
    store = get_persistence_store()
    _case_exists(case_id)
    draft = store.latest_draft(case_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="No normalized intake draft was found.")
    return draft_with_readiness(draft, store.documents_for_case(case_id))


def entity_resolution(case_id: str) -> dict[str, Any]:
    confirmed = get_persistence_store().latest_confirmed_intake(case_id)
    if confirmed is None:
        raise HTTPException(status_code=409, detail="Confirm intake before entity resolution.")
    return resolve_match(
        CaseIntake.model_validate(confirmed["intake"]),
        load_repository(),
    ).model_dump(mode="json")


def evidence_gate(case_id: str) -> EvidenceGateResult:
    store = get_persistence_store()
    confirmed = store.latest_confirmed_intake(case_id)
    if confirmed is None:
        raise HTTPException(status_code=409, detail="Confirm intake before running the evidence gate.")
    intake = CaseIntake.model_validate(confirmed["intake"])
    repository = load_repository()
    match_result = resolve_match(intake, repository)
    if match_result.match_status != "matched":
        from opc_mis.evidence_gate import evaluate_evidence_gate

        return evaluate_evidence_gate(
            intake,
            match_result,
            None,
            evidence_refs=[reference for refs in confirmed.get("evidence_map", {}).values() for reference in refs],
        )
    return build_case_package(
        intake,
        repository,
        match_result,
        evidence_map=confirmed.get("evidence_map", {}),
        source_documents=store.documents_for_case(case_id),
        source_workbook=source_workbook_name(),
    ).evidence_gate_result


def confirm_entity_resolution(
    case_id: str,
    request: EntityResolutionSelection,
) -> ConfirmedIntake:
    store = get_persistence_store()
    confirmed_record = store.latest_confirmed_intake(case_id)
    if confirmed_record is None:
        raise HTTPException(status_code=409, detail="Confirm intake before entity resolution.")
    repository = load_repository()
    if repository.find_customer(request.customer_id) is None:
        raise HTTPException(status_code=422, detail="Selected customer candidate does not exist.")
    if request.contract_id:
        contract = repository.find_contract(request.contract_id)
        if contract is None or contract.get("customer_id") != request.customer_id:
            raise HTTPException(status_code=422, detail="Selected contract does not belong to the customer.")
    intake_data = dict(confirmed_record["intake"])
    intake_data["customer_id"] = request.customer_id
    if request.contract_id:
        intake_data["contract_id"] = request.contract_id
    corrected = ConfirmedIntake(
        **{
            **confirmed_record,
            "intake": CaseIntake.model_validate(intake_data),
            "confirmed_by": request.confirmed_by,
            "corrections": [
                *confirmed_record.get("corrections", []),
                {
                    "field": "entity_resolution",
                    "before": confirmed_record["intake"].get("customer_id"),
                    "after": request.customer_id,
                    "reason": "operator_confirmed_candidate",
                    "edited_by": request.confirmed_by,
                    "edited_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                },
            ],
        }
    )
    store.save_confirmed_intake(corrected.model_dump())
    return corrected


def preview_readiness(case_id: str, request: IntakeReadinessRequest) -> dict[str, Any]:
    store = get_persistence_store(); _case_exists(case_id)
    draft = store.latest_draft(case_id)
    if draft is None: raise HTTPException(status_code=409, detail="Normalize the case before checking readiness.")
    normalized = NormalizedIntakeDraft.model_validate(draft); documents = store.documents_for_case(case_id)
    evidence_map = _evidence_map(request.evidence_map, documents) if request.evidence_map is not None else normalized.evidence_map
    return evaluate_intake_readiness(request.intake or normalized.normalized_intake, documents=documents, evidence_map=evidence_map, conflicting_fields=normalized.conflicting_fields, correction_reasons=request.correction_reasons).model_dump()


def resolve_conflict(case_id: str, request: ConflictResolutionRequest, principal: Any) -> dict[str, Any]:
    store = get_persistence_store(); _case_exists(case_id); record = store.latest_draft(case_id)
    if record is None: raise HTTPException(status_code=409, detail="Normalize the case before resolving conflicts.")
    draft = NormalizedIntakeDraft.model_validate(record); conflict = next((item for item in draft.conflicting_fields if item.get("field") == request.field), None)
    if conflict is None: raise HTTPException(status_code=404, detail="No conflict was found for this field.")
    if request.resolution_type == "accept_suggestion": selected = conflict.get("recommended_value")
    elif request.resolution_type == "alternative_value":
        if request.selected_value is None or str(request.selected_value).strip() == "": raise HTTPException(status_code=422, detail="An alternative value is required.")
        selected = request.selected_value
    else: selected = None
    resolutions = [item for item in record.get("conflict_resolutions") or [] if item.get("field") != request.field]
    resolutions.append({"field": request.field, "resolution_type": request.resolution_type, "selected_value": selected, "reason": request.reason, "actor": principal.subject, "occurred_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"), "evidence_ids": request.evidence_ids or conflict.get("evidence_ids", [])})
    store.save_conflict_resolution(draft.draft_id, resolutions)
    reasons = {item["field"]: item["reason"] for item in resolutions if item["resolution_type"] in {"accept_suggestion", "alternative_value"}}
    readiness = evaluate_intake_readiness(draft.normalized_intake, documents=store.documents_for_case(case_id), evidence_map=draft.evidence_map, conflicting_fields=draft.conflicting_fields, correction_reasons=reasons)
    append_audit(principal, action="conflict_resolution_submitted", resource_type="intake_draft", resource_id=draft.draft_id, case_id=case_id, summary=f"Founder resolved conflict on field {request.field}: {request.resolution_type}.", metadata={"field": request.field, "resolution_type": request.resolution_type, "selected_value": selected, "reason": request.reason, "evidence_ids": request.evidence_ids or conflict.get("evidence_ids", [])})
    return {"draft": draft.model_copy(update={"readiness": readiness}).model_dump(mode="json"), "resolution": resolutions[-1]}
