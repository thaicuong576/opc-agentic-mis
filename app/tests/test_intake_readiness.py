from __future__ import annotations

from opc_mis.contracts import IntakeDraftPayload
from opc_mis.intake_readiness import evaluate_intake_readiness
from opc_mis.access_control import access_configuration_ready, authenticate_credentials


def _intake(**updates):
    payload = {
        "case_id": "CASE-READINESS-001",
        "request_type": "RFQ",
        "requested_action": "review_quote",
        "customer_name": "Công ty Minh Tâm",
        "opportunity_description": "Số hóa luồng đơn hàng.",
        "submission_channel": "raw_document_flow",
    }
    payload.update(updates)
    return IntakeDraftPayload(**payload)


def _document(status="extracted"):
    return {"document_id": "DOC-1", "extraction_status": status, "blocks": [{"evidence_id": "EVD-1"}]}


def test_readiness_accepts_customer_name_without_internal_customer_id() -> None:
    readiness = evaluate_intake_readiness(
        _intake(),
        documents=[_document()],
        evidence_map={
            "customer_name": ["EVD-1"],
            "opportunity_description": ["EVD-1"],
        },
    )

    assert readiness.score == 100
    assert readiness.can_start_analysis is True
    assert readiness.status == "ready"
    assert next(item for item in readiness.checks if item.code == "customer_identity").passed


def test_readiness_does_not_convert_unresolved_conflict_into_pass() -> None:
    readiness = evaluate_intake_readiness(
        _intake(),
        documents=[_document()],
        evidence_map={"opportunity_description": ["EVD-1"]},
        conflicting_fields=[{"field": "estimated_contract_value", "requires_resolution": True}],
    )

    assert readiness.can_start_analysis is False
    assert readiness.unresolved_conflicts == ["estimated_contract_value"]
    assert readiness.score < 100


def test_contracting_requires_a_commercial_value() -> None:
    readiness = evaluate_intake_readiness(
        _intake(
            request_type="opportunity_acceptance_review",
            requested_action="decide_go_to_contracting",
        ),
        documents=[_document()],
        evidence_map={"opportunity_description": ["EVD-1"]},
        conflicting_fields=[{"field": "estimated_contract_value", "requires_resolution": False}],
    )

    assert readiness.status == "need_more_data"
    assert "estimated_contract_value" in readiness.missing_fields


def test_readiness_requires_an_extracted_document_and_scope_evidence() -> None:
    readiness = evaluate_intake_readiness(
        _intake(),
        documents=[_document("extraction_failed")],
        evidence_map={},
    )

    assert readiness.status == "need_more_data"
    assert {"extracted_document", "opportunity_scope_evidence"}.issubset(readiness.missing_fields)


def test_demo_passwords_are_supplied_by_environment(monkeypatch) -> None:
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "opc-admin")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "123")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-token-kept-independent")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "mis-judge")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "123")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-token-kept-independent")

    assert authenticate_credentials("opc-admin", "123").role == "admin"
    assert authenticate_credentials("mis-judge", "123").role == "judge_viewer"
    assert authenticate_credentials("mis-judge", "wrong") is None


def test_short_demo_passwords_require_an_explicit_deployment_override(monkeypatch) -> None:
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "123")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "123")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "b" * 32)
    monkeypatch.delenv("OPC_ALLOW_DEMO_SHORT_PASSWORDS", raising=False)

    assert access_configuration_ready() is False

    monkeypatch.setenv("OPC_ALLOW_DEMO_SHORT_PASSWORDS", "true")
    assert access_configuration_ready() is True
