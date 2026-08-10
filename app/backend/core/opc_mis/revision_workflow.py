"""Selective finals rerun orchestration over the existing agent executors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, Field

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.case_revisions import FactChange, ImpactPlan, route_impact


class CaseContextBundle(BaseModel):
    case_id: str
    revision_id: str
    parent_revision_id: str
    revision_number: int
    # `changes` are only the delta confirmed for this revision; retain that
    # narrow scope for the Decision report.  Finance/Risk also receive the
    # complete, ordered history because their deterministic workspace must
    # represent V1 + every confirmed revision, not merely the latest delta.
    changes: list[FactChange]
    effective_changes: list[FactChange] = Field(default_factory=list)
    impact_plan: ImpactPlan


@dataclass(frozen=True)
class RevisionExecutors:
    finance: Callable[[CaseContextBundle], FinanceAssessment]
    risk: Callable[[CaseContextBundle, FinanceAssessment], RiskAssessment]
    decision: Callable[
        [CaseContextBundle, FinanceAssessment, RiskAssessment],
        DecisionDraft,
    ]


class RevisionWorkflowResult(BaseModel):
    context: CaseContextBundle
    impact_plan: ImpactPlan
    finance_assessment: FinanceAssessment
    risk_assessment: RiskAssessment
    decision_draft: DecisionDraft


def _finance_changed_materially(
    previous: FinanceAssessment,
    current: FinanceAssessment,
) -> bool:
    return (previous.calculation or {}) != (current.calculation or {})


def _risk_passthrough(
    context: CaseContextBundle,
    parent: RiskAssessment,
) -> RiskAssessment:
    change_refs = [
        ref for change in context.changes for ref in change.source_refs
    ]
    return RiskAssessment(
        artifact_id=f"{context.case_id}:risk:v{context.revision_number}",
        produced_by="revision_harness",
        evidence_refs=list(
            dict.fromkeys([parent.artifact_id, *parent.evidence_refs, *change_refs])
        ),
        summary=(
            "Risk controls were revalidated against the revised Finance "
            "Assessment; no material risk change was detected."
        ),
        rule_codes=list(parent.rule_codes),
        payload={
            **parent.payload,
            "status": "no_material_change",
            "reused_from": parent.artifact_id,
        },
    )


def run_revision_workflow(
    *,
    case_id: str,
    revision_id: str,
    parent_revision_id: str,
    revision_number: int,
    changes: list[FactChange],
    effective_changes: list[FactChange] | None = None,
    parent_finance: FinanceAssessment,
    parent_risk: RiskAssessment,
    executors: RevisionExecutors,
) -> RevisionWorkflowResult:
    """Execute only invalidated work, always ending with a new decision."""

    impact_plan = route_impact(changes)
    context = CaseContextBundle(
        case_id=case_id,
        revision_id=revision_id,
        parent_revision_id=parent_revision_id,
        revision_number=revision_number,
        changes=changes,
        effective_changes=effective_changes or changes,
        impact_plan=impact_plan,
    )
    finance = (
        executors.finance(context)
        if "finance" in impact_plan.stages_to_run
        else parent_finance
    )
    if "risk" not in impact_plan.stages_to_run:
        risk = parent_risk
    else:
        direct_risk_change = any(
            change.change_type in {"deadline_change", "scope_change"}
            for change in changes
        )
        if direct_risk_change or _finance_changed_materially(parent_finance, finance):
            risk = executors.risk(context, finance)
        else:
            risk = _risk_passthrough(context, parent_risk)
    decision = executors.decision(context, finance, risk)
    return RevisionWorkflowResult(
        context=context,
        impact_plan=impact_plan,
        finance_assessment=finance,
        risk_assessment=risk,
        decision_draft=decision,
    )
