"""Typed, safe artifacts exchanged between core decision agents."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from opc_mis.contracts import DecisionPolicyEvaluation, DecisionRuleEvaluation


class AgentArtifact(BaseModel):
    artifact_id: str
    kind: str
    produced_by: str
    evidence_refs: list[str] = Field(default_factory=list)
    summary: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class FinanceAssessment(AgentArtifact):
    kind: Literal["finance_assessment"] = "finance_assessment"
    calculation: dict[str, Any] | None = None
    rule_evaluations: list[DecisionRuleEvaluation] = Field(default_factory=list)


class RiskAssessment(AgentArtifact):
    kind: Literal["risk_assessment"] = "risk_assessment"
    rule_codes: list[str] = Field(default_factory=list)
    rule_evaluations: list[DecisionRuleEvaluation] = Field(default_factory=list)


class DecisionDraft(AgentArtifact):
    kind: Literal["decision_draft"] = "decision_draft"
    recommendation: str | None = None
    rule_evaluations: list[DecisionRuleEvaluation] = Field(default_factory=list)
    policy_evaluation: DecisionPolicyEvaluation | None = None
