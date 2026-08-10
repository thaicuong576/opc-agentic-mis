"""Production adapter for the bounded Finance stage.

This module is deliberately independent from the graph: it turns an
Evidence-Gate-approved package into Finance input, executes the bounded tool
loop, and exposes only safe semantic activity updates to its caller.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from opc_mis.agents.finance.activity import FinanceActivityEvent, FinanceActivityProjector
from opc_mis.agents.finance.contracts import FinanceInputIssue, FinanceReadyInput
from opc_mis.agents.finance.events import FinanceAgentEvent
from opc_mis.agents.finance.live_loop import FinanceToolLoopResult, MiniMaxFinanceToolLoop
from opc_mis.artifacts import FinanceAssessment
from opc_mis.contracts import CaseIntake, CasePackage, EvidenceBlock, FinanceAgentOutput
from opc_mis.case_revisions import FactChange
from opc_mis.crisis_workspace import apply_crisis_changes
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.workspace import WorkspaceBlocked
from opc_mis.workspace_adapter import build_case_workspace


def source_blocks_from_documents(source_documents: list[dict[str, Any]] | None) -> list[EvidenceBlock]:
    """Rehydrate only evidence blocks already authorised for this server-side run."""
    blocks: list[EvidenceBlock] = []
    for document in source_documents or []:
        for block in document.get("blocks", []) or []:
            blocks.append(EvidenceBlock.model_validate(block))
    return blocks


class FinanceProductionInput(BaseModel):
    ready_input: FinanceReadyInput | None = None
    issues: list[FinanceInputIssue] = Field(default_factory=list)


def assemble_from_gated_package(
    *,
    case_package: CasePackage,
    intake: CaseIntake,
    source_documents: list[dict[str, Any]] | None,
    source_workbook: str,
    revision_number: int = 1,
    confirmed_changes: list[FactChange] | None = None,
) -> FinanceProductionInput:
    """Use the existing gated package; never construct a second CasePackage."""
    blocks = source_blocks_from_documents(source_documents)
    if not blocks:
        return FinanceProductionInput(issues=[FinanceInputIssue(
            code="missing_authorised_finance_source",
            summary="Finance cannot start because no authorised submitted evidence blocks are attached to this run.",
        )])
    try:
        workspace = build_case_workspace(case_package, source_workbook=source_workbook)
        if confirmed_changes:
            workspace = apply_crisis_changes(
                workspace,
                confirmed_changes,
                revision_number=revision_number,
            )
    except WorkspaceBlocked as error:
        return FinanceProductionInput(issues=[FinanceInputIssue(
            code="missing_critical_finance_driver",
            summary=str(error),
        )])
    issues = [
        FinanceInputIssue(
            code="missing_critical_finance_driver",
            summary=driver.reason,
            evidence_refs=[link.evidence_ref for link in workspace.evidence_links if link.field == driver.field],
        )
        for driver in workspace.missing_drivers
        if driver.blocking
    ]
    issues.extend(
        FinanceInputIssue(
            code="unresolved_finance_conflict",
            summary=conflict.detail,
            evidence_refs=conflict.evidence_refs,
        )
        for conflict in workspace.conflicts
        if conflict.blocking
    )
    if issues:
        return FinanceProductionInput(issues=issues)
    return FinanceProductionInput(ready_input=FinanceReadyInput(
        intake=intake,
        case_package=case_package,
        workspace=workspace,
        submission_blocks=blocks,
        submission_evidence_ids=[block.evidence_id for block in blocks],
        team_pack_evidence_refs=[link.evidence_ref for link in workspace.evidence_links],
        artifact_version=revision_number,
    ))


class ProductionFinanceResult(BaseModel):
    finance_output: FinanceAgentOutput
    assessment: FinanceAssessment | None = None
    blocked_reason: str | None = None
    activities: list[FinanceActivityEvent] = Field(default_factory=list)


class ProductionFinanceExecutor:
    """Run bounded Finance and convert its validated artifact to graph output."""

    def __init__(self, loop_factory: Callable[[], Any] = MiniMaxFinanceToolLoop) -> None:
        self._loop_factory = loop_factory

    @staticmethod
    def _blocked_output(issues: list[FinanceInputIssue], reason: str) -> FinanceAgentOutput:
        return FinanceAgentOutput(
            agent_name="Data & Finance Agent",
            status="need_more_data",
            summary=reason,
            key_findings=[],
            evidence_used=list(dict.fromkeys(ref for issue in issues for ref in issue.evidence_refs)),
            missing_evidence=[issue.code for issue in issues] or ["finance_assessment"],
            confidence="low",
            requires_human_approval=False,
            approval_reason=[],
            next_recommended_route="need_more_data",
        )

    @staticmethod
    def _output_from_assessment(assessment: FinanceAssessment) -> FinanceAgentOutput:
        calculation = assessment.calculation or {}
        peak_gap = calculation.get("peak_funding_gap")
        context_metrics = assessment.payload.get("finance_metrics") or {}
        limitations = assessment.payload.get("limitations") or []
        warnings = [str(item.get("message")) for item in limitations if item.get("message")]
        if peak_gap:
            warnings.insert(0, assessment.summary)
        return FinanceAgentOutput(
            agent_name="Data & Finance Agent",
            status="completed",
            summary=assessment.summary,
            key_findings=[assessment.summary],
            evidence_used=list(assessment.evidence_refs),
            missing_evidence=[],
            confidence="medium" if limitations else "high",
            requires_human_approval=False,
            approval_reason=[],
            next_recommended_route="risk_review",
            funding_need=peak_gap,
            cashflow_warning=warnings,
            key_metrics=[
                {"metric": "peak_funding_gap", "value": peak_gap, "source": "deterministic_tool"},
                {"metric": "lowest_cash_period", "value": calculation.get("lowest_cash_period"), "source": "deterministic_tool"},
                {"metric": "gross_margin", "value": context_metrics.get("gross_margin"), "source": "04_CONTRACTS"},
                {"metric": "schedule_coverage_ratio", "value": context_metrics.get("schedule_coverage_ratio"), "source": "04_CONTRACTS+06_ORDERS"},
                {"metric": "unscheduled_contract_value", "value": context_metrics.get("unscheduled_contract_value"), "source": "04_CONTRACTS+06_ORDERS"},
            ],
            rule_evaluations=list(assessment.rule_evaluations),
        )

    @staticmethod
    def _blocked_activity(reason: str) -> FinanceActivityEvent:
        """Keep a provider failure understandable in the business activity stream."""
        return FinanceActivityEvent(
            activity_id="finance.assessment",
            phase="assessment",
            status="blocked",
            title="Tạo Finance Assessment",
            summary=reason,
        )

    @staticmethod
    def _input_blocked_activity(reason: str, issues: list[FinanceInputIssue]) -> FinanceActivityEvent:
        """Show an Evidence/Team Pack input stop in the same business feed."""
        return FinanceActivityEvent(
            activity_id="finance.input_validation",
            phase="intake",
            status="blocked",
            title="Kiểm tra input Finance",
            summary=reason,
            evidence_refs=list(dict.fromkeys(ref for issue in issues for ref in issue.evidence_refs)),
            result={"issue_codes": [issue.code for issue in issues]},
        )

    def run(
        self,
        *,
        case_package: CasePackage,
        intake: CaseIntake,
        source_documents: list[dict[str, Any]] | None,
        source_workbook: str,
        revision_number: int = 1,
        confirmed_changes: list[FactChange] | None = None,
        activity_sink: Callable[[FinanceActivityEvent], None] | None = None,
        observability_sink: Callable[[FinanceAgentEvent], None] | None = None,
    ) -> ProductionFinanceResult:
        prepared = assemble_from_gated_package(
            case_package=case_package,
            intake=intake,
            source_documents=source_documents,
            source_workbook=source_workbook,
            revision_number=revision_number,
            confirmed_changes=confirmed_changes,
        )
        if prepared.ready_input is None:
            reason = prepared.issues[0].summary if prepared.issues else "Finance input is not ready."
            blocked_activity = self._input_blocked_activity(reason, prepared.issues)
            if activity_sink:
                activity_sink(blocked_activity)
            return ProductionFinanceResult(
                finance_output=self._blocked_output(prepared.issues, reason),
                blocked_reason=reason,
                activities=[blocked_activity],
            )

        projector = FinanceActivityProjector()
        activities = projector.start(intake.case_id, prepared.ready_input)
        if activity_sink:
            for activity in activities:
                activity_sink(activity)

        def on_raw_event(event: FinanceAgentEvent) -> None:
            if observability_sink:
                observability_sink(event)
            for activity in projector.consume(event):
                activities.append(activity)
                if activity_sink:
                    activity_sink(activity)

        try:
            result: FinanceToolLoopResult = self._loop_factory().run(prepared.ready_input, event_sink=on_raw_event)
        except Exception as error:
            reason = "Finance provider could not start the bounded assessment."
            diagnostic = capture_diagnostic(
                error,
                error_code="FINANCE_AGENT_EXECUTION_FAILED",
                stage="finance",
                operation="run_bounded_finance_agent",
                safe_message=reason,
                case_id=intake.case_id,
            )
            if observability_sink:
                observability_sink(
                    FinanceAgentEvent(
                        kind="blocked",
                        summary=reason,
                        payload_ref=diagnostic.error_id,
                        metadata={
                            "diagnostic": diagnostic.model_dump(mode="json"),
                        },
                    )
                )
            blocked_activity = self._blocked_activity(reason)
            activities.append(blocked_activity)
            if activity_sink:
                activity_sink(blocked_activity)
            return ProductionFinanceResult(
                finance_output=self._blocked_output([], reason),
                blocked_reason=reason,
                activities=activities,
            )
        if result.assessment is None:
            reason = result.blocked_reason or "Finance did not create a validated assessment."
            # A well-behaved loop emits a bounded `blocked` event itself.  This
            # fallback preserves an intelligible stream if a provider exits
            # before it can emit that final event.
            if not any(activity.activity_id == "finance.assessment" and activity.status == "blocked" for activity in activities):
                blocked_activity = self._blocked_activity(reason)
                activities.append(blocked_activity)
                if activity_sink:
                    activity_sink(blocked_activity)
            return ProductionFinanceResult(
                finance_output=self._blocked_output([], reason),
                blocked_reason=reason,
                activities=activities,
            )
        return ProductionFinanceResult(
            finance_output=self._output_from_assessment(result.assessment),
            assessment=result.assessment,
            activities=activities,
        )
