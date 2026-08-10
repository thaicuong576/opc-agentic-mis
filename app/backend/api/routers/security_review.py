"""Founder Security Review routes and transient redaction-preview state."""

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.api.paths import DEFAULT_WORKBOOK_PATH
from backend.api.services.audit import append_audit
from opc_mis.access_control import require_admin, require_viewer
from opc_mis.contracts import RawCaseSubmission
from opc_mis.persistence import get_persistence_store
from opc_mis.phrase_redaction import find_phrase_occurrences
from opc_mis.security_review import (
    build_security_review,
    configured_qwen_detector,
    review_matches_documents,
    role_safe_security_review,
)


router = APIRouter()
REDACTION_PREVIEWS: dict[str, dict[str, Any]] = {}


class ManualSecurityRedactionRequest(BaseModel):
    document_id: str
    evidence_id: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    classification: str = "restricted"
    suggested_field: str | None = None


class PhraseRedactionPreviewRequest(BaseModel):
    text: str = Field(min_length=2, max_length=300)


class ApplyPhraseRedactionRequest(BaseModel):
    preview_id: str = Field(min_length=1)
    redaction_version_id: str = Field(min_length=1)


class SecurityReviewConfirmRequest(BaseModel):
    redaction_version_id: str
    manual_full_review_complete: bool = False


class SecurityReviewDeferRequest(BaseModel):
    redaction_version_id: str
    note: str | None = Field(default=None, max_length=500)


def _workbook_path() -> Path:
    configured = os.getenv("OPC_WORKBOOK_PATH")
    return Path(configured) if configured else DEFAULT_WORKBOOK_PATH


