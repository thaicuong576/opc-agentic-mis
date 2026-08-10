"""Deterministic readiness evaluation for a normalized intake draft.

This is the single readiness policy for Input Data, confirmation and the run
gate.  It deliberately consumes evidence provenance, not LLM confidence.
"""
from __future__ import annotations

from typing import Any

from opc_mis.contracts import IntakeDraftPayload, IntakeReadiness, IntakeReadinessCheck


READINESS_POLICY_VERSION = "readiness-policy-v2-evidence-backed"


def _has_value(value: object) -> bool:
    return value is not None and str(value).strip() != ""


def _document_extracted(document: dict[str, Any]) -> bool:
    return (
        str(document.get("extraction_status", "")).lower() in {"extracted", "completed"}
        and bool(document.get("blocks"))
    )


def _has_evidence(evidence_map: dict[str, list[str]], *fields: str) -> bool:
    return any(bool(evidence_map.get(field)) for field in fields)


def evaluate_intake_readiness(
    intake: IntakeDraftPayload | dict[str, Any],
    *,
    documents: list[dict[str, Any]],
    evidence_map: dict[str, list[str]] | None = None,
    conflicting_fields: list[dict[str, Any]] | None = None,
    correction_reasons: dict[str, str] | None = None,
) -> IntakeReadiness:
    """Evaluate required criteria and provenance without inference or scoring tricks."""
    draft = IntakeDraftPayload.model_validate(intake)
    evidence_map = evidence_map or {}
    correction_reasons = correction_reasons or {}
    unresolved = [
        str(conflict.get("field", "conflict"))
        for conflict in conflicting_fields or []
        if conflict.get("requires_resolution", True)
        and str(conflict.get("field", "")) not in correction_reasons
    ]
    identity_fields = ("customer_id", "customer_name", "tax_code")
    scope_fields = ("contract_id", "opportunity_id", "opportunity_description")
    has_identity = any(_has_value(getattr(draft, field)) for field in identity_fields)
    has_scope = any(_has_value(getattr(draft, field)) for field in scope_fields)
    has_scope_evidence = any(
        _has_value(getattr(draft, field)) and _has_evidence(evidence_map, field)
        for field in scope_fields
    )
    has_identity_evidence = any(
        _has_value(getattr(draft, field)) and _has_evidence(evidence_map, field)
        for field in identity_fields
    )
    requires_commercial_value = (
        draft.request_type == "opportunity_acceptance_review"
        or draft.requested_action == "decide_go_to_contracting"
    )
    has_commercial_value = _has_value(draft.estimated_contract_value)
    has_commercial_value_evidence = has_commercial_value and _has_evidence(
        evidence_map, "estimated_contract_value"
    )
    has_extracted_document = any(_document_extracted(item) for item in documents)

    checks = [
        IntakeReadinessCheck(
            code="extracted_document",
            label="Tài liệu đã trích xuất",
            passed=has_extracted_document,
            detail="Đã có ít nhất một tài liệu trích xuất thành công."
            if has_extracted_document
            else "Cần ít nhất một tài liệu trích xuất thành công.",
        ),
        IntakeReadinessCheck(
            code="request_type",
            label="Loại yêu cầu",
            passed=_has_value(draft.request_type),
            detail="Đã có loại yêu cầu." if _has_value(draft.request_type) else "Cần bổ sung loại yêu cầu.",
        ),
        IntakeReadinessCheck(
            code="requested_action",
            label="Hành động cần xem xét",
            passed=_has_value(draft.requested_action),
            detail="Đã có hành động cần xem xét." if _has_value(draft.requested_action) else "Cần bổ sung hành động cần xem xét.",
        ),
        IntakeReadinessCheck(
            code="customer_identity",
            label="Thông tin nhận diện khách hàng",
            passed=has_identity,
            detail="Đã có tên, mã nội bộ hoặc mã số thuế khách hàng."
            if has_identity
            else "Cần tên khách hàng, mã khách hàng hoặc mã số thuế.",
        ),
        IntakeReadinessCheck(
            code="customer_identity_evidence",
            label="Bằng chứng nhận diện khách hàng",
            passed=has_identity_evidence,
            detail="Thông tin khách hàng đã có tham chiếu bằng chứng."
            if has_identity_evidence
            else "Thông tin khách hàng cần ít nhất một tham chiếu bằng chứng.",
        ),
        IntakeReadinessCheck(
            code="opportunity_scope",
            label="Phạm vi cơ hội",
            passed=has_scope,
            detail="Đã có phạm vi cơ hội." if has_scope else "Cần mã hợp đồng, mã cơ hội hoặc mô tả cơ hội.",
        ),
        IntakeReadinessCheck(
            code="opportunity_scope_evidence",
            label="Bằng chứng cho phạm vi cơ hội",
            passed=has_scope_evidence,
            detail="Phạm vi cơ hội đã có tham chiếu bằng chứng."
            if has_scope_evidence
            else "Phạm vi cơ hội cần ít nhất một tham chiếu bằng chứng.",
        ),
        IntakeReadinessCheck(
            code="estimated_contract_value",
            label="Giá trị thương mại ước tính",
            passed=not requires_commercial_value or has_commercial_value,
            detail="Đã có giá trị thương mại để áp dụng ngưỡng governance."
            if not requires_commercial_value or has_commercial_value
            else "Cần giá trị thương mại ước tính trước khi chuyển sang contracting.",
        ),
        IntakeReadinessCheck(
            code="estimated_contract_value_evidence",
            label="Bằng chứng giá trị thương mại",
            passed=not requires_commercial_value or has_commercial_value_evidence,
            detail="Giá trị thương mại đã có tham chiếu bằng chứng."
            if not requires_commercial_value or has_commercial_value_evidence
            else "Giá trị thương mại cần ít nhất một tham chiếu bằng chứng.",
        ),
        IntakeReadinessCheck(
            code="required_conflicts",
            label="Xung đột dữ liệu bắt buộc",
            passed=not unresolved,
            detail="Không còn xung đột bắt buộc chưa xử lý."
            if not unresolved
            else f"Cần xử lý xung đột: {', '.join(unresolved)}.",
        ),
    ]
    missing = [check.code for check in checks if not check.passed and check.code != "required_conflicts"]
    missing_evidence = [code for code in missing if code.endswith("_evidence")]
    score = round(sum(check.passed for check in checks) / len(checks) * 100)
    can_start = not missing and not unresolved
    status = "ready" if can_start else "need_more_data" if missing else "needs_review"
    return IntakeReadiness(
        score=score,
        can_start_analysis=can_start,
        status=status,
        checks=checks,
        missing_fields=missing,
        unresolved_conflicts=unresolved,
        policy_version=READINESS_POLICY_VERSION,
        missing_evidence_codes=missing_evidence,
        blocking_reasons=[
            *(f"missing:{code}" for code in missing),
            *(f"unresolved_conflict:{field}" for field in unresolved),
        ],
    )
