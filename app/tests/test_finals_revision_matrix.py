from __future__ import annotations

import pytest

from opc_mis.case_revisions import FactChange, route_impact


@pytest.mark.parametrize(
    ("change", "earliest", "stages"),
    [
        (
            FactChange(
                change_type="deadline_change",
                field="expected_start_date",
                before="2026-08-01",
                after="2026-08-15",
                unit="date",
                source_refs=["CRISIS-DEADLINE-001"],
            ),
            "risk",
            ["risk", "decision"],
        ),
        (
            FactChange(
                change_type="cost_change",
                field="estimated_cost",
                before=900_000_000,
                after=1_050_000_000,
                unit="VND",
                source_refs=["CRISIS-COST-001"],
            ),
            "finance",
            ["finance", "risk", "decision"],
        ),
        (
            FactChange(
                change_type="payment_change",
                field="payment_terms",
                before="Net 30",
                after="Net 60",
                unit="text",
                source_refs=["CRISIS-PAYMENT-001"],
            ),
            "finance",
            ["finance", "risk", "decision"],
        ),
        (
            FactChange(
                change_type="finance_condition_change",
                field="interest_rate",
                before=8.2,
                after=9.1,
                unit="percent",
                source_refs=["CRISIS-FINANCE-CONDITION-001"],
            ),
            "decision",
            ["decision"],
        ),
        (
            FactChange(
                change_type="scope_change",
                field="orders",
                before=2,
                after=3,
                unit="count",
                source_refs=["CRISIS-SCOPE-001"],
            ),
            "finance",
            ["finance", "risk", "decision"],
        ),
    ],
)
def test_every_crisis_type_has_a_deterministic_selective_route(
    change: FactChange,
    earliest: str,
    stages: list[str],
) -> None:
    plan = route_impact([change])

    assert plan.earliest_stage == earliest
    assert plan.stages_to_run == stages
    assert plan.change_types == [change.change_type]


def test_two_changes_start_at_the_earliest_affected_agent() -> None:
    plan = route_impact(
        [
            FactChange(
                change_type="deadline_change",
                field="expected_start_date",
                before="2026-08-01",
                after="2026-08-15",
                unit="date",
                source_refs=["CRISIS-DEADLINE-001"],
            ),
            FactChange(
                change_type="finance_condition_change",
                field="interest_rate",
                before=8.2,
                after=9.1,
                unit="percent",
                source_refs=["CRISIS-FINANCE-CONDITION-001"],
            ),
        ]
    )

    assert plan.earliest_stage == "risk"
    assert plan.stages_to_run == ["risk", "decision"]
