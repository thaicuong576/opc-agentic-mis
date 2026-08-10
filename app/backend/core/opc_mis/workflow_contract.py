"""Single contract for artifacts exchanged by bounded workflow stages.

The graph is the only place that moves artifacts between agents.  This module
makes the handoff names, producer/consumer order and safe failure message
explicit so a new agent cannot silently depend on an informal payload shape.
"""
from __future__ import annotations

from typing import Mapping

from opc_mis.artifacts import AgentArtifact


class WorkflowContractError(RuntimeError):
    """A stage cannot start because its required validated handoff is absent."""


_STAGE_OUTPUTS = {
    "finance": "finance_assessment",
    "risk": "risk_assessment",
    "decision": "decision_draft",
}

_STAGE_INPUTS = {
    "finance": (),
    "risk": ("finance_assessment",),
    "decision": ("finance_assessment", "risk_assessment"),
    "approval": ("decision_draft",),
}

_ARTIFACT_LABELS = {
    "finance_assessment": "FinanceAssessment",
    "risk_assessment": "RiskAssessment",
    "decision_draft": "DecisionDraft",
}


def register_handoff(
    artifacts: Mapping[str, AgentArtifact] | None,
    *,
    producer_stage: str,
    artifact: AgentArtifact,
) -> dict[str, AgentArtifact]:
    """Validate and register one output artifact under its stable handoff key."""
    expected_kind = _STAGE_OUTPUTS.get(producer_stage)
    if expected_kind is None:
        raise WorkflowContractError(f"Unknown workflow producer stage: {producer_stage}.")
    if artifact.kind != expected_kind:
        raise WorkflowContractError(
            f"{producer_stage} must hand off {expected_kind}; received {artifact.kind}."
        )
    if not artifact.artifact_id:
        raise WorkflowContractError(f"{_ARTIFACT_LABELS[expected_kind]} requires an artifact_id.")
    if not artifact.evidence_refs:
        raise WorkflowContractError(f"{_ARTIFACT_LABELS[expected_kind]} requires evidence references.")
    result = dict(artifacts or {})
    result[expected_kind] = artifact
    return result


def require_handoff(
    consumer_stage: str,
    artifacts: Mapping[str, AgentArtifact] | None,
) -> dict[str, AgentArtifact]:
    """Return validated upstream artifacts or raise one business-safe error."""
    required = _STAGE_INPUTS.get(consumer_stage)
    if required is None:
        raise WorkflowContractError(f"Unknown workflow consumer stage: {consumer_stage}.")
    available = artifacts or {}
    missing = [kind for kind in required if kind not in available]
    if missing:
        labels = " and ".join(_ARTIFACT_LABELS[kind] for kind in missing)
        raise WorkflowContractError(f"{labels} is required before {consumer_stage.title()} Agent can start.")
    validated: dict[str, AgentArtifact] = {}
    for kind in required:
        artifact = available[kind]
        if not isinstance(artifact, AgentArtifact) or artifact.kind != kind:
            raise WorkflowContractError(f"Invalid {kind} handoff before {consumer_stage.title()} Agent can start.")
        if not artifact.evidence_refs:
            raise WorkflowContractError(f"{_ARTIFACT_LABELS[kind]} has no evidence references.")
        validated[kind] = artifact
    return validated
