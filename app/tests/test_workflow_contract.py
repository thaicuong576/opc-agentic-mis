import pytest

from opc_mis.artifacts import FinanceAssessment, RiskAssessment
from opc_mis.workflow_contract import WorkflowContractError, register_handoff, require_handoff


def test_shared_contract_registers_finance_artifact_for_risk_handoff() -> None:
    finance = FinanceAssessment(
        artifact_id="CASE-001:finance:v1",
        produced_by="finance_harness",
        evidence_refs=["DOC-001", "09_CASHFLOW:2026-08"],
        summary="Cash exposure calculated.",
        calculation={"peak_funding_gap": 420_000_000},
    )

    artifacts = register_handoff({}, producer_stage="finance", artifact=finance)

    assert require_handoff("risk", artifacts) == {"finance_assessment": finance}


def test_shared_contract_rejects_wrong_or_missing_artifact_before_downstream_agent() -> None:
    risk = RiskAssessment(
        artifact_id="CASE-001:risk:v1",
        produced_by="risk_harness",
        evidence_refs=["DOC-001"],
        summary="Risk complete.",
    )

    with pytest.raises(WorkflowContractError, match="finance_assessment"):
        register_handoff({}, producer_stage="finance", artifact=risk)

    with pytest.raises(WorkflowContractError, match="FinanceAssessment"):
        require_handoff("risk", {})
