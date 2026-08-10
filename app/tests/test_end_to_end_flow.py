import pandas as pd

from opc_mis.contracts import (
    DashboardPayload,
    CaseIntake,
    DecisionAgentOutput,
    FinanceAgentOutput,
    RiskAgentOutput,
)
from opc_mis.graph import AgentBundle
from opc_mis.repository import WorkbookRepository
from opc_mis.run_case import run_case_from_repository


def build_repository():
    return WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame([{"customer_id": "CUS-005", "customer_name": "Customer 5"}]),
            "04_CONTRACTS": pd.DataFrame([{"contract_id": "CON-004", "customer_id": "CUS-005"}]),
            "06_ORDERS": pd.DataFrame([{"order_id": "ORD-001", "contract_id": "CON-004", "customer_id": "CUS-005"}]),
            "07_INVOICES": pd.DataFrame([{"invoice_id": "INV-001", "order_id": "ORD-001", "customer_id": "CUS-005", "status": "Issued"}]),
            "08_BANK_TXN": pd.DataFrame([{"txn_id": "TX-001", "counterparty_id": "CUS-005", "transaction_risk_score": 25}]),
            "09_CASHFLOW": pd.DataFrame([{"month": "2026-06", "cash_reserve_minimum": 100000000, "projected_closing_cash": 80000000}]),
            "10_CREDIT_PROFILE": pd.DataFrame([{"credit_case_id": "CR-002", "company_id": "OPC-001", "request_type": "Performance bond"}]),
            "11_BANK_PRODUCTS": pd.DataFrame([{"bank_product_id": "BANKPROD-002", "product_name": "Performance bond"}]),
            "13_RISK_RULES": pd.DataFrame([{"rule_id": "RR-002", "risk_type": "Cash reserve breach"}]),
            "14_ALERTS": pd.DataFrame([{"alert_id": "AL-001", "related_record": "CON-004", "severity": "Medium"}]),
        }
    )


def build_agents():
    return AgentBundle(
        data_finance=lambda case_package: FinanceAgentOutput(
            agent_name="data_finance_agent",
            status="completed",
            summary="Finance summary",
            key_findings=["Cash pressure exists"],
            evidence_used=["09_CASHFLOW"],
            missing_evidence=[],
            confidence="medium",
            requires_human_approval=False,
            approval_reason=[],
            next_recommended_route="risk_review",
            funding_need=220000000,
            cashflow_warning=["Projected cash below reserve"],
        ),
        risk_compliance=lambda case_package, finance_output: RiskAgentOutput(
            agent_name="risk_compliance_agent",
            status="completed",
            summary="Risk summary",
            key_findings=["Large financial decision detected"],
            evidence_used=["13_RISK_RULES"],
            missing_evidence=[],
            confidence="medium",
            requires_human_approval=True,
            approval_reason=["major_financial_decision"],
            next_recommended_route="decision_synthesis",
            risk_level="high",
            risk_flags=["large_financial_decision"],
        ),
        decision_partner=lambda case_package, finance_output, risk_output: DecisionAgentOutput(
            agent_name="decision_partner_agent",
            status="completed",
            summary="Decision summary",
            key_findings=["Conditional acceptance is feasible"],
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
        ),
    )


def test_run_case_from_repository_returns_dashboard_payload():
    intake = CaseIntake(
        case_id="CASE-001",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )

    result = run_case_from_repository(intake, build_repository(), build_agents())

    assert isinstance(result, DashboardPayload)
    assert result.status.dashboard_status == "approval_pending"
    assert (
        result.zone_decision_dashboard.decision_card.recommended_decision
        == "accept_with_conditions"
    )
    assert result.status.approval_status == "pending_founder_approval"
