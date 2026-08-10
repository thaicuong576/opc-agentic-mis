"""The executable contract for every crisis category in the Finals Team Pack.

This registry is deliberately deterministic.  An LLM may propose a field, but
only a registered field with a defined baseline and downstream effect may be
confirmed into an immutable case revision.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


ChangeTypeName = Literal[
    "deadline_change",
    "cost_change",
    "payment_change",
    "finance_condition_change",
    "scope_change",
    "evidence_change",
]


@dataclass(frozen=True)
class CrisisFieldSpec:
    field: str
    change_type: ChangeTypeName
    unit: str
    earliest_stage: Literal["finance", "risk", "decision"]
    effect: str
    requires_baseline: bool = True


# This is the code representation of sheet 17_CRISIS_CARD_TEMPLATE.  The
# optional evidence_change field is internal: it is produced by a new upload,
# never inferred by the Decision Agent from free text.
CRISIS_FIELD_SPECS: tuple[CrisisFieldSpec, ...] = (
    CrisisFieldSpec("deadline_change_days", "deadline_change", "days", "risk", "penalty_delay", False),
    CrisisFieldSpec("expected_start_date", "deadline_change", "date", "risk", "penalty_delay"),
    CrisisFieldSpec("delivery_deadline", "deadline_change", "date", "risk", "penalty_delay"),
    CrisisFieldSpec("deadline_days", "deadline_change", "days", "risk", "penalty_delay"),
    CrisisFieldSpec("cost_change_vnd", "cost_change", "VND", "finance", "cost_schedule", False),
    CrisisFieldSpec("estimated_cost", "cost_change", "VND", "finance", "cost_schedule"),
    CrisisFieldSpec("direct_cost", "cost_change", "VND", "finance", "cost_schedule"),
    CrisisFieldSpec("cost_change_percent", "cost_change", "percent", "finance", "cost_schedule", False),
    CrisisFieldSpec("payment_delay_days", "payment_change", "days", "finance", "payment_schedule", False),
    CrisisFieldSpec("payment_terms", "payment_change", "text", "finance", "payment_schedule"),
    CrisisFieldSpec("payment_due_date", "payment_change", "date", "finance", "payment_schedule"),
    CrisisFieldSpec("payment_percentage", "payment_change", "percent", "finance", "payment_schedule"),
    CrisisFieldSpec("collateral_ratio_delta", "finance_condition_change", "percent", "decision", "partner_rerank", False),
    CrisisFieldSpec("interest_rate", "finance_condition_change", "percent", "decision", "partner_rerank"),
    CrisisFieldSpec("fee", "finance_condition_change", "VND", "decision", "partner_rerank"),
    CrisisFieldSpec("collateral", "finance_condition_change", "text", "decision", "partner_rerank"),
    CrisisFieldSpec("financing_requirements", "finance_condition_change", "text", "decision", "partner_rerank"),
    CrisisFieldSpec("province_count", "scope_change", "count", "finance", "scope_scale"),
    CrisisFieldSpec("quantity", "scope_change", "count", "finance", "scope_scale"),
    CrisisFieldSpec("provinces", "scope_change", "count", "finance", "scope_scale"),
    CrisisFieldSpec("orders", "scope_change", "count", "finance", "scope_scale"),
    CrisisFieldSpec("location_scope", "scope_change", "text", "finance", "scope_review"),
    CrisisFieldSpec("opportunity_description", "scope_change", "text", "finance", "scope_review"),
    CrisisFieldSpec("dossier_version", "evidence_change", "version", "finance", "evidence_refresh", False),
)

SPECS_BY_FIELD = {spec.field: spec for spec in CRISIS_FIELD_SPECS}


def field_rules(*, include_internal: bool = False) -> dict[str, tuple[str, str]]:
    """Expose the only field/change-type/unit combinations an API may accept."""

    return {
        spec.field: (spec.change_type, spec.unit)
        for spec in CRISIS_FIELD_SPECS
        if include_internal or spec.change_type != "evidence_change"
    }


def template_change_types() -> set[str]:
    """The five Founder-facing categories declared by the Team Pack template."""

    return {
        spec.change_type
        for spec in CRISIS_FIELD_SPECS
        if spec.change_type != "evidence_change"
    }
