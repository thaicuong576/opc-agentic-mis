import json
from pathlib import Path

from opc_mis.contracts import CaseIntake, DecisionAgentOutput, FinanceAgentOutput, RiskAgentOutput
from opc_mis.graph import AgentBundle
from opc_mis.repository import WorkbookRepository
from opc_mis.run_case import run_case_from_repository
from opc_mis.workbench_events import WorkbenchEmitter


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def test_confirmed_case_has_traceable_workbench_without_raw_data():
    finance = FinanceAgentOutput(agent_name="finance", status="completed", summary="Finance complete", key_findings=[], evidence_used=["09_CASHFLOW"], missing_evidence=[], confidence="high", requires_human_approval=False, approval_reason=[], next_recommended_route="risk", funding_need=0)
    risk = RiskAgentOutput(agent_name="risk", status="completed", summary="Risk complete", key_findings=[], evidence_used=["13_RISK_RULES"], missing_evidence=[], confidence="high", requires_human_approval=False, approval_reason=[], next_recommended_route="decision", risk_level="medium")
    decision = DecisionAgentOutput(agent_name="decision", status="completed", summary="Decision complete", key_findings=[], evidence_used=["finance", "risk"], missing_evidence=[], confidence="high", requires_human_approval=False, approval_reason=[], next_recommended_route="approval", recommended_decision="accept")
    intake = CaseIntake(case_id="E2E-AN-PHU", request_type="contract_acceptance_review", requested_action="decide_accept", customer_id="CUS-001", contract_id="CON-001", submission_channel="benchmark", attached_documents=["contract_scan"])
    workbench = WorkbenchEmitter(run_id="RUN-E2E-001")

    payload = run_case_from_repository(
        intake,
        WorkbookRepository.from_excel(WORKBOOK),
        AgentBundle(data_finance=lambda _case: finance, risk_compliance=lambda _case, _finance: risk, decision_partner=lambda _case, _finance, _risk: decision),
        source_workbook=WORKBOOK.name,
        workbench_emitter=workbench,
    ).model_dump(mode="json")

    projection = payload["zone_agent_workflow"]["workbench"]
    assert projection["artifacts"]["finance_assessment"]["kind"] == "finance_assessment"
    calculation = projection["artifacts"]["finance_assessment"]["payload"]["project_cashflow"]
    assert calculation["peak_funding_gap"] >= 0
    assert calculation["lowest_cash_period"]
    exposure = projection["artifacts"]["risk_assessment"]["payload"]["contract_exposure"]
    assert "CASH_RESERVE_BREACH" in exposure["rule_codes"]
    assert projection["steps"][-1]["step_type"] == "produce_artifact"
    assert "raw_content" not in json.dumps(payload)
    assert "token_mapping" not in json.dumps(payload)

