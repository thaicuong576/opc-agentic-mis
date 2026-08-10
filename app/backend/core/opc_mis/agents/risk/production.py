from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from opc_mis.agents.finance.production import source_blocks_from_documents
from opc_mis.agents.risk.activity import RiskActivityEvent, RiskActivityProjector
from opc_mis.agents.risk.contracts import RiskInputIssue
from opc_mis.agents.risk.events import RiskAgentEvent
from opc_mis.agents.risk.input_assembler import assemble_risk_input
from opc_mis.agents.risk.live_loop import MiniMaxRiskToolLoop, RiskToolLoopResult
from opc_mis.artifacts import FinanceAssessment, RiskAssessment
from opc_mis.contracts import CaseIntake, CasePackage, RiskAgentOutput
from opc_mis.case_revisions import FactChange
from opc_mis.diagnostics import capture_diagnostic


class ProductionRiskResult(BaseModel):
    risk_output: RiskAgentOutput
    assessment: RiskAssessment | None = None
    blocked_reason: str | None = None
    activities: list[RiskActivityEvent] = Field(default_factory=list)


class ProductionRiskExecutor:
    def __init__(self, loop_factory: Callable[[], Any] = MiniMaxRiskToolLoop) -> None:
        self._loop_factory = loop_factory

    @staticmethod
    def _blocked_output(reason: str, issues: list[RiskInputIssue] | None = None) -> RiskAgentOutput:
        return RiskAgentOutput(
            agent_name="Risk & Compliance Agent", status="need_more_data", summary=reason,
            key_findings=[], evidence_used=list(dict.fromkeys(ref for issue in (issues or []) for ref in issue.evidence_refs)),
            missing_evidence=[issue.code for issue in (issues or [])] or ["risk_assessment"], confidence="low",
            requires_human_approval=False, approval_reason=[], next_recommended_route="need_more_data",
        )

    @staticmethod
    def _output_from_assessment(assessment: RiskAssessment) -> RiskAgentOutput:
        payload = assessment.payload
        risk_level = str(payload.get("risk_level") or "medium")
        requires_approval = risk_level in {"high", "critical"}
        return RiskAgentOutput(
            agent_name="Risk & Compliance Agent", status="escalated" if requires_approval else "completed",
            summary=assessment.summary, key_findings=[assessment.summary], evidence_used=list(assessment.evidence_refs),
            missing_evidence=[], confidence="high", requires_human_approval=requires_approval,
            approval_reason=["high_or_critical_risk"] if requires_approval else [],
            next_recommended_route="decision_synthesis", risk_level=risk_level,
            risk_flags=list(payload.get("risk_flags") or []), rule_hits=list(assessment.rule_codes),
            human_checkpoints=list(payload.get("human_checkpoints") or []),
            rule_evaluations=list(assessment.rule_evaluations),
        )

    def run(self, *, case_package: CasePackage, intake: CaseIntake, finance_assessment: FinanceAssessment,
            source_documents: list[dict[str, Any]] | None, source_workbook: str,
            revision_number: int = 1, confirmed_changes: list[FactChange] | None = None,
            activity_sink: Callable[[RiskActivityEvent], None] | None = None,
            observability_sink: Callable[[Any], None] | None = None) -> ProductionRiskResult:
        assembly = assemble_risk_input(
            intake, case_package, finance_assessment, source_blocks_from_documents(source_documents),
            source_workbook=source_workbook,
            revision_number=revision_number,
            confirmed_changes=confirmed_changes,
        )
        if assembly.ready_input is None:
            reason = assembly.issues[0].summary if assembly.issues else "Risk input is not ready."
            activity = RiskActivityEvent(activity_id="risk.input_validation", phase="intake", status="blocked", title="Kiểm tra input Risk", summary=reason)
            if activity_sink: activity_sink(activity)
            return ProductionRiskResult(risk_output=self._blocked_output(reason, assembly.issues), blocked_reason=reason, activities=[activity])
        projector = RiskActivityProjector()
        activities = projector.start()
        if activity_sink:
            for activity in activities: activity_sink(activity)

        def on_event(event):
            if observability_sink:
                observability_sink(event)
            for activity in projector.consume(event):
                activities.append(activity)
                if activity_sink: activity_sink(activity)

        try:
            result: RiskToolLoopResult = self._loop_factory().run(assembly.ready_input, event_sink=on_event)
        except Exception as error:
            reason = "Risk provider could not start the bounded assessment."
            diagnostic = capture_diagnostic(
                error,
                error_code="RISK_AGENT_EXECUTION_FAILED",
                stage="risk",
                operation="run_bounded_risk_agent",
                safe_message=reason,
                case_id=intake.case_id,
            )
            if observability_sink:
                observability_sink(
                    RiskAgentEvent(
                        kind="blocked",
                        summary=reason,
                        payload_ref=diagnostic.error_id,
                        metadata={
                            "diagnostic": diagnostic.model_dump(mode="json"),
                        },
                    )
                )
            activity = RiskActivityEvent(activity_id="risk.assessment", phase="assessment", status="blocked", title="Tạo Risk Assessment", summary=reason)
            activities.append(activity)
            if activity_sink: activity_sink(activity)
            return ProductionRiskResult(risk_output=self._blocked_output(reason), blocked_reason=reason, activities=activities)
        if result.assessment is None:
            reason = result.blocked_reason or "Risk did not create a validated assessment."
            if not any(item.activity_id == "risk.assessment" and item.status == "blocked" for item in activities):
                activity = RiskActivityEvent(activity_id="risk.assessment", phase="assessment", status="blocked", title="Tạo Risk Assessment", summary=reason)
                activities.append(activity)
                if activity_sink: activity_sink(activity)
            return ProductionRiskResult(risk_output=self._blocked_output(reason), blocked_reason=reason, activities=activities)
        return ProductionRiskResult(risk_output=self._output_from_assessment(result.assessment), assessment=result.assessment, activities=activities)
