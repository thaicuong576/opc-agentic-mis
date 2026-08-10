from opc_mis.agents.decision.activity import DecisionActivityProjector
from opc_mis.agents.decision.events import DecisionAgentEvent
from opc_mis.agents.risk.activity import RiskActivityProjector
from opc_mis.agents.risk.events import RiskAgentEvent


def test_risk_activity_names_each_document_and_explains_deterministic_controls() -> None:
    projector = RiskActivityProjector()
    document = projector.consume(
        RiskAgentEvent(
            kind="tool_result",
            summary="read_submission_evidence completed.",
            payload_ref="read_submission_evidence",
            metadata={
                "document_id": "DOC-CONTRACT",
                "document_label": "03_contract_appendix.docx",
                "evidence_id": "EVD-CONTRACT-001",
            },
        )
    )[0]
    controls = projector.consume(
        RiskAgentEvent(
            kind="tool_result",
            summary="run_risk_controls completed.",
            payload_ref="run_risk_controls",
            metadata={
                "risk_level": "critical",
                "rule_codes": ["RR-001", "RR-002"],
                "alert_count": 1,
            },
        )
    )[0]

    assert document.activity_id == "risk.evidence:DOC-CONTRACT"
    assert document.title == "03_contract_appendix.docx"
    assert "Đã đọc 03_contract_appendix.docx" in document.summary
    assert "2 quy tắc" in controls.summary
    assert "run_risk_controls" not in controls.summary


def test_decision_activity_names_each_document_and_explains_the_handoff_context() -> None:
    projector = DecisionActivityProjector()
    document = projector.consume(
        DecisionAgentEvent(
            kind="tool_result",
            summary="read_submission_evidence completed.",
            payload_ref="read_submission_evidence",
            metadata={
                "document_id": "DOC-CASHFLOW",
                "document_label": "04_cashflow_schedule.xlsx",
                "evidence_id": "EVD-CASHFLOW-001",
            },
        )
    )[0]
    context = projector.consume(
        DecisionAgentEvent(
            kind="tool_result",
            summary="retrieve_decision_context completed.",
            payload_ref="retrieve_decision_context",
            metadata={
                "decision_context_refs": [
                    "10_CREDIT_PROFILE",
                    "11_BANK_PRODUCTS",
                ]
            },
        )
    )[0]

    assert document.activity_id == "decision.evidence:DOC-CASHFLOW"
    assert document.title == "04_cashflow_schedule.xlsx"
    assert "Đã đọc 04_cashflow_schedule.xlsx" in document.summary
    assert "Finance Assessment, Risk Assessment" in context.summary
    assert "retrieve_decision_context" not in context.summary


def test_decision_blocked_activity_preserves_safe_validation_category() -> None:
    projector = DecisionActivityProjector()

    activity = projector.consume(
        DecisionAgentEvent(
            kind="blocked",
            summary="Decision Report failed citation or numeric validation.",
            payload_ref="ERR-SAFE",
            metadata={"validation_category": "unsupported_numeric_claim"},
        )
    )[0]

    assert activity.activity_id == "decision.draft"
    assert activity.status == "blocked"
    assert activity.result == {
        "validation_category": "unsupported_numeric_claim",
    }
