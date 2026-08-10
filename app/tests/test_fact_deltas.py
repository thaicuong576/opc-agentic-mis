from __future__ import annotations

import pytest

from opc_mis.case_revisions import FactChange
from opc_mis.crisis_registry import SPECS_BY_FIELD, template_change_types
from opc_mis.fact_deltas import (
    apply_fact_changes,
    detect_revision_candidate,
    facts_for_revision_input,
    snapshot_from_confirmed_intake,
    validate_candidate,
)


def test_snapshot_uses_only_supported_confirmed_fields() -> None:
    snapshot = snapshot_from_confirmed_intake(
        {
            "case_id": "CASE-001",
            "customer_id": "CUS-SECRET",
            "expected_start_date": "2026-08-01",
            "payment_terms": "Net 30",
            "location_scope": "Ho Chi Minh City",
            "operator_note": "Do not persist this free-text note as a crisis fact.",
        },
        {
            "estimated_cost": 900_000_000,
            "interest_rate": 8.2,
            "unknown_model_guess": 123,
        },
    )

    assert snapshot == {
        "expected_start_date": "2026-08-01",
        "payment_terms": "Net 30",
        "location_scope": "Ho Chi Minh City",
        "estimated_cost": 900_000_000,
        "interest_rate": 8.2,
    }


@pytest.mark.parametrize(
    ("field", "before", "after", "change_type"),
    [
        ("expected_start_date", "2026-08-01", "2026-08-15", "deadline_change"),
        ("estimated_cost", 900_000_000, 1_050_000_000, "cost_change"),
        ("payment_terms", "Net 30", "Net 60", "payment_change"),
        ("interest_rate", 8.2, 9.1, "finance_condition_change"),
        ("location_scope", "HCMC", "HCMC + Da Nang", "scope_change"),
    ],
)
def test_detect_revision_candidate_maps_supported_fact_changes(
    field: str,
    before: object,
    after: object,
    change_type: str,
) -> None:
    candidate = detect_revision_candidate(
        case_id="CASE-001",
        parent_revision_id="REV-001",
        source="new_document",
        before_facts={field: before},
        after_facts={field: after},
        evidence_map={field: ["EVD-NEW-001"]},
    )

    assert candidate.changes[0].change_type == change_type
    assert candidate.changes[0].before == before
    assert candidate.changes[0].after == after
    assert candidate.changes[0].source_refs == ["EVD-NEW-001"]


def test_validation_rejects_stale_before_value_or_unsupported_field() -> None:
    stale = FactChange(
        change_type="payment_change",
        field="payment_terms",
        before="Net 15",
        after="Net 60",
        unit="text",
        source_refs=["CRISIS-001"],
    )
    with pytest.raises(ValueError, match="current revision"):
        validate_candidate([stale], {"payment_terms": "Net 30"})

    unsupported = FactChange(
        change_type="scope_change",
        field="founder_private_note",
        before="A",
        after="B",
        unit="text",
        source_refs=["CRISIS-001"],
    )
    with pytest.raises(ValueError, match="Unsupported"):
        validate_candidate([unsupported], {"founder_private_note": "A"})


def test_apply_fact_changes_returns_new_snapshot_without_mutating_parent() -> None:
    parent = {"payment_terms": "Net 30", "estimated_cost": 900_000_000}
    changes = [
        FactChange(
            change_type="payment_change",
            field="payment_terms",
            before="Net 30",
            after="Net 60",
            unit="text",
            source_refs=["CRISIS-001"],
        )
    ]

    updated = apply_fact_changes(parent, changes)

    assert parent["payment_terms"] == "Net 30"
    assert updated["payment_terms"] == "Net 60"
    assert updated["estimated_cost"] == 900_000_000


