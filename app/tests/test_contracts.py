import pytest

from opc_mis.contracts import (
    CaseIntake,
    CommonAgentOutput,
    DecisionAgentOutput,
    DecisionCard,
    DashboardStatusBlock,
    RawCaseSubmissionCreate,
)


def test_case_intake_accepts_minimum_shape():
    intake = CaseIntake(
        case_id="CASE-001",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
    )

    assert intake.case_id == "CASE-001"
    assert intake.contract_id == "CON-004"


def test_raw_case_creation_only_requires_a_title():
    submission = RawCaseSubmissionCreate(case_title="An Phu channel expansion")

    assert submission.case_title == "An Phu channel expansion"
    assert submission.request_type == ""
    assert submission.requested_action == ""
    assert submission.customer_hint == ""
    assert submission.operator_note is None


def test_common_agent_output_tracks_route():
    output = CommonAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Summary",
        key_findings=["Funding gap detected"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
    )

    assert output.next_recommended_route == "risk_review"


def test_decision_card_holds_decision_payload():
    decision = DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="completed",
        summary="Conditional acceptance is possible.",
        key_findings=["Cash pressure exists", "Partner precheck is useful"],
        evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="founder_approval",
        recommended_decision="accept_with_conditions",
        required_actions=["Open working capital line"],
        partner_recommendation="VietinBank SME working capital line",
        risk_notes=["Reserve buffer is tight"],
    )

    card = DecisionCard(
        recommended_decision=decision.recommended_decision,
        confidence=decision.confidence,
        top_reasons=decision.key_findings,
        required_actions=decision.required_actions,
        partner_recommendation=decision.partner_recommendation,
        risk_notes=decision.risk_notes,
        approval_status="pending_founder_approval",
    )

    assert card.approval_status == "pending_founder_approval"


def test_agent_output_normalizes_missing_evidence_and_escalation_statuses():
    missing = CommonAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="More evidence is required.",
        missing_evidence=["bank_statement"],
        confidence="low",
        next_recommended_route="risk_review",
    )
    escalated = CommonAgentOutput(
        agent_name="risk_compliance_agent",
        status="escalated",
        summary="Human review is required.",
        confidence="medium",
        next_recommended_route="founder_review",
    )

    assert missing.status == "need_more_data"
    assert escalated.requires_human_approval is True


def test_need_more_data_decision_normalizes_agent_status_and_route():
    decision = DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="escalated",
        summary="The case needs additional evidence.",
        key_findings=["The available evidence cannot support a safe recommendation."],
        confidence="low",
        requires_human_approval=True,
        next_recommended_route="founder_approval",
        recommended_decision="need_more_data",
        required_actions=["Collect the missing operating evidence"],
    )

    assert decision.status == "need_more_data"
    assert decision.next_recommended_route == "need_more_data"


def test_dashboard_status_block_rejects_terminal_state_mismatch():
    with pytest.raises(ValueError, match="dashboard_status and terminal_state must match"):
        DashboardStatusBlock(
            dashboard_status="need_more_data",
            terminal_state="decision_ready",
            match_status="matched",
            readiness_status="decision_ready",
            approval_status="not_required",
            recommended_decision="need_more_data",
        )


def test_dashboard_status_block_rejects_pending_gate_on_decision_ready():
    with pytest.raises(ValueError, match="pending founder approval"):
        DashboardStatusBlock(
            dashboard_status="decision_ready",
            terminal_state="decision_ready",
            match_status="matched",
            readiness_status="decision_ready",
            approval_status="pending_founder_approval",
            recommended_decision="accept_with_conditions",
        )
