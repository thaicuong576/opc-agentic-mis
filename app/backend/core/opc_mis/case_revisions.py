"""Case-revision contracts and deterministic affected-agent routing."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from opc_mis.crisis_registry import SPECS_BY_FIELD

ChangeType = Literal[
    "deadline_change",
    "cost_change",
    "payment_change",
    "finance_condition_change",
    "scope_change",
    "evidence_change",
]
RevisionSource = Literal[
    "initial_upload",
    "new_document",
    "founder_revision",
    "crisis_card",
]
AgentStage = Literal["finance", "risk", "decision"]


class FactChange(BaseModel):
    change_type: ChangeType
    field: str = Field(min_length=1)
    before: Any
    after: Any
    unit: str = Field(min_length=1)
    source_refs: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def require_a_real_change(self) -> "FactChange":
        if self.before == self.after:
            raise ValueError("Fact change must have different before and after values.")
        return self


class RevisionCandidate(BaseModel):
    case_id: str = Field(min_length=1)
    parent_revision_id: str = Field(min_length=1)
    source: RevisionSource
    changes: list[FactChange] = Field(min_length=1)


class ImpactPlan(BaseModel):
    earliest_stage: AgentStage
    stages_to_run: list[AgentStage]
    change_types: list[ChangeType]


_STAGE_ORDER: tuple[AgentStage, ...] = ("finance", "risk", "decision")
def route_impact(changes: list[FactChange]) -> ImpactPlan:
    """Return the earliest invalidated stage and every downstream stage."""

    candidate = RevisionCandidate(
        case_id="routing-validation",
        parent_revision_id="routing-validation",
        source="crisis_card",
        changes=changes,
    )
    stages: list[AgentStage] = []
    for change in candidate.changes:
        spec = SPECS_BY_FIELD.get(change.field)
        if spec is None:
            raise ValueError(f"Unsupported revision fact field: {change.field}")
        if change.change_type != spec.change_type or change.unit != spec.unit:
            raise ValueError(f"Revision field contract mismatch: {change.field}")
        stages.append(spec.earliest_stage)
    earliest = min(stages, key=_STAGE_ORDER.index)
    return ImpactPlan(
        earliest_stage=earliest,
        stages_to_run=list(_STAGE_ORDER[_STAGE_ORDER.index(earliest) :]),
        change_types=[change.change_type for change in candidate.changes],
    )
