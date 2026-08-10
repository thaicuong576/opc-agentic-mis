from opc_mis.approval_gate import evaluate_approval
from opc_mis.contracts import CasePackage, DecisionAgentOutput, FinanceAgentOutput, RiskAgentOutput


def sample_case_package(*, missing_evidence=None, contract_value=4200000000):
    return CasePackage(
        case_meta={"case_id": "DEMO-001", "request_type": "contract_acceptance_review"},
        customer={"customer_id": "CUS-005"},
        contract={"contract_id": "CON-004", "contract_value": contract_value},
        orders=[],
        invoices=[],
        bank_txn=[],
        cashflow={"projected_closing_cash": -130000000, "cash_reserve_minimum": 550000000},
        credit_profile=None,
        alerts=[],
        risk_rules=[{
            "rule_id": "RR-005",
            "risk_type": "Large financial decision",
            "left_operand": "requested_amount",
            "operator": ">",
            "right_operand_type": "literal",
            "right_operand": 300_000_000,
            "severity": "High",
            "required_action": "Human approval required",
            "owner_agent": "Decision & Partner Agent",
            "enabled": True,
        }],
        bank_products=[],
        document_status={"has_contract_scan": True},
        missing_evidence=missing_evidence or [],
        match_status="matched",
        readiness_status="decision_ready",
    )


def sample_finance_output(*, requires_human_approval=False, approval_reason=None):
    return FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=["Funding support is likely required"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=requires_human_approval,
        approval_reason=approval_reason or [],
        next_recommended_route="risk_review",
        funding_need=950000000,
        cashflow_warning=["Projected cash below reserve"],
    )


def sample_risk_output(*, requires_human_approval=False, approval_reason=None, risk_level="medium"):
    return RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Risk summary",
        key_findings=["Risk is elevated"],
        evidence_used=["13_RISK_RULES"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=requires_human_approval,
        approval_reason=approval_reason or [],
        next_recommended_route="decision_synthesis",
        risk_level=risk_level,
        risk_flags=["execution_capacity_risk"],
    )


def sample_decision_output(*, requires_human_approval=False, approval_reason=None):
    return DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="completed",
        summary="Decision summary",
        key_findings=["Conditional acceptance is possible"],
        evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=requires_human_approval,
        approval_reason=approval_reason or [],
        next_recommended_route="founder_approval",
        recommended_decision="accept_with_conditions",
        required_actions=["Phase rollout by province cluster"],
        partner_recommendation="Performance bond plus SME working capital line",
        risk_notes=["Execution capacity is still constrained"],
    )


def test_evaluate_approval_promotes_boolean_flag_to_major_financial_reason_code():
    approval = evaluate_approval(
        sample_case_package(),
        sample_finance_output(requires_human_approval=True),
        sample_risk_output(),
        sample_decision_output(),
    )

    assert approval["requires_human_approval"] is True
    assert "major_financial_decision" in approval["approval_reason"]
    assert approval["approval_status"] == "pending_founder_approval"


def test_missing_evidence_stops_before_founder_approval_even_when_risk_is_high():
    approval = evaluate_approval(
        sample_case_package(missing_evidence=["supplier_confirmation"]),
        sample_finance_output(),
        sample_risk_output(requires_human_approval=True, risk_level="high"),
        sample_decision_output(),
    )

    assert approval["requires_human_approval"] is False
    assert approval["approval_reason"] == []
    assert approval["approval_status"] == "not_required"
    assert approval["allowed_actions"] == []


def test_contract_value_does_not_masquerade_as_rr005_requested_amount():
    finance = sample_finance_output(requires_human_approval=False)
    finance.funding_need = 0

    approval = evaluate_approval(
        sample_case_package(contract_value=300_000_001),
        finance,
        sample_risk_output(requires_human_approval=False, risk_level="medium"),
        sample_decision_output(requires_human_approval=False),
    )

    assert "major_financial_decision" not in approval["approval_reason"]


def test_major_financial_decision_triggers_from_funding_need_even_without_agent_flag():
    finance = sample_finance_output(requires_human_approval=False)
    finance.funding_need = 420_000_000

    approval = evaluate_approval(
        sample_case_package(contract_value=120_000_000),
        finance,
        sample_risk_output(requires_human_approval=False, risk_level="medium"),
        sample_decision_output(requires_human_approval=False),
    )

    assert "major_financial_decision" in approval["approval_reason"]


def test_external_opportunity_value_does_not_masquerade_as_rr005_requested_amount():
    package = sample_case_package(contract_value=0).model_copy(
        update={
            "case_meta": {
                "case_id": "CASE-MINH-TAM",
                "request_type": "RFQ",
                "estimated_contract_value": 780_000_000,
            },
            "customer": None,
            "contract": None,
            "match_status": "new_external_entity",
            "internal_opc_context": {},
        }
    )
    finance = sample_finance_output(requires_human_approval=False)
    finance.funding_need = 0

    approval = evaluate_approval(
        package,
        finance,
        sample_risk_output(requires_human_approval=False, risk_level="medium"),
        sample_decision_output(requires_human_approval=False),
    )

    assert approval["approval_status"] == "not_required"
    assert "major_financial_decision" not in approval["approval_reason"]


def test_agent_approval_reasons_do_not_create_unsupported_governance_gate():
    finance = sample_finance_output(
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
    )
    finance.funding_need = 0

    approval = evaluate_approval(
        sample_case_package(contract_value=120_000_000),
        finance,
        sample_risk_output(
            requires_human_approval=True,
            approval_reason=["high_or_critical_risk"],
            risk_level="medium",
        ),
        sample_decision_output(requires_human_approval=True),
    )

    assert approval["requires_human_approval"] is False
    assert approval["approval_reason"] == []
    assert approval["approval_status"] == "not_required"


def test_pre_execution_opportunity_review_does_not_trigger_execution_approval_gate():
    finance = sample_finance_output(requires_human_approval=True)
    finance.funding_need = 900_000_000

    case_package = sample_case_package(contract_value=4_200_000_000)
    case_package.case_meta["request_type"] = "opportunity_acceptance_review"

    approval = evaluate_approval(
        case_package,
        finance,
        sample_risk_output(requires_human_approval=True, risk_level="critical"),
        sample_decision_output(requires_human_approval=True),
    )

    assert approval["requires_human_approval"] is False
    assert approval["approval_reason"] == []
    assert approval["approval_status"] == "not_required"


def test_agent_escalation_always_creates_a_normalized_founder_gate():
    case_package = sample_case_package(contract_value=120_000_000)
    case_package.case_meta["request_type"] = "opportunity_acceptance_review"
    risk = sample_risk_output(requires_human_approval=True, risk_level="medium")
    risk.status = "escalated"

    approval = evaluate_approval(
        case_package,
        sample_finance_output(requires_human_approval=False),
        risk,
        sample_decision_output(requires_human_approval=False),
    )

    assert approval["requires_human_approval"] is True
    assert approval["approval_reason"] == ["agent_escalation"]
    assert approval["approval_status"] == "pending_founder_approval"