def test_validation_accepts_many_unique_supported_changes() -> None:
    current = {
        "payment_terms": "Net 30",
        "estimated_cost": 900_000_000,
        "province_count": 10,
    }
    changes = [
        FactChange(
            change_type="payment_change",
            field="payment_terms",
            before="Net 30",
            after="Net 60",
            unit="text",
            source_refs=["FOUNDER-CONFIRMED:payment_terms"],
        ),
        FactChange(
            change_type="cost_change",
            field="estimated_cost",
            before=900_000_000,
            after=1_050_000_000,
            unit="VND",
            source_refs=["FOUNDER-CONFIRMED:estimated_cost"],
        ),
        FactChange(
            change_type="scope_change",
            field="province_count",
            before=10,
            after=20,
            unit="count",
            source_refs=["FOUNDER-CONFIRMED:province_count"],
        ),
    ]

    assert validate_candidate(changes, current) == changes


def test_crisis_template_delta_fields_have_explicit_neutral_baselines() -> None:
    facts = facts_for_revision_input({"payment_terms": "Net 30"})

    assert facts["deadline_change_days"] == 0
    assert facts["cost_change_vnd"] == 0
    assert facts["cost_change_percent"] == 0
    assert facts["payment_delay_days"] == 0
    assert facts["collateral_ratio_delta"] == 0
    assert facts["payment_terms"] == "Net 30"

    change = FactChange(
        change_type="payment_change",
        field="payment_delay_days",
        before=0,
        after=30,
        unit="days",
        source_refs=["FOUNDER-CONFIRMED:payment_delay_days"],
    )
    updated = apply_fact_changes({"payment_terms": "Net 30"}, [change])

    assert updated["payment_delay_days"] == 30


@pytest.mark.parametrize(
    ("field", "before", "after", "expected_after"),
    [
        # The five Founder-facing categories in sheet 17_CRISIS_CARD_TEMPLATE.
        ("deadline_change_days", 0, "10 ngày", 10),
        ("cost_change_vnd", 0, "420 triệu VND", 420_000_000),
        ("payment_delay_days", 0, "61 ngày", 61),
        ("collateral_ratio_delta", 0, "5%", 5),
        ("province_count", 20, "24", 24),
    ],
)
def test_crisis_template_values_are_canonicalized_before_persistence(
    field: str,
    before: object,
    after: object,
    expected_after: object,
) -> None:
    spec = SPECS_BY_FIELD[field]
    change = FactChange(
        change_type=spec.change_type,
        field=field,
        before=before,
        after=after,
        unit=spec.unit,
        source_refs=[f"FOUNDER-CONFIRMED:{field}"],
    )

    normalized = validate_candidate([change], {field: before})

    assert normalized[0].after == expected_after


def test_date_input_is_canonicalized_and_missing_date_baseline_is_rejected() -> None:
    dated = FactChange(
        change_type="deadline_change",
        field="delivery_deadline",
        before="01/08/2026",
        after="10/2026",
        unit="date",
        source_refs=["FOUNDER-CONFIRMED:delivery_deadline"],
    )
    normalized = validate_candidate([dated], {"delivery_deadline": "2026-08-01"})
    assert normalized[0].before == "2026-08-01"
    assert normalized[0].after == "2026-10-01"

    missing_baseline = FactChange(
        change_type="payment_change",
        field="payment_due_date",
        before=None,
        after="10/2026",
        unit="date",
        source_refs=["FOUNDER-CONFIRMED:payment_due_date"],
    )
    with pytest.raises(ValueError, match="needs a verified baseline"):
        validate_candidate([missing_baseline], {})


def test_registry_covers_exactly_the_five_team_pack_crisis_categories() -> None:
    assert template_change_types() == {
        "deadline_change",
        "cost_change",
        "payment_change",
        "finance_condition_change",
        "scope_change",
    }


def test_registry_is_the_single_route_contract_for_every_crisis_field() -> None:
    for field, spec in SPECS_BY_FIELD.items():
        before = 0 if spec.unit in {"VND", "percent", "days", "count"} else "before"
        after = 1 if spec.unit in {"VND", "percent", "days", "count"} else "after"
        if spec.unit == "date":
            before, after = "2026-08-01", "2026-08-02"
        change = FactChange(
            change_type=spec.change_type,
            field=field,
            before=before,
            after=after,
            unit=spec.unit,
            source_refs=["CRISIS-CARD-001"],
        )
        from opc_mis.case_revisions import route_impact

        plan = route_impact([change])
        assert plan.earliest_stage == spec.earliest_stage
