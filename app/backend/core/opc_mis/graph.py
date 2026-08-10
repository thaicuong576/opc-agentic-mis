from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from opc_mis.approval_gate import evaluate_approval
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.workflow_contract import register_handoff, require_handoff
from opc_mis.api_governance import evaluate_api_handling_rules
from opc_mis.governance import evaluate_governance_rules
from opc_mis.contracts import (
    ApprovalDecision,
    CaseIntake,
    CasePackage,
    DecisionAgentOutput,
    DecisionCard,
    EvidenceGateResult,
    FinanceAgentOutput,
    MatchResult,
    RiskAgentOutput,
    TerminalState,
)
from opc_mis.matching import resolve_match
from opc_mis.outcome import (
    derive_terminal_state,
    output_is_escalated,
    output_requires_more_data,
)
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository
from opc_mis.runtime_events import RuntimeEventEmitter
from opc_mis.terminal_events import PublicReasoningMessage, build_terminal_runtime_fields
from opc_mis.workbench_events import WorkbenchEmitter
from opc_mis.finance_tools import ProjectCashflowResult, calculate_project_cashflow
from opc_mis.risk_tools import evaluate_contract_exposure
from opc_mis.workspace import WorkspaceBlocked
from opc_mis.workspace_adapter import build_case_workspace
from opc_mis.agents.finance.production import ProductionFinanceExecutor
from opc_mis.agents.risk.production import ProductionRiskExecutor
from opc_mis.agents.decision.production import ProductionDecisionExecutor


@dataclass
class AgentBundle:
    data_finance: Callable[[CasePackage], FinanceAgentOutput]
    risk_compliance: Callable[[CasePackage, FinanceAgentOutput], RiskAgentOutput]
    decision_partner: Callable[
        [CasePackage, FinanceAgentOutput, RiskAgentOutput], DecisionAgentOutput
    ]


class WorkflowState(TypedDict, total=False):
    intake: CaseIntake
    match_result: MatchResult
    case_package: CasePackage
    finance_output: FinanceAgentOutput
    risk_output: RiskAgentOutput
    decision_output: DecisionAgentOutput
    requires_human_approval: bool
    approval_status: str
    approval_reason: list[str]
    approval_reason_codes: list[str]
    approval_conditions: list[str]
    allowed_actions: list[str]
    terminal_state: TerminalState
    decision_card: DecisionCard
    evidence_gate_result: EvidenceGateResult
    evidence_map: dict[str, list[str]]
    source_documents: list[dict]
    source_workbook: str
    governance_snapshot: dict
    partner_catalog_snapshot: dict
    api_governance_snapshot: dict
    artifacts: dict[str, Any]


