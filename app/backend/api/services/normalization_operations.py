"""Normalization operation used directly by the intake router."""

import logging
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError

from backend.api.routers.security_review import ensure_security_review
from backend.api.services.audit import append_audit
from backend.api.services.intake_operations import draft_with_readiness
from opc_mis.contracts import NormalizedIntakeDraft, RawCaseSubmission
from opc_mis.intake_normalization import normalize_case_submission
from opc_mis.persistence import get_persistence_store
from opc_mis.runtime_trace import TraceRecorder, trace_context


class NormalizeCaseResponse(BaseModel):
    trace_id: str
    draft: NormalizedIntakeDraft


def _load_raw_case(case_id: str) -> RawCaseSubmission:
    record = get_persistence_store().get_case(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return RawCaseSubmission.model_validate(record)


def normalize_case(case_id: str, principal: Any) -> NormalizeCaseResponse:
    """Create and audit a normalized intake draft after confirmed security review.

    ``normalize_case_submission`` is deliberately module-level so integration
    tests can replace the external-model boundary without routing through the
    canonical ``app`` module.
    """
    store = get_persistence_store()
    case = _load_raw_case(case_id)
    documents = store.documents_for_case(case_id)
    if not documents:
        raise HTTPException(status_code=409, detail="Upload at least one document before normalization.")
    existing_review = store.latest_security_redaction_version(case_id)
    existing_payload = (existing_review or {}).get("safe_intake_payload", {})
    if existing_review and (
        existing_payload.get("safe_payload_version") != "safe-intake-v2"
        or not existing_payload.get("safe_evidence_blocks")
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "SAFE_EVIDENCE_REVIEW_REQUIRED",
                "user_safe_message": "Security Review cũ chưa có safe evidence v2. Hãy tạo và xác nhận Security Review mới trước khi chuẩn hóa.",
                "redaction_version_id": existing_review.get("redaction_version_id"),
            },
        )
    review, _created = ensure_security_review(case_id)
    if review.get("status") != "confirmed":
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "SECURITY_REVIEW_REQUIRED",
                "user_safe_message": "Xác nhận Founder Security Review trước khi chuẩn hóa bằng OpenAI.",
                "redaction_version_id": review.get("redaction_version_id"),
            },
        )

    recorder = TraceRecorder()
    try:
        with trace_context(recorder):
            draft = normalize_case_submission(
                case,
                documents,
                store=store,
                safe_payload=review["safe_intake_payload"],
                internal_token_mapping=review.get("token_mapping", {}),
            )
    except ValueError as error:
        store.save_api_calls(f"NORMALIZE-FAILED-{case_id}", [call.model_dump() for call in recorder.api_calls])
        is_model_output_error = isinstance(error, ValidationError)
        raise HTTPException(
            status_code=422 if is_model_output_error else 409,
            detail={
                "error_code": "NORMALIZATION_MODEL_OUTPUT_INVALID" if is_model_output_error else "NORMALIZATION_NOT_READY",
                "user_safe_message": (
                    "OpenAI trả về bản nháp chưa hợp lệ. Hệ thống không lưu nội dung lỗi; hãy chuẩn hóa lại."
                    if is_model_output_error
                    else "Hồ sơ chưa đủ điều kiện để chuẩn hóa an toàn. Kiểm tra lại Security Review và tài liệu nguồn."
                ),
            },
        ) from error
    except Exception as error:
        store.save_api_calls(f"NORMALIZE-FAILED-{case_id}", [call.model_dump() for call in recorder.api_calls])
        logging.getLogger("uvicorn").exception("Normalize failed", exc_info=error)
        raise HTTPException(
            status_code=502,
            detail={
                "error_code": "NORMALIZATION_PROVIDER_FAILED",
                "user_safe_message": "Không thể tạo intake draft lúc này. Hãy thử chuẩn hóa lại; nội dung phản hồi từ OpenAI không được hiển thị hoặc lưu.",
            },
        ) from error

    store.save_api_calls(f"NORMALIZE-{draft.draft_id}", [call.model_dump() for call in recorder.api_calls])
    readiness = draft_with_readiness(draft, documents).readiness
    safe_context = review.get("safe_intake_payload", {}).get("safe_business_context", {})
    append_audit(principal, action="safe_business_context_built", resource_type="security_redaction_version", resource_id=review["redaction_version_id"], case_id=case_id, trace_id=recorder.trace_id, summary="Built safe business context for external normalization.", metadata={"context_version": safe_context.get("context_version"), "policy_version": safe_context.get("policy_version"), "fact_count": len(safe_context.get("facts", []))}, masked_fields=review.get("masked_fields", []))
    append_audit(principal, action="normalization_candidate_received", resource_type="intake_draft", resource_id=draft.draft_id, case_id=case_id, trace_id=recorder.trace_id, summary="Received external normalization candidate for backend canonicalization.", metadata={"candidate_source": "openai", "safe_payload_version": "safe-intake-v2"})
    append_audit(principal, action="normalization_completed", resource_type="intake_draft", resource_id=draft.draft_id, case_id=case_id, trace_id=recorder.trace_id, summary=f"Normalization completed for case {case_id}.", metadata={"draft_version": draft.version, "status": draft.status, "redaction_version_id": review["redaction_version_id"]}, masked_fields=review.get("masked_fields", []))
    for fallback in draft.normalization_fallbacks:
        append_audit(principal, action="normalization_fallback_applied", resource_type="intake_draft", resource_id=draft.draft_id, case_id=case_id, trace_id=recorder.trace_id, summary=f"Applied evidence-backed normalization fallback for {fallback['field']}.", metadata={"field": fallback["field"], "rule_id": fallback["rule_id"], "evidence_id": fallback["evidence_id"]})
    for event in draft.canonicalization_events:
        append_audit(principal, action="normalization_conflict_resolved", resource_type="intake_draft", resource_id=draft.draft_id, case_id=case_id, trace_id=recorder.trace_id, summary=f"Canonicalized {event.get('field', 'normalization field')} against policy.", metadata={"field": event.get("field"), "source": event.get("source"), "evidence_id": event.get("evidence_id")})
    append_audit(principal, action="readiness_evaluated", resource_type="intake_draft", resource_id=draft.draft_id, case_id=case_id, trace_id=recorder.trace_id, summary="Evaluated deterministic intake readiness.", metadata={"policy_version": readiness.policy_version, "status": readiness.status, "missing_evidence_codes": readiness.missing_evidence_codes})
    return NormalizeCaseResponse(trace_id=recorder.trace_id, draft=draft.model_copy(update={"readiness": readiness}))


def retry_case_normalization(case_id: str, principal: Any) -> NormalizeCaseResponse:
    return normalize_case(case_id, principal)
