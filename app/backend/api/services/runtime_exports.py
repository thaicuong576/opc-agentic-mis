from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from opc_mis.masking import mask_sensitive_payload
from opc_mis.persistence import get_persistence_store
from opc_mis.runtime_trace import RuntimeLogExport


def _masked_field_metadata(review: dict[str, Any] | None) -> list[dict[str, str]]:
    """Return the only redaction detail allowed in a submission export."""
    if not review:
        return []
    policy_version = str(review.get("policy_source", {}).get("masking_engine_version") or "unknown")
    items: list[dict[str, str]] = []
    for document in review.get("redacted_documents", []):
        document_id = str(document.get("document_id") or "")
        for block in document.get("blocks", []):
            evidence_id = str(block.get("evidence_id") or "")
            for span in block.get("spans", []):
                detector = str(span.get("detector") or "rule_based")
                if detector == "qwen":
                    masking_method = "qwen_proposal_backend_verified"
                elif detector == "manual":
                    masking_method = "founder_manual_backend_verified"
                else:
                    masking_method = "deterministic_policy"
                item = {
                    "field_type": str(span.get("suggested_field") or "sensitive_data"),
                    "document_id": document_id,
                    "masking_method": masking_method,
                    "policy_version": policy_version,
                }
                if evidence_id:
                    item["evidence_id"] = evidence_id
                if item not in items:
                    items.append(item)
    return items


def _safe_api_call_for_export(item: dict[str, Any]) -> dict[str, Any]:
    """Export call lifecycle metadata, never inputs, outputs, or mappings."""
    allowed = (
        "call_id", "trace_id", "provider", "tool_or_endpoint", "purpose",
        "input_reference", "output_reference", "status", "timestamp", "model",
        "model_route", "reasoning_tier", "estimated_complexity",
        "estimated_risk_level", "duration_ms", "token_usage",
    )
    return {key: item.get(key) for key in allowed if key in item}


def _runtime_response_status(status: str, event_type: str) -> str:
    if "approval" in event_type:
        return "needs_approval"
    if status in {"completed", "running", "queued"}:
        return "ok"
    if status == "approval_pending":
        return "needs_approval"
    if status in {"blocked", "need_more_data"}:
        return "missing_data"
    return "blocked"