def safe_diagnostic_runtime_fields(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Project only correlation-safe diagnostic fields into persisted events."""

    diagnostic = (
        metadata.get("diagnostic")
        if isinstance(metadata, dict)
        and isinstance(metadata.get("diagnostic"), dict)
        else {}
    )
    return {
        "error_id": diagnostic.get("error_id"),
        "error_code": diagnostic.get("error_code"),
        "diagnostic_ref": diagnostic.get("diagnostic_ref"),
        "retryable": diagnostic.get("retryable"),
        "attempt": diagnostic.get("attempt"),
    }


def build_workflow(
    repository: WorkbookRepository,
    agents: AgentBundle,
    *,
    emitter: RuntimeEventEmitter | None = None,
    workbench_emitter: WorkbenchEmitter | None = None,
    finance_executor: Any | None = None,
    risk_executor: Any | None = None,
    decision_executor: Any | None = None,
):
    production_finance = finance_executor or ProductionFinanceExecutor()
    production_risk = risk_executor or ProductionRiskExecutor()
    production_decision = decision_executor or ProductionDecisionExecutor()
    def emit(event_type: str, *, stage: str, status: str, summary: str, **kwargs):
        if emitter:
            emitter.emit(
                event_type,
                stage=stage,
                node_name=stage,
                status=status,
                summary=summary,
                **kwargs,
            )

    def emit_workbench(step_type: str, *, stage: str, title: str, status: str, **kwargs) -> None:
        if workbench_emitter:
            workbench_emitter.emit(
                step_type,  # type: ignore[arg-type]
                stage=stage,
                title=title,
                status=status,  # type: ignore[arg-type]
                **kwargs,
            )

    def emit_agent_observability(stage: str, agent_event: Any) -> None:
        """Project validated agent events into the shared runtime/SSE stream."""
        if agent_event.kind == "fact":
            status_messages = {
                "awaiting_model_turn": (
                    "system",
                    "running",
                    "Đang xác định bước tiếp theo trong phạm vi tool được phép.",
                ),
                "provider_retry": (
                    "caution",
                    "running",
                    "Provider chưa trả về lượt hợp lệ; harness đang thử lại một lần.",
                ),
                "required_tool_retry": (
                    "caution",
                    "running",
                    "Agent chưa chọn action; harness đang yêu cầu lại tool bắt buộc.",
                ),
                "phase_recovery": (
                    "caution",
                    "completed",
                    "Harness đã phục hồi action không hợp lệ và tiếp tục bằng bước được phép.",
                ),
                "extra_tool_calls_discarded": (
                    "caution",
                    "completed",
                    "Agent đề xuất nhiều action cùng lúc; harness chỉ giữ một bước được phép.",
                ),
            }
            status_message = status_messages.get(str(agent_event.payload_ref or ""))
            if status_message is None:
                return
            category, status, text = status_message
            emit(
                "terminal_status",
                stage=stage,
                status=status,
                summary=text,
                message_id=f"{stage}:{agent_event.payload_ref}",
                terminal_category=category,
                terminal_text=text,
            )
            return
        if agent_event.kind == "narration_delta":
            metadata = agent_event.metadata or {}
            emit(
                "terminal_message_delta",
                stage=stage,
                status="running",
                summary=str(metadata.get("delta") or ""),
                message_id=str(metadata.get("message_id") or agent_event.payload_ref or ""),
                terminal_category=str(metadata.get("category") or "agent"),
                terminal_delta=str(metadata.get("delta") or ""),
                transient=True,
            )
            return
        if agent_event.kind == "narration":
            message = PublicReasoningMessage.model_validate(
                (agent_event.metadata or {}).get("public_reasoning")
            )
            fields = build_terminal_runtime_fields(
                message,
                "terminal_message_completed",
            )
            category = (agent_event.metadata or {}).get("terminal_category")
            if category:
                fields["terminal_category"] = str(category)
            emit(
                "terminal_message_completed",
                stage=stage,
                status="completed",
                summary=message.text,
                evidence_refs=message.evidence_refs,
                **fields,
            )
            return
        terminal_type = {
            "tool_call": ("tool_call_started", "tool", "running"),
            "tool_result": ("tool_call_completed", "result", "completed"),
            "artifact": ("artifact_created", "artifact", "completed"),
            "handoff": ("handoff_completed", "handoff", "completed"),
            "blocked": ("terminal_error", "error", "blocked"),
            "final": ("terminal_agent_completed", "agent", "completed"),
        }.get(agent_event.kind)
        if terminal_type is None:
            return
        event_type, category, status = terminal_type
        metadata = agent_event.metadata or {}
        emit(
            event_type,
            stage=stage,
            status=status,
            summary=agent_event.summary,
            message_id=str(agent_event.payload_ref or ""),
            terminal_category=category,
            terminal_text=agent_event.summary,
            evidence_refs=agent_event.evidence_refs,
            tool_calls=[metadata] if agent_event.kind in {"tool_call", "tool_result"} else [],
            **safe_diagnostic_runtime_fields(metadata),
        )

    def match_node(state: WorkflowState) -> WorkflowState:
        emit(
            "evidence_gate_started",
            stage="evidence_gate",
            status="running",
            summary="Data Readiness & Evidence Gate started.",
            input_reference="ConfirmedIntake",
        )
        emit(
            "entity_resolution_started",
            stage="evidence_gate",
            status="running",
            summary="Resolving the external customer identity against active OPC data.",
            input_reference="ConfirmedIntake.customer_identity",
        )
        try:
            match_result = resolve_match(state["intake"], repository)
        except Exception as error:
            diagnostic = capture_diagnostic(
                error,
                error_code="ENTITY_RESOLUTION_FAILED",
                stage="evidence_gate",
                operation="resolve_match",
                safe_message="Entity resolution failed because of a technical error.",
                case_id=state["intake"].case_id,
            )
            emit(
                "evidence_gate_failed",
                stage="evidence_gate",
                status="failed",
                summary="Entity resolution failed because of a technical error.",
                **diagnostic.runtime_fields(),
            )
            raise
        event_type = (
            "entity_match_confirmed"
            if match_result.match_status == "matched"
            else "entity_candidate_found"
            if match_result.match_status == "candidate_review"
            else "external_entity_identified"
            if match_result.match_status == "new_external_entity"
            else "entity_resolution_blocked"
        )
        emit(
            event_type,
            stage="evidence_gate",
            status="completed"
            if match_result.match_status in {"matched", "new_external_entity"}
            else "blocked",
            summary=f"Entity resolution result: {match_result.match_status}.",
            output_reference="MatchResult",
        )
        return {"match_result": match_result}

    def package_node(state: WorkflowState) -> WorkflowState:
        emit(
            "evidence_completeness_checked",
            stage="evidence_gate",
            status="running",
            summary="Checking completeness, evidence lineage, and internal OPC context.",
            input_reference="MatchResult+ConfirmedIntake",
        )
        try:
            case_package = build_case_package(
                state["intake"],
                repository,
                state["match_result"],
                evidence_map=state.get("evidence_map"),
                source_documents=state.get("source_documents"),
                source_workbook=state.get("source_workbook"),
                governance_snapshot=state.get("governance_snapshot"),
                partner_catalog_snapshot=state.get("partner_catalog_snapshot"),
                api_governance_snapshot=state.get("api_governance_snapshot"),
            )
        except Exception as error:
            diagnostic = capture_diagnostic(
                error,
                error_code="CASE_PACKAGE_BUILD_FAILED",
                stage="evidence_gate",
                operation="build_case_package",
                safe_message="CasePackage construction failed because of a technical error.",
                case_id=state["intake"].case_id,
            )
            emit(
                "evidence_gate_failed",
                stage="evidence_gate",
                status="failed",
                summary="CasePackage construction failed because of a technical error.",
                **diagnostic.runtime_fields(),
            )
            raise
        gate = case_package.evidence_gate_result
        snapshot = case_package.governance_snapshot
        emit(
            "governance_rules_loaded",
            stage="evidence_gate",
            status="completed",
            summary=f"Governance Rules version {snapshot.get('version', 'source')} loaded for this run.",
            input_reference="GovernanceRuleSet",
            output_reference=snapshot.get("id"),
        )
        ready = bool(gate and gate.status == "case_package_ready")
        emit(
            "case_package_built" if ready else "evidence_gate_blocked",
            stage="evidence_gate",
            status="completed" if ready else "blocked",
            summary=(
                f"CasePackage passed readiness at {gate.completeness_score:.0%}."
                if ready and gate
                else f"Evidence Gate blocked: {', '.join(gate.blocking_issues) if gate else 'unknown blocker'}."
            ),
            input_reference="ConfirmedIntake+OPCData",
            output_reference="CasePackage" if ready else "EvidenceGateResult",
            evidence_refs=gate.evidence_refs if gate else [],
            masked_fields=case_package.masked_fields,
        )
        return {
            "case_package": case_package,
            "evidence_gate_result": case_package.evidence_gate_result,
        }

    def finance_node(state: WorkflowState) -> WorkflowState:
        case_package = state["case_package"]
        if state.get("source_documents"):
            emit(
                "finance_started",
                stage="finance",
                status="running",
                summary="Data & Finance Agent started with Evidence-Gate-approved source documents.",
                input_reference="CasePackage+AuthorisedSourceDocuments",
            )

            def emit_activity(activity) -> None:
                emit(
                    "finance_activity",
                    stage="finance",
                    status=activity.status,
                    summary=activity.summary,
                    label=activity.title,
                    evidence_refs=activity.evidence_refs,
                    semantic_activity=activity.model_dump(mode="json"),
                )

            result = production_finance.run(
                case_package=case_package,
                intake=state["intake"],
                source_documents=state["source_documents"],
                source_workbook=state.get("source_workbook") or case_package.source_workbook or "Team Pack",
                activity_sink=emit_activity,
                observability_sink=lambda event: emit_agent_observability("finance", event),
            )
            if result.assessment is None:
                emit(
                    "finance_blocked",
                    stage="finance",
                    status="blocked",
                    summary=result.blocked_reason or result.finance_output.summary,
                    input_reference="CasePackage+AuthorisedSourceDocuments",
                    output_reference="FinanceAgentOutput",
                    evidence_refs=result.finance_output.evidence_used,
                )
                return {"finance_output": result.finance_output}
            artifact = result.assessment.model_copy(update={
                "payload": {
                    **result.assessment.payload,
                    "project_cashflow": result.assessment.calculation,
                },
            })
            emit(
                "finance_completed",
                stage="finance",
                status="completed",
                summary=result.finance_output.summary,
                input_reference="CasePackage+AuthorisedSourceDocuments",
                output_reference="FinanceAssessment",
                evidence_refs=artifact.evidence_refs,
                masked_fields=case_package.masked_fields,
            )
            artifacts = register_handoff(
                state.get("artifacts"), producer_stage="finance", artifact=artifact
            )
            return {"finance_output": result.finance_output, "artifacts": artifacts}
        gate_refs = (
            case_package.evidence_gate_result.evidence_refs
            if case_package.evidence_gate_result
            else []
        )
        emit_workbench(
            "read_evidence",
            stage="finance",
            title="Read contract and submitted evidence",
            status="completed",
            evidence_refs=gate_refs,
            result_summary="Confirmed evidence passed the Evidence Gate.",
        )
        emit_workbench(
            "retrieve_team_pack",
            stage="finance",
            title="Retrieve OPC cashflow and operating context",
            status="completed",
            evidence_refs=["09_CASHFLOW", "06_ORDERS", "07_INVOICES"],
            result_summary="Loaded the relevant cashflow, order and invoice records.",
        )
        emit_workbench(
            "reconcile_schedule",
            stage="finance",
            title="Reconcile contract, order and invoice schedule",
            status="completed",
            evidence_refs=["04_CONTRACTS", "06_ORDERS", "07_INVOICES"],
            result_summary="Matched commercial scope to the operating schedule.",
        )
        workspace = build_case_workspace(
            case_package,
            source_workbook=case_package.source_workbook or "Team Pack",
        )
        calculation = None
        try:
            calculation = calculate_project_cashflow(
                workspace.facts,
                workspace.team_pack_context,
            )
        except WorkspaceBlocked as error:
            missing_drivers = [driver.field for driver in workspace.missing_drivers if driver.blocking]
            emit_workbench(
                "run_calculation",
                stage="finance",
                title="Calculate reserve and funding exposure",
                status="blocked",
                evidence_refs=[link.evidence_ref for link in workspace.evidence_links],
                result_summary=f"Calculation stopped: {error}",
            )
            if case_package.case_meta.get("submission_channel") == "benchmark":
                output = FinanceAgentOutput(
                    agent_name="Data & Finance Agent",
                    status="need_more_data",
                    summary=f"Finance calculation is blocked: {error}",
                    key_findings=[],
                    evidence_used=[link.evidence_ref for link in workspace.evidence_links],
                    missing_evidence=missing_drivers or ["financial_drivers"],
                    confidence="low",
                    requires_human_approval=False,
                    approval_reason=[],
                    next_recommended_route="need_more_data",
                )
            else:
                # Historical demo and imported cases predate typed schedules.
                # They retain their prior agent path while exposing this gap in
                # the Workbench; no default financial value is invented.
                try:
                    output = agents.data_finance(case_package)
                except Exception:
                    emit("finance_failed", stage="finance", status="failed", summary="Data & Finance Agent failed.")
                    raise
        else:
            emit_workbench(
                "run_calculation",
                stage="finance",
                title="Calculate reserve and funding exposure",
                status="completed",
                evidence_refs=[link.evidence_ref for link in workspace.evidence_links],
                result_summary=(
                    f"Peak funding gap = {calculation.peak_funding_gap:,.0f}; "
                    f"lowest cash period = {calculation.lowest_cash_period}."
                ),
            )
        emit(
            "finance_started",
            stage="finance",
            status="running",
            summary="Data & Finance Agent started with the gated CasePackage.",
            input_reference="CasePackage",
        )
        if calculation is not None:
            try:
                output = agents.data_finance(case_package)
            except Exception:
                emit("finance_failed", stage="finance", status="failed", summary="Data & Finance Agent failed.")
                raise
            if case_package.case_meta.get("submission_channel") == "benchmark":
                output.funding_need = calculation.peak_funding_gap
                output.key_metrics = [
                    *[metric for metric in output.key_metrics if metric.get("metric") not in {"peak_funding_gap", "lowest_cash_period"}],
                    {"metric": "peak_funding_gap", "value": calculation.peak_funding_gap, "source": "deterministic_tool"},
                    {"metric": "lowest_cash_period", "value": calculation.lowest_cash_period, "source": "deterministic_tool"},
                ]
        emit(
            "finance_completed" if not output_requires_more_data(output) else "finance_blocked",
            stage="finance",
            status="completed" if not output_requires_more_data(output) else "blocked",
            summary=output.summary,
            input_reference="CasePackage",
            output_reference="FinanceAgentOutput",
            evidence_refs=output.evidence_used,
            masked_fields=case_package.masked_fields,
        )
        artifact_ref = "FinanceAssessment"
        emit_workbench(
            "produce_artifact",
            stage="finance",
            title="Produce Finance Assessment",
            status="completed" if not output_requires_more_data(output) else "blocked",
            evidence_refs=output.evidence_used,
            artifact_ref=artifact_ref,
            result_summary=output.summary,
        )
        emit_workbench(
            "handoff",
            stage="finance",
            title="Hand Finance Assessment to Risk Agent",
            status="completed" if not output_requires_more_data(output) else "blocked",
            artifact_ref=artifact_ref,
            result_summary="Risk analysis can start only with this assessment.",
        )
        artifacts = register_handoff(state.get("artifacts"), producer_stage="finance", artifact=FinanceAssessment(
            artifact_id=f"{state['intake'].case_id}:finance:v1",
            produced_by=output.agent_name,
            evidence_refs=output.evidence_used,
            summary=output.summary,
            payload={
                "funding_need": output.funding_need,
                "cashflow_warning": output.cashflow_warning,
                "key_metrics": output.key_metrics,
                "capacity_assessment": output.capacity_assessment,
                "project_cashflow": calculation.model_dump(mode="json") if calculation else None,
            },
        ))
        return {"finance_output": output, "artifacts": artifacts}

    def risk_node(state: WorkflowState) -> WorkflowState:
        handoffs = require_handoff("risk", state.get("artifacts"))
        deterministic_risk = None
        production_assessment = None
        finance_artifact = handoffs["finance_assessment"]
        project_cashflow = finance_artifact.payload.get("project_cashflow")
        if (
            state["case_package"].case_meta.get("submission_channel") == "benchmark"
            and project_cashflow
        ):
            risk_workspace = build_case_workspace(
                state["case_package"],
                source_workbook=state["case_package"].source_workbook or "Team Pack",
            )
            deterministic_risk = evaluate_contract_exposure(
                risk_workspace.facts,
                ProjectCashflowResult.model_validate(project_cashflow),
            )
        emit_workbench(
            "read_evidence",
            stage="risk",
            title="Read Finance Assessment and risk evidence",
            status="completed",
            evidence_refs=["13_RISK_RULES", "14_ALERTS"],
            artifact_ref="FinanceAssessment",
            result_summary="Risk review starts from the finance handoff and applicable Team Pack rules.",
        )
        emit(
            "risk_started",
            stage="risk",
            status="running",
            summary="Risk & Compliance Agent started after finance handoff.",
            input_reference="CasePackage+FinanceAgentOutput",
        )
        if state.get("source_documents"):
            def emit_activity(activity) -> None:
                emit(
                    "risk_activity", stage="risk", status=activity.status,
                    summary=activity.summary, label=activity.title,
                    evidence_refs=activity.evidence_refs,
                    semantic_activity=activity.model_dump(mode="json"),
                )
            result = production_risk.run(
                case_package=state["case_package"], intake=state["intake"],
                finance_assessment=finance_artifact,
                source_documents=state["source_documents"],
                source_workbook=state.get("source_workbook") or state["case_package"].source_workbook or "Team Pack",
                activity_sink=emit_activity,
                observability_sink=lambda event: emit_agent_observability("risk", event),
            )
            output = result.risk_output
            production_assessment = result.assessment
            if production_assessment is None:
                emit("risk_blocked", stage="risk", status="blocked", summary=result.blocked_reason or output.summary,
                     input_reference="FinanceAssessment+AuthorisedSourceDocuments", output_reference="RiskAgentOutput",
                     evidence_refs=output.evidence_used)
                return {"risk_output": output}
        else:
            try:
                output = agents.risk_compliance(
                    state["case_package"], state["finance_output"]
                )
            except Exception:
                emit("risk_failed", stage="risk", status="failed", summary="Risk & Compliance Agent failed.")
                raise
        if production_assessment is not None:
            evaluations = [
                *[
                    item.model_dump(mode="json")
                    for item in finance_artifact.rule_evaluations
                ],
                *[
                    item.model_dump(mode="json")
                    for item in production_assessment.rule_evaluations
                ],
            ]
        else:
            evaluations = evaluate_governance_rules(
                state["case_package"].risk_rules,
                state["case_package"],
                finance_output=state["finance_output"],
                risk_output=output,
            )
        state["case_package"].governance_evaluations = evaluations
        api_evaluations = evaluate_api_handling_rules(
            state["case_package"].api_governance_snapshot.get("api_handling_rules", []),
            state["case_package"],
            finance_output=state["finance_output"],
            risk_output=output,
        )
        state["case_package"].api_governance_evaluations = api_evaluations
        output.rule_hits = list(dict.fromkeys([
            *output.rule_hits,
            *[
                item["rule_id"]
                for item in evaluations
                if item.get("status") == "hit"
                and item.get("owner_agent") == "Risk & Compliance Agent"
            ],
            *(deterministic_risk.rule_codes if deterministic_risk else []),
        ]))
        emit_workbench(
            "evaluate_rule",
            stage="risk",
            title="Evaluate risk and governance rules",
            status="completed" if not output_requires_more_data(output) else "blocked",
            evidence_refs=["13_RISK_RULES", "14_ALERTS"],
            result_summary=(
                "Evaluated rules: " + ", ".join(output.rule_hits)
                if output.rule_hits
                else "No deterministic rule hit was added by this review."
            ),
        )
        for result in evaluations:
            event_type = (
                "governance_rule_hit"
                if result["status"] == "hit"
                else "governance_rule_not_evaluable"
                if result["status"] == "not_evaluable"
                else "governance_rule_evaluated"
            )
            emit(
                event_type,
                stage="risk",
                status="blocked" if result["status"] == "not_evaluable" else "completed",
                summary=f"Governance rule {result['rule_id']} evaluation: {result['status']}.",
                input_reference="CasePackage+FinanceAgentOutput+RiskAgentOutput",
                output_reference=result["rule_id"],
            )
        for result in api_evaluations:
            emit(
                "api_policy_safe_failure" if result["status"] in {"need_more_data", "safe_fallback"} else "api_policy_approval_required" if result["status"] == "approval_required" else "api_policy_evaluated",
                stage="risk",
                status="blocked" if result["blocks_external_action"] else "completed",
                summary=f"API policy {result['rule_id']} evaluation: {result['status']}.",
                input_reference="22_API_HANDLING_RULES+CasePackage",
                output_reference=result["rule_id"],
                masked_fields=state["case_package"].masked_fields,
            )
        emit(
            "risk_completed" if not output_requires_more_data(output) else "risk_blocked",
            stage="risk",
            status="completed" if not output_requires_more_data(output) else "blocked",
            summary=output.summary,
            input_reference="CasePackage+FinanceAgentOutput",
            output_reference="RiskAgentOutput",
            evidence_refs=output.evidence_used,
            masked_fields=state["case_package"].masked_fields,
        )
        artifacts = register_handoff(
            state.get("artifacts"), producer_stage="risk", artifact=production_assessment or RiskAssessment(
            artifact_id=f"{state['intake'].case_id}:risk:v1",
            produced_by=output.agent_name,
            evidence_refs=output.evidence_used,
            summary=output.summary,
            payload={
                "risk_level": output.risk_level,
                "risk_flags": output.risk_flags,
                "contract_exposure": deterministic_risk.model_dump(mode="json") if deterministic_risk else None,
            },
            rule_codes=output.rule_hits,
        ))
        emit_workbench(
            "produce_artifact",
            stage="risk",
            title="Produce Risk Assessment",
            status="completed" if not output_requires_more_data(output) else "blocked",
            evidence_refs=output.evidence_used,
            artifact_ref="RiskAssessment",
            result_summary=output.summary,
        )
        emit_workbench(
            "handoff",
            stage="risk",
            title="Hand Risk Assessment to Decision Agent",
            status="completed" if not output_requires_more_data(output) else "blocked",
            artifact_ref="RiskAssessment",
            result_summary="Decision synthesis can start only with finance and risk assessments.",
        )
        return {"risk_output": output, "artifacts": artifacts}

    def decision_node(state: WorkflowState) -> WorkflowState:
        artifacts = require_handoff("decision", state.get("artifacts"))
        emit_workbench(
            "read_evidence",
            stage="decision",
            title="Read Finance and Risk Assessments",
            status="completed",
            artifact_ref="FinanceAssessment + RiskAssessment",
            result_summary="Decision synthesis uses both upstream artifacts and partner criteria.",
        )
        emit(
            "decision_started",
            stage="decision",
            status="running",
            summary="Decision & Partner Agent started after finance and risk handoff.",
            input_reference="CasePackage+FinanceAgentOutput+RiskAgentOutput",
        )
        production_draft = None
        if state.get("source_documents"):
            def emit_activity(activity) -> None:
                emit(
                    "decision_activity", stage="decision", status=activity.status,
                    summary=activity.summary, label=activity.title,
                    evidence_refs=activity.evidence_refs,
                    semantic_activity=activity.model_dump(mode="json"),
                )
            result = production_decision.run(
                case_package=state["case_package"], intake=state["intake"],
                finance_assessment=artifacts["finance_assessment"], risk_assessment=artifacts["risk_assessment"],
                source_documents=state["source_documents"],
                source_workbook=state.get("source_workbook") or state["case_package"].source_workbook or "Team Pack",
                activity_sink=emit_activity,
                observability_sink=lambda event: emit_agent_observability("decision", event),
            )
            output = result.decision_output
            production_draft = result.draft
            if production_draft is None:
                emit("decision_blocked", stage="decision", status="blocked", summary=result.blocked_reason or output.summary,
                     input_reference="FinanceAssessment+RiskAssessment+AuthorisedSourceDocuments", output_reference="DecisionAgentOutput",
                     evidence_refs=output.evidence_used)
                return {"decision_output": output}
        else:
            try:
                output = agents.decision_partner(
                    state["case_package"],
                    state["finance_output"],
                    state["risk_output"],
                )
            except Exception:
                emit("decision_failed", stage="decision", status="failed", summary="Decision & Partner Agent failed.")
                raise
        if production_draft is not None and production_draft.policy_evaluation is not None:
            evaluations = [
                item.model_dump(mode="json")
                for item in production_draft.policy_evaluation.rule_evaluations
            ]
        else:
            evaluations = evaluate_governance_rules(
                state["case_package"].risk_rules,
                state["case_package"],
                finance_output=state["finance_output"],
                risk_output=state["risk_output"],
                decision_output=output,
            )
        state["case_package"].governance_evaluations = evaluations
        # A Decision Draft may be successfully produced even when its business
        # conclusion is "need_more_data".  That is a valid, evidence-based
        # outcome (not an execution failure), so the runtime trace must not
        # paint the Decision Agent red/blocked.  The terminal route still uses
        # ``output_requires_more_data`` below and therefore never advances to
        # Founder approval until the missing evidence is resolved.
        decision_requires_more_data = output_requires_more_data(output)
        emit(
            "decision_completed",
            stage="decision",
            status="completed",
            summary=(
                f"{output.summary} Decision Draft is complete; additional data is required before a final decision."
                if decision_requires_more_data
                else output.summary
            ),
            input_reference="CasePackage+FinanceAgentOutput+RiskAgentOutput",
            output_reference="DecisionAgentOutput",
            evidence_refs=output.evidence_used,
            masked_fields=state["case_package"].masked_fields,
        )
        artifacts = register_handoff(
            state.get("artifacts"), producer_stage="decision", artifact=production_draft or DecisionDraft(
            artifact_id=f"{state['intake'].case_id}:decision:v1",
            produced_by=output.agent_name,
            evidence_refs=output.evidence_used,
            summary=output.summary,
            payload={
                "required_actions": output.required_actions,
                "partner_recommendation": output.partner_recommendation,
                "risk_notes": output.risk_notes,
            },
            recommendation=output.recommended_decision,
        ))
        emit_workbench(
            "produce_artifact",
            stage="decision",
            title="Produce Decision Draft",
            status="completed",
            evidence_refs=output.evidence_used,
            artifact_ref="DecisionDraft",
            result_summary=(
                f"{output.summary} Decision Draft is complete; additional data is required before a final decision."
                if decision_requires_more_data
                else output.summary
            ),
        )
        return {"decision_output": output, "artifacts": artifacts}

    def approval_node(state: WorkflowState) -> WorkflowState:
        require_handoff("approval", state.get("artifacts"))
        emit(
            "approval_gate_started",
            stage="approval",
            status="running",
            summary="Deterministic Founder Approval Gate started.",
            input_reference="CasePackage+AgentOutputs",
        )
        approval = evaluate_approval(
            state["case_package"],
            state["finance_output"],
            state["risk_output"],
            state["decision_output"],
        )
        for result in state["case_package"].api_governance_evaluations:
            if result.get("status") != "approval_required":
                continue
            emit(
                "api_policy_approval_required",
                stage="approval",
                status="blocked",
                summary=f"API policy {result['rule_id']} requires Founder approval.",
                input_reference="22_API_HANDLING_RULES+DecisionAgentOutput",
                output_reference=result["rule_id"],
                masked_fields=state["case_package"].masked_fields,
            )
        pending = approval["approval_status"] == "pending_founder_approval"
        emit(
            "approval_triggered" if pending else "approval_not_required",
            stage="approval",
            status="blocked" if pending else "completed",
            summary=(
                "Founder approval is required by governance rules."
                if pending
                else "No Founder approval rule is blocking the decision."
            ),
            output_reference="ApprovalDecision",
        )
        return approval

    def decision_card_node(state: WorkflowState) -> WorkflowState:
        emit(
            "decision_card_started",
            stage="decision_card",
            status="running",
            summary="Building the decision card from structured workflow outputs.",
            input_reference="DecisionAgentOutput+ApprovalDecision",
        )
        decision = state["decision_output"]
        approval_status = state.get("approval_status", "not_required")
        terminal_state = derive_terminal_state(
            match_result=state.get("match_result"),
            case_package=state.get("case_package"),
            outputs=(
                state.get("finance_output"),
                state.get("risk_output"),
                state.get("decision_output"),
            ),
            approval_decision=ApprovalDecision(
                requires_human_approval=state.get("requires_human_approval", False),
                approval_reason=state.get("approval_reason", []),
                approval_status=approval_status,
            ),
        )
        result = {
            "terminal_state": terminal_state,
            "decision_card": DecisionCard(
                recommended_decision=decision.recommended_decision,
                confidence=decision.confidence,
                top_reasons=decision.key_findings,
                required_actions=decision.required_actions,
                partner_recommendation=decision.partner_recommendation,
                risk_notes=decision.risk_notes,
                approval_status=approval_status,
            ),
        }
        emit(
            "decision_card_finalized",
            stage="decision_card",
            status="completed" if terminal_state == "decision_ready" else "blocked",
            summary=f"Decision Card prepared with terminal state {terminal_state}.",
            output_reference="DecisionCard",
            evidence_refs=decision.evidence_used,
        )
        return result

    def not_matched_terminal(state: WorkflowState) -> WorkflowState:
        emit(
            "evidence_gate_blocked",
            stage="evidence_gate",
            status="blocked",
            summary=f"Evidence Gate stopped at {state['match_result'].match_status}.",
            output_reference="MatchResult",
        )
        return {"terminal_state": "not_matched"}

    def need_more_data_terminal(_state: WorkflowState) -> WorkflowState:
        return {"terminal_state": "need_more_data"}

    def escalation_terminal(_state: WorkflowState) -> WorkflowState:
        emit(
            "approval_triggered",
            stage="approval",
            status="blocked",
            summary="Agent escalation requires Founder review.",
            output_reference="ApprovalDecision",
        )
        return {
            "requires_human_approval": True,
            "approval_status": "pending_founder_approval",
            "approval_reason": ["agent_escalation"],
            "approval_reason_codes": ["agent_escalation"],
            "approval_conditions": [],
            "allowed_actions": [
                "approve_with_conditions",
                "reject",
                "request_revision",
            ],
            "terminal_state": "approval_pending",
        }

    def route_after_match(state: WorkflowState) -> str:
        status = state["match_result"].match_status
        if status in {"matched", "new_external_entity"}:
            return "package"
        return "not_matched_terminal"

    def route_after_package(state: WorkflowState) -> str:
        return (
            "finance"
            if state["case_package"].evidence_gate_result
            and state["case_package"].evidence_gate_result.status == "case_package_ready"
            else "need_more_data_terminal"
        )

    def route_after_finance(state: WorkflowState) -> str:
        if output_requires_more_data(state["finance_output"]):
            return "need_more_data_terminal"
        if output_is_escalated(state["finance_output"]):
            return "escalation_terminal"
        return "risk"

    def route_after_risk(state: WorkflowState) -> str:
        if output_requires_more_data(state["risk_output"]):
            return "need_more_data_terminal"
        return "decision"

    def route_after_decision(state: WorkflowState) -> str:
        if output_requires_more_data(state["decision_output"]):
            # Finance/Risk handoffs can still support a useful, cited decision
            # report when one Decision rule is not evaluable. Build that report
            # and preserve a resumable `need_more_data` terminal state instead
            # of stopping before the Decision Card exists.
            return "decision_card"
        return "approval"

    graph = StateGraph(WorkflowState)
    graph.add_node("match", match_node)
    graph.add_node("package", package_node)
    graph.add_node("finance", finance_node)
    graph.add_node("risk", risk_node)
    graph.add_node("decision", decision_node)
    graph.add_node("approval", approval_node)
    graph.add_node("decision_card", decision_card_node)
    graph.add_node("not_matched_terminal", not_matched_terminal)
    graph.add_node("need_more_data_terminal", need_more_data_terminal)
    graph.add_node("escalation_terminal", escalation_terminal)

    graph.add_edge(START, "match")
    graph.add_conditional_edges(
        "match",
        route_after_match,
        {
            "package": "package",
            "not_matched_terminal": "not_matched_terminal",
        },
    )
    graph.add_conditional_edges(
        "package",
        route_after_package,
        {
            "finance": "finance",
            "need_more_data_terminal": "need_more_data_terminal",
        },
    )
    graph.add_conditional_edges(
        "finance",
        route_after_finance,
        {
            "risk": "risk",
            "need_more_data_terminal": "need_more_data_terminal",
            "escalation_terminal": "escalation_terminal",
        },
    )
    graph.add_conditional_edges(
        "risk",
        route_after_risk,
        {
            "decision": "decision",
            "need_more_data_terminal": "need_more_data_terminal",
        },
    )
    graph.add_conditional_edges(
        "decision",
        route_after_decision,
        {
            "approval": "approval",
            "decision_card": "decision_card",
        },
    )
    graph.add_edge("approval", "decision_card")
    graph.add_edge("decision_card", END)
    graph.add_edge("not_matched_terminal", END)
    graph.add_edge("need_more_data_terminal", END)
    graph.add_edge("escalation_terminal", END)

    return graph.compile()
