"""Founder-facing business work steps, separate from technical trace events."""
from __future__ import annotations

from threading import RLock
from typing import Literal

from pydantic import BaseModel, Field


WorkbenchStepType = Literal[
    "read_evidence",
    "retrieve_team_pack",
    "reconcile_schedule",
    "run_calculation",
    "evaluate_rule",
    "produce_artifact",
    "handoff",
    "blocked",
]


class WorkbenchStep(BaseModel):
    run_id: str
    sequence_no: int
    step_type: WorkbenchStepType
    stage: str
    title: str
    status: Literal["running", "completed", "blocked", "failed"]
    evidence_refs: list[str] = Field(default_factory=list)
    artifact_ref: str | None = None
    result_summary: str | None = None


class WorkbenchEmitter:
    """In-memory stream of safe, ordered business actions for one run."""

    def __init__(self, *, run_id: str) -> None:
        self.run_id = run_id
        self.steps: list[WorkbenchStep] = []
        self._lock = RLock()

    def emit(
        self,
        step_type: WorkbenchStepType,
        *,
        stage: str,
        title: str,
        status: Literal["running", "completed", "blocked", "failed"],
        evidence_refs: list[str] | None = None,
        artifact_ref: str | None = None,
        result_summary: str | None = None,
    ) -> WorkbenchStep:
        with self._lock:
            step = WorkbenchStep(
                run_id=self.run_id,
                sequence_no=len(self.steps) + 1,
                step_type=step_type,
                stage=stage,
                title=title,
                status=status,
                evidence_refs=list(dict.fromkeys(evidence_refs or [])),
                artifact_ref=artifact_ref,
                result_summary=result_summary,
            )
            self.steps.append(step)
            return step

    def steps_for(self, stage: str) -> list[WorkbenchStep]:
        return [step for step in self.steps if step.stage == stage]
