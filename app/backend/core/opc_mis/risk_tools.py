"""Deterministic operational and contract exposure checks."""
from __future__ import annotations

from pydantic import BaseModel, Field

from opc_mis.finance_tools import ProjectCashflowResult
from opc_mis.workspace import CaseFacts, TeamPackContext


class CapacityCheck(BaseModel):
    rule_codes: list[str] = Field(default_factory=list)
    shortfall: int = 0
    status: str = "evaluated"
    reason: str | None = None


class ContractExposureCheck(BaseModel):
    rule_codes: list[str] = Field(default_factory=list)
    penalty_exposure: float = 0.0
    penalty_status: str = "evaluated"
    penalty_reason: str | None = None


def evaluate_delivery_capacity(facts: CaseFacts, _context: TeamPackContext) -> CapacityCheck:
    scope_change_requires_review = bool(
        facts.capacity_drivers.get("scope_change_requires_review")
    )
    if (
        facts.capacity_drivers.get("available_contractors") is None
        or facts.capacity_drivers.get("required_contractors") is None
    ):
        return CapacityCheck(
            rule_codes=["SCOPE_CHANGE_REVIEW"] if scope_change_requires_review else [],
            status="not_evaluable",
            reason=(
                "Scope changed and the authorised case context has no evidenced capacity counts."
                if scope_change_requires_review
                else "Available and required contractor counts are not present in the authorised case context."
            ),
        )
    available = int(facts.capacity_drivers.get("available_contractors") or 0)
    required = int(facts.capacity_drivers.get("required_contractors") or 0)
    shortfall = max(required - available, 0)
    codes = ["CAPACITY_SHORTFALL"] if shortfall else []
    if scope_change_requires_review:
        codes.append("SCOPE_CHANGE_REVIEW")
    return CapacityCheck(
        rule_codes=codes,
        shortfall=shortfall,
    )


def evaluate_contract_exposure(
    facts: CaseFacts,
    finance: ProjectCashflowResult,
) -> ContractExposureCheck:
    rule_codes: list[str] = []
    if finance.peak_funding_gap > 0:
        rule_codes.append("CASH_RESERVE_BREACH")
    if facts.penalty_terms.get("planned_delay_days") is None:
        return ContractExposureCheck(
            rule_codes=rule_codes,
            penalty_status="not_evaluable",
            penalty_reason="No evidenced delivery delay is present for penalty calculation.",
        )
    delay_days = int(facts.penalty_terms.get("planned_delay_days") or 0)
    threshold_days = int(facts.penalty_terms.get("threshold_days") or 7)
    penalty_exposure = 0.0
    if delay_days > threshold_days:
        penalty_exposure = float(facts.contract_value or 0) * float(facts.penalty_terms.get("rate") or 0)
        rule_codes.append("LATE_DELIVERY_PENALTY")
    return ContractExposureCheck(rule_codes=rule_codes, penalty_exposure=penalty_exposure)
