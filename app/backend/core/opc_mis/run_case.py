from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from opc_mis.contracts import ApprovalDecision, CaseIntake, DashboardPayload
from opc_mis.dashboard_payload import build_dashboard_payload
from opc_mis.graph import AgentBundle, build_workflow
from opc_mis.llm_agents import (
    run_data_finance_agent,
    run_decision_partner_agent,
    run_risk_compliance_agent,
)
from opc_mis.llm_provider import build_client, load_provider_config
from opc_mis.model_routing import estimate_case_risk, select_model_route
from opc_mis.repository import WorkbookRepository
from opc_mis.runtime_events import RuntimeEventEmitter
from opc_mis.workbench_events import WorkbenchEmitter


def build_default_agent_bundle() -> AgentBundle:
    base_config = load_provider_config()
    client = build_client(base_config)

    def data_finance(case_package):
        route = select_model_route(
            "finance_analysis",
            ambiguity="low" if not case_package.missing_evidence else "high",
            risk_level=estimate_case_risk(case_package),
        )
        return run_data_finance_agent(
            case_package,
            client=client,
            config=load_provider_config(route=route),
        )

    def risk_compliance(case_package, finance_output):
        route = select_model_route(
            "risk_analysis",
            ambiguity="low" if finance_output.confidence == "high" else "medium",
            risk_level=estimate_case_risk(case_package),
        )
        return run_risk_compliance_agent(
            case_package,
            finance_output,
            client=client,
            config=load_provider_config(route=route),
        )

    def decision_partner(case_package, finance_output, risk_output):
        risk_level = str(risk_output.risk_level or estimate_case_risk(case_package)).lower()
        if risk_level not in {"low", "medium", "high", "critical", "unknown"}:
            risk_level = "unknown"
        route = select_model_route(
            "decision_synthesis",
            ambiguity="high" if "low" in {finance_output.confidence, risk_output.confidence} else "medium",
            risk_level=risk_level,
            explainability_required=True,
        )
        return run_decision_partner_agent(
            case_package,
            finance_output,
            risk_output,
            client=client,
            config=load_provider_config(route=route),
        )

    return AgentBundle(
        data_finance=data_finance,
        risk_compliance=risk_compliance,
        decision_partner=decision_partner,
    )


def _workflow_state_from_repository(
    intake: CaseIntake,
    repository: WorkbookRepository,
    agents: AgentBundle,
    *,
    evidence_map: dict[str, list[str]] | None = None,
    source_documents: list[dict] | None = None,
    source_workbook: str | None = None,
    emitter: RuntimeEventEmitter | None = None,
    workbench_emitter: WorkbenchEmitter | None = None,
    finance_executor: object | None = None,
    risk_executor: object | None = None,
    decision_executor: object | None = None,
    governance_snapshot: dict | None = None,
    partner_catalog_snapshot: dict | None = None,
    api_governance_snapshot: dict | None = None,
):
    app = build_workflow(
        repository,
        agents,
        emitter=emitter,
        workbench_emitter=workbench_emitter,
        finance_executor=finance_executor,
        risk_executor=risk_executor,
        decision_executor=decision_executor,
    )
    return app.invoke(
        {
            "intake": intake,
            "evidence_map": evidence_map or {},
            "source_documents": source_documents or [],
            "source_workbook": source_workbook or "in_memory_workbook",
            "governance_snapshot": governance_snapshot or {},
            "partner_catalog_snapshot": partner_catalog_snapshot or {},
            "api_governance_snapshot": api_governance_snapshot or {},
        }
    )


def _generated_at_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def run_case_from_repository(
    intake: CaseIntake,
    repository: WorkbookRepository,
    agents: AgentBundle,
    *,
    source_workbook: str = "in_memory_workbook",
    generated_at: str | None = None,
    evidence_map: dict[str, list[str]] | None = None,
    source_documents: list[dict] | None = None,
    emitter: RuntimeEventEmitter | None = None,
    workbench_emitter: WorkbenchEmitter | None = None,
    finance_executor: object | None = None,
    risk_executor: object | None = None,
    decision_executor: object | None = None,
    governance_snapshot: dict | None = None,
    partner_catalog_snapshot: dict | None = None,
    api_governance_snapshot: dict | None = None,
) -> DashboardPayload:
    result = _workflow_state_from_repository(
        intake,
        repository,
        agents,
        evidence_map=evidence_map,
        source_documents=source_documents,
        source_workbook=source_workbook,
        emitter=emitter,
        workbench_emitter=workbench_emitter,
        finance_executor=finance_executor,
        risk_executor=risk_executor,
        decision_executor=decision_executor,
        governance_snapshot=governance_snapshot,
        partner_catalog_snapshot=partner_catalog_snapshot,
        api_governance_snapshot=api_governance_snapshot,
    )
    approval_decision = None
    if "approval_status" in result:
        approval_decision = ApprovalDecision(
            requires_human_approval=result.get("requires_human_approval", False),
            approval_reason=result.get("approval_reason", []),
            approval_status=result["approval_status"],
            approval_reason_codes=result.get(
                "approval_reason_codes", result.get("approval_reason", [])
            ),
            approval_conditions=result.get("approval_conditions", []),
            allowed_actions=result.get("allowed_actions", []),
        )
    if emitter:
        emitter.emit(
            "dashboard_payload_started",
            stage="dashboard_payload",
            status="running",
            summary="Building DashboardPayload from workflow artifacts.",
            input_reference="WorkflowState",
        )
    payload = build_dashboard_payload(
        intake=intake,
        source_workbook=source_workbook,
        generated_at=generated_at or _generated_at_now(),
        match_result=result.get("match_result"),
        case_package=result.get("case_package"),
        finance_output=result.get("finance_output"),
        risk_output=result.get("risk_output"),
        decision_output=result.get("decision_output"),
        approval_decision=approval_decision,
        decision_card=result.get("decision_card"),
        workbench_steps=workbench_emitter.steps if workbench_emitter else None,
        artifacts=result.get("artifacts"),
    )
    if emitter:
        emitter.emit(
            "dashboard_payload_completed",
            stage="dashboard_payload",
            status="completed",
            summary=f"DashboardPayload completed with terminal state {payload.status.terminal_state}.",
            output_reference="DashboardPayload",
        )
    return payload


def run_case_from_paths(workbook_path: str, intake_path: str) -> dict:
    repository = WorkbookRepository.from_excel(workbook_path)
    intake = CaseIntake.model_validate_json(Path(intake_path).read_text(encoding="utf-8"))
    payload = run_case_from_repository(
        intake,
        repository,
        build_default_agent_bundle(),
        source_workbook=Path(workbook_path).name,
    )
    return payload.model_dump()


def render_output(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=True, indent=2, default=str)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", required=True)
    parser.add_argument("--intake", required=True)
    args = parser.parse_args()

    payload = run_case_from_paths(args.workbook, args.intake)
    print(render_output(payload))


if __name__ == "__main__":
    main()