def _security_review_trace(
    *, run: dict[str, Any], review: dict[str, Any] | None, documents: list[dict[str, Any]],
    api_calls: list[dict[str, Any]], masked_fields: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Build an ordered export view of persisted Security Review lifecycle data."""
    if not review:
        return []
    uploaded_at = min((str(item.get("uploaded_at") or "") for item in documents), default="")
    created_at = str(review.get("created_at") or uploaded_at or run["started_at"])
    approved_at = str(review.get("approved_at") or created_at)
    file_types = sorted({
        str(item.get("mime_type") or "unknown").split("/")[-1].upper()
        for item in documents
    })
    detection = review.get("detection_summary", {}) or {}
    qwen_status = str(detection.get("qwen_status") or "unavailable")
    qwen_event = "qwen_detection_completed" if qwen_status == "completed" else "qwen_unavailable_fallback"
    qwen_summary = (
        "Qwen đã đề xuất vùng nhạy cảm; backend đã xác minh trước khi che dữ liệu."
        if qwen_event == "qwen_detection_completed"
        else "Qwen không khả dụng; backend đã chuyển sang luồng rà soát thủ công an toàn."
    )
    trace = [
        {
            "span_id": "EXPORT-SECURITY-DOCUMENTS", "stage": "security_review", "node_name": "Security Review",
            "event_type": "document_extracted", "status": "completed",
            "summary": f"Đã trích xuất {len(documents)} tài liệu ({', '.join(file_types) or 'không rõ loại'}).",
            "timestamp": uploaded_at or created_at, "document_count": len(documents), "file_types": file_types,
        },
        {
            "span_id": "EXPORT-SECURITY-QWEN", "stage": "security_review", "node_name": "Security Review",
            "event_type": qwen_event, "status": "completed" if qwen_event == "qwen_detection_completed" else "fallback",
            "summary": qwen_summary, "timestamp": created_at,
            "detector": "qwen" if qwen_event == "qwen_detection_completed" else "backend_fallback",
            "detected_span_count": int(review.get("redaction_count") or 0),
        },
        {
            "span_id": "EXPORT-SECURITY-MASKING", "stage": "security_review", "node_name": "Security Review",
            "event_type": "masking_completed", "status": "completed",
            "summary": f"Backend đã che {len(masked_fields)} vùng dữ liệu theo chính sách hiện hành.",
            "timestamp": created_at, "masked_field_count": len(masked_fields),
            "policy_version": str(review.get("policy_source", {}).get("masking_engine_version") or "unknown"),
            "masked_fields": masked_fields,
        },
        {
            "span_id": "EXPORT-SECURITY-FOUNDER", "stage": "security_review", "node_name": "Founder Security Review",
            "event_type": "founder_security_review_confirmed", "status": "completed",
            "summary": "Founder đã xác nhận Security Review trước khi chuẩn hóa thông tin.", "timestamp": approved_at,
        },
    ]
    normalization = next((item for item in api_calls if item.get("purpose") == "normalize_intake"), None)
    if normalization:
        trace.append({
            "span_id": "EXPORT-NORMALIZE-INTAKE", "stage": "normalization", "node_name": "Intake Normalization",
            "event_type": "normalize_intake", "status": str(normalization.get("status") or "completed"),
            "summary": "OpenAI đã chuẩn hóa SafeIntakePayload v2 sau Security Review.",
            "timestamp": str(normalization.get("timestamp") or approved_at), "openai_used": True,
            "provider": normalization.get("provider"), "model": normalization.get("model"),
            "model_route": normalization.get("model_route"),
        })
    return trace


def _safe_runtime_event_for_export(item: dict[str, Any], *, decision_card_version: str) -> dict[str, Any]:
    event_type = str(item.get("event_type") or "runtime_event")
    status = str(item.get("status") or "unknown")
    return {
        "span_id": item.get("span_id"), "parent_span_id": item.get("parent_span_id"),
        "stage": item.get("stage", "workflow"), "node_name": item.get("node_name", item.get("stage", "workflow")),
        "agent_or_component": item.get("node_name", item.get("stage", "workflow")), "event_type": event_type,
        "status": status, "response_status": _runtime_response_status(status, event_type), "summary": item.get("summary", ""),
        "timestamp": item.get("timestamp"), "openai_used": bool(item.get("openai_used", False)),
        "openai_service_used": "OpenAI API" if item.get("openai_used", False) else None,
        "input_reference": item.get("input_reference"),
        "input_source": [item["input_reference"]] if item.get("input_reference") else [],
        "output_reference": item.get("output_reference"), "provider": item.get("provider"), "model": item.get("model"),
        "model_route": item.get("model_route"), "masked_field_count": len(item.get("masked_fields") or []),
        "validation_note": "Persisted runtime lifecycle event; raw payloads are excluded.",
        "human_approval_id": item.get("human_approval_id"), "error_id": item.get("error_id"),
        "error_code": item.get("error_code"), "diagnostic_ref": item.get("diagnostic_ref"),
        "retryable": item.get("retryable"), "attempt": item.get("attempt"),
        "decision_card_version": item.get("decision_card_version") or (
            decision_card_version if item.get("stage") in {"decision", "decision_card", "approval"} else None
        ),
    }


def build_runtime_log_export(run_id: str) -> RuntimeLogExport:
    store = get_persistence_store()
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    events = store.events_for_run(run_id)
    api_calls = [_safe_api_call_for_export(item) for item in store.api_calls_for_run(run_id)]
    review = store.latest_security_redaction_version(run["case_id"])
    documents = store.documents_for_case(run["case_id"])
    masked_fields = _masked_field_metadata(review)
    decision_card_version = f"DEC-{run_id}"
    trace = [
        *_security_review_trace(run=run, review=review, documents=documents, api_calls=api_calls, masked_fields=masked_fields),
        *[_safe_runtime_event_for_export(item, decision_card_version=decision_card_version) for item in events],
    ]
    for sequence_no, item in enumerate(trace, start=1):
        item["sequence_no"] = sequence_no
        item["parent_span_id"] = trace[sequence_no - 2]["span_id"] if sequence_no > 1 else None
        item.setdefault("agent_or_component", item.get("node_name", item.get("stage", "system")))
        item.setdefault("response_status", _runtime_response_status(str(item.get("status") or "unknown"), str(item.get("event_type") or "")))
        item.setdefault("input_reference", None)
        item.setdefault("input_source", [])
        item.setdefault("output_reference", None)
        item.setdefault("openai_used", False)
        item.setdefault("openai_service_used", "OpenAI API" if item.get("openai_used") else None)
        item.setdefault("human_approval_id", None)
        item.setdefault("decision_card_version", None)
        item.setdefault("validation_note", "Persisted lifecycle metadata; raw payloads are excluded.")

    approval_event = next((item for item in reversed(events) if item.get("human_approval_id")), {})
    export_source = {
        "run_meta": {"run_id": run_id, "trace_id": run["trace_id"], "case_id": run["case_id"], "provider": run.get("provider"),
            "model_route": run.get("model_route"), "reasoning_tier": run.get("reasoning_tier"),
            "estimated_complexity": run.get("estimated_complexity"), "estimated_risk_level": run.get("estimated_risk_level"),
            "started_at": run["started_at"], "finished_at": run.get("finished_at"), "terminal_state": run["run_status"],
            "decision_version": decision_card_version, "decision_card_version": decision_card_version,
            "human_approval_id": approval_event.get("human_approval_id")},
        "trace": trace, "api_calls": api_calls, "masked_fields": masked_fields,
    }
    masked_export, generated_summary = mask_sensitive_payload(export_source)
    masking_summary = {
        "masking_policy_version": str(review.get("policy_source", {}).get("masking_engine_version") or generated_summary["masking_policy_version"]) if review else generated_summary["masking_policy_version"],
        "masked_field_count": len(masked_fields), "masked_field_types": sorted({item["field_type"] for item in masked_fields}),
        "masking_method": "backend-verified redaction metadata only", "raw_payload_exclusion_applied": True,
    }
    return RuntimeLogExport(**masked_export, masking_summary=masking_summary)
