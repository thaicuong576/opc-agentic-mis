"""Typed facts and artifact registry for an evidence-backed decision case."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class WorkspaceBlocked(ValueError):
    """Raised when a business step lacks an explicit, critical input."""


class ScheduleLine(BaseModel):
    period: str = Field(min_length=1)
    amount: float


class EvidenceLink(BaseModel):
    field: str = Field(min_length=1)
    evidence_ref: str = Field(min_length=1)


class FactConflict(BaseModel):
    field: str
    evidence_refs: list[str] = Field(min_length=2)
    detail: str
    blocking: bool = True


class MissingDriver(BaseModel):
    field: str
    reason: str
    blocking: bool = True


class TeamPackContext(BaseModel):
    source_workbook: str = Field(min_length=1)
    workbook_sha256: str | None = None
    related_records: list[str] = Field(default_factory=list)
    cashflow_series: list[dict[str, Any]] = Field(default_factory=list)
    # A schedule can only be treated as already represented in 09_CASHFLOW
    # after the adapter finds an exact period-and-amount reconciliation.
    cashflow_baseline_scope: Literal[
        "includes_reconciled_orders", "unconfirmed"
    ] = "unconfirmed"
    reconciled_payment_periods: list[str] = Field(default_factory=list)
    reconciled_scheduled_value: float = 0.0


class CaseFacts(BaseModel):
    contract_value: float | None = None
    opening_cash: float | None = None
    reserve_threshold: float | None = None
    payment_schedule: list[ScheduleLine] = Field(default_factory=list)
    delivery_cost_schedule: list[ScheduleLine] = Field(default_factory=list)
    capacity_drivers: dict[str, Any] = Field(default_factory=dict)
    penalty_terms: dict[str, Any] = Field(default_factory=dict)


class CaseWorkspace(BaseModel):
    case_id: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    facts: CaseFacts
    evidence_links: list[EvidenceLink] = Field(default_factory=list)
    conflicts: list[FactConflict] = Field(default_factory=list)
    missing_drivers: list[MissingDriver] = Field(default_factory=list)
    team_pack_context: TeamPackContext
    artifacts: dict[str, Any] = Field(default_factory=dict)

    def require_financial_drivers(self) -> None:
        missing = [
            name
            for name in ("contract_value", "opening_cash", "reserve_threshold")
            if getattr(self.facts, name) is None
        ]
        if not self.facts.payment_schedule:
            missing.append("payment_schedule")
        if not self.facts.delivery_cost_schedule:
            missing.append("delivery_cost_schedule")
        blocking_conflicts = [conflict.field for conflict in self.conflicts if conflict.blocking]
        missing.extend(driver.field for driver in self.missing_drivers if driver.blocking)
        missing.extend(blocking_conflicts)
        if missing:
            raise WorkspaceBlocked("Missing or conflicting critical financial drivers: " + ", ".join(dict.fromkeys(missing)))

    def register_artifact(self, artifact: Any) -> None:
        self.artifacts[str(artifact.kind)] = artifact

    def require_artifact(self, kind: str) -> Any:
        artifact = self.artifacts.get(kind)
        if artifact is None:
            required_name = {
                "finance_assessment": "FinanceAssessment",
                "risk_assessment": "RiskAssessment",
                "decision_draft": "DecisionDraft",
            }.get(kind, kind)
            raise WorkspaceBlocked(f"{required_name} is required before this step can start.")
        return artifact