def _load_case(case_id: str) -> RawCaseSubmission:
    record = get_persistence_store().get_case(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return RawCaseSubmission.model_validate(record)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def ensure_security_review(case_id: str) -> tuple[dict[str, Any], bool]:
    """Create a new immutable review whenever the extracted source set changes."""
    store = get_persistence_store()
    case = _load_case(case_id)
    documents = store.documents_for_case(case_id)
    if not documents:
        raise HTTPException(status_code=409, detail="Upload at least one document before security review.")
    existing = store.latest_security_redaction_version(case_id)
    if existing and review_matches_documents(existing, documents):
        return existing, False
    try:
        review, token_mapping = build_security_review(
            case=case,
            documents=documents,
            workbook=_workbook_path(),
            qwen=configured_qwen_detector(),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=500,
            detail={"error_code": "SECURITY_POLICY_UNAVAILABLE", "user_safe_message": str(error)},
        ) from error
    store.save_security_redaction_version(review.model_dump(mode="json"), token_mapping=token_mapping)
    store.update_case_status(case_id, "security_review_required")
    return store.latest_security_redaction_version(case_id) or review.model_dump(mode="json"), True


@router.get("/cases/{case_id}/security-review")
def get_security_review(case_id: str, existing_only: bool = False, principal=Depends(require_viewer)) -> dict[str, Any]:
    store = get_persistence_store()
    if existing_only or principal.role == "judge_viewer":
        review = store.latest_security_redaction_version(case_id)
        if review is None:
            raise HTTPException(status_code=404, detail={"error_code": "SECURITY_REVIEW_NOT_STARTED", "user_safe_message": "Admin has not started Security Review for this case yet."})
        return role_safe_security_review(review, store.documents_for_case(case_id), role=principal.role)

    review, created = ensure_security_review(case_id)
    if created:
        for action, summary, metadata in (
            ("security_review_started", "Created a Founder Security Review from extracted internal documents.", {"redaction_version_id": review["redaction_version_id"], "rule_based_count": review.get("detection_summary", {}).get("rule_based_count", 0), "qwen_proposed_count": review.get("detection_summary", {}).get("qwen_proposed_count", 0), "qwen_status": review.get("detection_summary", {}).get("qwen_status")} ),
            ("qwen_detection_completed", "Completed the internal sensitive-data detection pass.", {"qwen_status": review.get("detection_summary", {}).get("qwen_status"), "qwen_proposed_count": review.get("detection_summary", {}).get("qwen_proposed_count", 0)}),
            ("auto_mask_completed", "Applied deterministic masking before the external trust boundary.", {"redaction_count": review.get("redaction_count", 0), "token_count": review.get("token_count", 0)}),
        ):
            append_audit(principal, action=action, resource_type="security_redaction_version", resource_id=review["redaction_version_id"], case_id=case_id, summary=summary, metadata=metadata, masked_fields=review.get("masked_fields", []))
    return role_safe_security_review(review, get_persistence_store().documents_for_case(case_id), role=principal.role)


def _manual_spans(review: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    spans: dict[str, list[dict[str, Any]]] = {}
    for document in review.get("redacted_documents", []):
        for block in document.get("blocks", []):
            manual = [span for span in block.get("spans", []) if span.get("detector") == "manual"]
            if manual:
                spans[str(block.get("evidence_id"))] = manual
    return spans


def _save_review(case_id: str, documents: list[dict[str, Any]], manual_spans: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    review, token_mapping = build_security_review(case=_load_case(case_id), documents=documents, workbook=_workbook_path(), qwen=configured_qwen_detector(), manual_spans=manual_spans)
    store = get_persistence_store()
    store.save_security_redaction_version(review.model_dump(mode="json"), token_mapping=token_mapping)
    store.update_case_status(case_id, "security_review_required")
    return store.latest_security_redaction_version(case_id) or review.model_dump(mode="json")


@router.post("/cases/{case_id}/security-review/redactions")
def add_manual_security_redaction(case_id: str, request: ManualSecurityRedactionRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    existing, _created = ensure_security_review(case_id)
    documents = get_persistence_store().documents_for_case(case_id)
    source_document = next((item for item in documents if item["document_id"] == request.document_id), None)
    if source_document is None:
        raise HTTPException(status_code=404, detail="Document was not found for this case.")
    if request.evidence_id not in {block.get("evidence_id") for block in source_document.get("blocks", [])}:
        raise HTTPException(status_code=422, detail="Evidence block does not belong to the selected document.")
    manual_spans = _manual_spans(existing)
    manual_spans.setdefault(request.evidence_id, []).append(request.model_dump(exclude={"document_id", "evidence_id"}))
    saved = _save_review(case_id, documents, manual_spans)
    append_audit(principal, action="manual_redaction_added", resource_type="security_redaction_version", resource_id=saved["redaction_version_id"], case_id=case_id, summary="Added a manual security redaction to the safe intake preview.", metadata={"document_id": request.document_id, "evidence_id": request.evidence_id, "classification": request.classification}, masked_fields=[request.suggested_field or "manual_redaction"])
    return role_safe_security_review(saved, documents, role=principal.role)


@router.post("/cases/{case_id}/security-review/redaction-previews")
def preview_phrase_security_redaction(case_id: str, request: PhraseRedactionPreviewRequest, _principal=Depends(require_admin)) -> dict[str, Any]:
    existing, _created = ensure_security_review(case_id)
    documents = get_persistence_store().documents_for_case(case_id)
    occurrences = find_phrase_occurrences(documents, request.text)
    if not occurrences:
        raise HTTPException(status_code=422, detail="The phrase does not occur in the current dossier.")
    grouped = [{"document_id": document["document_id"], "filename": document["filename"], "occurrence_count": len(matches)} for document in documents if (matches := [occurrence for occurrence in occurrences if occurrence.document_id == document["document_id"]])]
    preview_id = f"RDP-{uuid.uuid4().hex[:12].upper()}"
    REDACTION_PREVIEWS[preview_id] = {"preview_id": preview_id, "case_id": case_id, "redaction_version_id": existing["redaction_version_id"], "occurrences": [{"document_id": item.document_id, "evidence_id": item.evidence_id, "start": item.start, "end": item.end} for item in occurrences]}
    return {"preview_id": preview_id, "redaction_version_id": existing["redaction_version_id"], "document_count": len(grouped), "occurrence_count": len(occurrences), "matches": grouped}


@router.post("/cases/{case_id}/security-review/redactions/by-text")
def apply_phrase_security_redaction(case_id: str, request: ApplyPhraseRedactionRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    preview = REDACTION_PREVIEWS.get(request.preview_id)
    if preview is None or preview.get("case_id") != case_id:
        raise HTTPException(status_code=404, detail="Redaction preview was not found.")
    store = get_persistence_store()
    existing = store.latest_security_redaction_version(case_id)
    if existing is None or preview.get("redaction_version_id") != request.redaction_version_id or existing.get("redaction_version_id") != request.redaction_version_id:
        raise HTTPException(status_code=409, detail="The dossier security review changed. Preview the phrase again.")
    documents = store.documents_for_case(case_id)
    manual_spans = _manual_spans(existing)
    for occurrence in preview.get("occurrences", []):
        manual_spans.setdefault(str(occurrence["evidence_id"]), []).append({"start": occurrence["start"], "end": occurrence["end"], "classification": "restricted", "suggested_field": "founder_phrase"})
    saved = _save_review(case_id, documents, manual_spans)
    append_audit(principal, action="phrase_redaction_added", resource_type="security_redaction_version", resource_id=saved["redaction_version_id"], case_id=case_id, summary="Masked a Founder-selected phrase across the full dossier.", metadata={"preview_id": request.preview_id, "occurrence_count": len(preview.get("occurrences", [])), "document_count": len({item["document_id"] for item in preview.get("occurrences", [])})}, masked_fields=["founder_phrase"])
    return role_safe_security_review(saved, documents, role=principal.role)


@router.post("/cases/{case_id}/security-review/confirm")
def confirm_security_review(case_id: str, request: SecurityReviewConfirmRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    review, _created = ensure_security_review(case_id)
    if review["redaction_version_id"] != request.redaction_version_id:
        raise HTTPException(status_code=409, detail="Security review has changed; reload the latest redaction version.")
    if review.get("detection_summary", {}).get("qwen_status") == "unavailable" and not request.manual_full_review_complete:
        raise HTTPException(status_code=409, detail={"error_code": "QWEN_DETECTION_UNAVAILABLE", "user_safe_message": "Qwen detection unavailable. Complete the full manual review before confirming."})
    store = get_persistence_store()
    store.confirm_security_redaction_version(review["redaction_version_id"], approved_by=principal.subject, approved_at=_now_iso())
    store.update_case_status(case_id, "security_review_confirmed")
    confirmed = store.latest_security_redaction_version(case_id) or review
    append_audit(principal, action="security_review_confirmed", resource_type="security_redaction_version", resource_id=confirmed["redaction_version_id"], case_id=case_id, summary="Founder confirmed the safe payload for OpenAI normalization.", metadata={"manual_full_review_complete": request.manual_full_review_complete}, masked_fields=confirmed.get("masked_fields", []))
    return role_safe_security_review(confirmed, store.documents_for_case(case_id), role=principal.role)


@router.post("/cases/{case_id}/security-review/defer")
def defer_security_review(case_id: str, request: SecurityReviewDeferRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    review, _created = ensure_security_review(case_id)
    if review["redaction_version_id"] != request.redaction_version_id:
        raise HTTPException(status_code=409, detail="Security review has changed; reload the latest redaction version.")
    store = get_persistence_store()
    store.update_case_status(case_id, "security_review_required")
    append_audit(principal, action="security_review_deferred", resource_type="security_redaction_version", resource_id=review["redaction_version_id"], case_id=case_id, summary="Founder deferred the security review; no external normalization was started.", metadata={"has_note": bool(request.note)}, masked_fields=review.get("masked_fields", []))
    return role_safe_security_review(review, store.documents_for_case(case_id), role=principal.role)
