from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from opc_mis.agents.decision.activity import DecisionActivityEvent, DecisionActivityProjector
from opc_mis.agents.decision.contracts import DecisionInputIssue
from opc_mis.agents.decision.events import DecisionAgentEvent
from opc_mis.agents.decision.input_assembler import assemble_decision_input
from opc_mis.agents.decision.live_loop import MiniMaxDecisionToolLoop
from opc_mis.agents.finance.production import source_blocks_from_documents
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.contracts import CaseIntake, CasePackage, DecisionAgentOutput
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.decision_confidence import evaluate_artifact_decision_confidence


class ProductionDecisionResult(BaseModel):
    decision_output: DecisionAgentOutput
    draft: DecisionDraft | None = None
    blocked_reason: str | None = None
    activities: list[DecisionActivityEvent] = Field(default_factory=list)


class ProductionDecisionExecutor:
    def __init__(self, loop_factory: Callable[[], Any] = MiniMaxDecisionToolLoop): self._loop_factory = loop_factory

    @staticmethod
    def _blocked(reason, issues: list[DecisionInputIssue] | None = None):
        return DecisionAgentOutput(agent_name="Decision & Partner Agent", status="need_more_data", summary=reason, key_findings=[], evidence_used=list(dict.fromkeys(ref for issue in (issues or []) for ref in issue.evidence_refs)), missing_evidence=[issue.code for issue in (issues or [])] or ["decision_draft"], confidence="low", requires_human_approval=False, approval_reason=[], next_recommended_route="need_more_data", recommended_decision="need_more_data")

    @staticmethod
    def _output(
        draft: DecisionDraft,
        finance_assessment: FinanceAssessment,
        risk_assessment: RiskAssessment,
    ):
        payload = draft.payload
        risk_level = str(payload.get("risk_level") or "medium")
        policy = draft.policy_evaluation
        approval = bool(
            policy.founder_approval_required
            if policy is not None
            else risk_level in {"high", "critical"}
        )
        confidence = evaluate_artifact_decision_confidence(
            finance_assessment,
            risk_assessment,
        )
        blocked = bool(policy and policy.disposition == "blocked")
        return DecisionAgentOutput(
            agent_name="Decision & Partner Agent",
            status="need_more_data" if blocked else "escalated" if approval else "completed",
            summary=draft.summary,
            key_findings=[draft.summary],
            evidence_used=list(draft.evidence_refs),
            missing_evidence=list(policy.missing_rule_ids) if blocked and policy else [],
            confidence=confidence.level,
            requires_human_approval=approval,
            approval_reason=list(policy.hard_gate_rule_ids) if approval and policy else [],
            next_recommended_route="need_more_data" if blocked else "founder_approval" if approval else "approval_gate",
            recommended_decision=draft.recommendation or "need_more_data",
            required_actions=list(payload.get("required_actions") or []),
            partner_recommendation=payload.get("partner_recommendation"),
            risk_notes=list(payload.get("risk_notes") or []),
            policy_evaluation=policy,
        )

    def run(self, *, case_package: CasePackage, intake: CaseIntake, finance_assessment: FinanceAssessment, risk_assessment: RiskAssessment, source_documents: list[dict[str, Any]] | None, source_workbook: str,
            revision_id: str = "REV-BASELINE", decision_version: int = 1,
            confirmed_changes: list[dict[str, Any]] | None = None,
            activity_sink: Callable[[DecisionActivityEvent], None] | None = None,
            observability_sink: Callable[[Any], None] | None = None):
        assembly = assemble_decision_input(
            intake, case_package, finance_assessment, risk_assessment,
            source_blocks_from_documents(source_documents), source_workbook=source_workbook,
            revision_id=revision_id, decision_version=decision_version,
            confirmed_changes=confirmed_changes,
        )
        if assembly.ready_input is None:
            reason = assembly.issues[0].summary if assembly.issues else "Decision input is not ready."; activity = DecisionActivityEvent(activity_id="decision.input_validation", phase="intake", status="blocked", title="Kiểm tra input Decision", summary=reason)
            if activity_sink: activity_sink(activity)
            return ProductionDecisionResult(decision_output=self._blocked(reason, assembly.issues), blocked_reason=reason, activities=[activity])
        projector, activities = DecisionActivityProjector(), []
        for activity in projector.start():
            activities.append(activity)
            if activity_sink: activity_sink(activity)
        def on_event(event):
            if observability_sink:
                observability_sink(event)
            for activity in projector.consume(event):
                activities.append(activity)
                if activity_sink: activity_sink(activity)
        try:
            # Decision receives validated upstream handoffs and its own allowed
            # partner/credit context. Raw dossier blocks stay behind the
            # Finance/Risk artifact boundary in the production path.
            bounded_input = assembly.ready_input.model_copy(update={
                "submission_blocks": [],
                "submission_evidence_ids": [],
            })
            result = self._loop_factory().run(bounded_input, event_sink=on_event)
        except Exception as error:
            reason = "Decision provider could not create a validated draft."
            diagnostic = capture_diagnostic(
                error,
                error_code="DECISION_AGENT_EXECUTION_FAILED",
                stage="decision",
                operation="run_bounded_decision_agent",
                safe_message=reason,
                case_id=intake.case_id,
                revision_id=revision_id,
            )
            if observability_sink:
                observability_sink(
                    DecisionAgentEvent(
                        kind="blocked",
                        summary=reason,
                        payload_ref=diagnostic.error_id,
                        metadata={
                            "diagnostic": diagnostic.model_dump(mode="json"),
                        },
                    )
                )
            result = None
        if result is None or result.draft is None:
            reason = getattr(result, "blocked_reason", None) or "Decision provider could not create a validated draft."
            if not any(item.activity_id == "decision.draft" and item.status == "blocked" for item in activities):
                activity = DecisionActivityEvent(activity_id="decision.draft", phase="decision", status="blocked", title="Tạo Decision Draft", summary=reason); activities.append(activity)
                if activity_sink: activity_sink(activity)
            return ProductionDecisionResult(decision_output=self._blocked(reason), blocked_reason=reason, activities=activities)
        return ProductionDecisionResult(
            decision_output=self._output(
                result.draft,
                finance_assessment,
                risk_assessment,
            ),
            draft=result.draft,
            activities=activities,
        )
