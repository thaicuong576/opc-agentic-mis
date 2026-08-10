from __future__ import annotations

import pytest

from opc_mis.case_revisions import FactChange
from opc_mis.crisis_workspace import apply_crisis_changes
from opc_mis.finance_tools import calculate_project_cashflow
from opc_mis.risk_tools import evaluate_delivery_capacity
from opc_mis.workspace import CaseFacts, CaseWorkspace, ScheduleLine, TeamPackContext


def _workspace() -> CaseWorkspace:
    return CaseWorkspace(
        case_id="CASE-001",
        version=1,
        facts=CaseFacts(
            contract_value=1_200_000_000,
            opening_cash=300_000_000,
            reserve_threshold=500_000_000,
            payment_schedule=[
                ScheduleLine(period="2026-08", amount=600_000_000),
                ScheduleLine(period="2026-09", amount=600_000_000),
            ],
            delivery_cost_schedule=[
                ScheduleLine(period="2026-08", amount=400_000_000),
                ScheduleLine(period="2026-09", amount=400_000_000),
            ],
        ),
        team_pack_context=TeamPackContext(
            source_workbook="Team Pack",
            cashflow_series=[
                {"month": "2026-08", "expected_cash_in": 0, "expected_cash_out": 0},
                {"month": "2026-09", "expected_cash_in": 0, "expected_cash_out": 0},
                {"month": "2026-10", "expected_cash_in": 0, "expected_cash_out": 0},
            ],
        ),
    )


def test_payment_terms_shift_revenue_schedule_and_change_cashflow() -> None:
    parent = _workspace()
    before = calculate_project_cashflow(parent.facts, parent.team_pack_context)

    revised = apply_crisis_changes(
        parent,
        [
            FactChange(
                change_type="payment_change",
                field="payment_terms",
                before="Net 30",
                after="Net 60",
                unit="text",
                    source_refs=[
                        "CRISIS-001",
                        "FOUNDER-CONFIRMED:payment_scope:all",
                    ],
            )
        ],
        revision_number=2,
    )
    after = calculate_project_cashflow(revised.facts, revised.team_pack_context)

    assert [line.period for line in revised.facts.payment_schedule] == [
        "2026-09",
        "2026-10",
    ]
    assert revised.facts.delivery_cost_schedule == parent.facts.delivery_cost_schedule
    assert after.peak_funding_gap > before.peak_funding_gap
    assert parent.version == 1
    assert revised.version == 2
    assert any(link.evidence_ref == "CRISIS-001" for link in revised.evidence_links)


def test_cost_change_scales_only_delivery_cost_schedule() -> None:
    revised = apply_crisis_changes(
        _workspace(),
        [
            FactChange(
                change_type="cost_change",
                field="estimated_cost",
                before=800_000_000,
                after=1_000_000_000,
                unit="VND",
                source_refs=["CRISIS-002"],
            )
        ],
        revision_number=2,
    )

    assert sum(line.amount for line in revised.facts.delivery_cost_schedule) == 1_000_000_000
    assert sum(line.amount for line in revised.facts.payment_schedule) == 1_200_000_000


def test_numeric_scope_change_requires_capacity_review_without_inventing_commercial_values() -> None:
    revised = apply_crisis_changes(
        _workspace(),
        [
            FactChange(
                change_type="scope_change",
                field="orders",
                before=2,
                after=3,
                unit="count",
                source_refs=["CRISIS-003"],
            )
        ],
        revision_number=2,
    )

    assert sum(line.amount for line in revised.facts.payment_schedule) == 1_200_000_000
    assert sum(line.amount for line in revised.facts.delivery_cost_schedule) == 800_000_000
    assert revised.facts.contract_value == 1_200_000_000
    assert revised.facts.capacity_drivers["scope_change_requires_review"] is True
    capacity = evaluate_delivery_capacity(revised.facts, revised.team_pack_context)
    assert capacity.status == "not_evaluable"
    assert capacity.rule_codes == ["SCOPE_CHANGE_REVIEW"]


def test_team_pack_payment_delay_days_shifts_cash_in_by_one_month() -> None:
    revised = apply_crisis_changes(
        _workspace(),
        [
            FactChange(
                change_type="payment_change",
                field="payment_delay_days",
                before=0,
                after=30,
                unit="days",
                source_refs=[
                    "CRISIS-PAYMENT-DELAY-001",
                    "FOUNDER-CONFIRMED:payment_scope:all",
                ],
            )
        ],
        revision_number=2,
    )

    assert [line.period for line in revised.facts.payment_schedule] == [
        "2026-09",
        "2026-10",
    ]


def test_payment_delay_updates_the_reconciled_cashflow_baseline() -> None:
    parent = _workspace()
    parent.team_pack_context = TeamPackContext(
        source_workbook="Team Pack",
        cashflow_baseline_scope="includes_reconciled_orders",
        reconciled_payment_periods=["2026-08", "2026-09"],
        reconciled_scheduled_value=1_200_000_000,
        cashflow_series=[
            {"month": "2026-08", "expected_cash_in": 600_000_000, "expected_cash_out": 0, "cash_reserve_minimum": 500_000_000, "projected_closing_cash": 100_000_000},
            {"month": "2026-09", "expected_cash_in": 600_000_000, "expected_cash_out": 0, "cash_reserve_minimum": 500_000_000, "projected_closing_cash": 200_000_000},
            {"month": "2026-10", "expected_cash_in": 0, "expected_cash_out": 0, "cash_reserve_minimum": 500_000_000, "projected_closing_cash": 300_000_000},
        ],
    )

    revised = apply_crisis_changes(
        parent,
        [FactChange(
            change_type="payment_change",
            field="payment_delay_days",
            before=0,
            after=30,
            unit="days",
            source_refs=[
                "FOUNDER-CONFIRMED:payment_delay_days",
                "FOUNDER-CONFIRMED:payment_scope:2026-08",
            ],
        )],
        revision_number=2,
    )

    assert revised.team_pack_context.cashflow_series[0]["expected_cash_in"] == 0
    assert revised.team_pack_context.cashflow_series[0]["projected_closing_cash"] == -500_000_000
    assert revised.team_pack_context.cashflow_series[1]["expected_cash_in"] == 1_200_000_000


def test_team_pack_cost_delta_adds_to_parent_delivery_cost() -> None:
    revised = apply_crisis_changes(
        _workspace(),
        [
            FactChange(
                change_type="cost_change",
                field="cost_change_vnd",
                before=0,
                after=250_000_000,
                unit="VND",
                source_refs=["CRISIS-COST-DELTA-001"],
            )
        ],
        revision_number=2,
    )

    assert sum(line.amount for line in revised.facts.delivery_cost_schedule) == 1_050_000_000


def test_cost_change_updates_reconciled_cashflow_snapshot() -> None:
    parent = _workspace()
    parent.team_pack_context = TeamPackContext(
        source_workbook="Team Pack",
        cashflow_baseline_scope="includes_reconciled_orders",
        cashflow_series=[
            {"month": "2026-08", "expected_cash_out": 400_000_000, "projected_closing_cash": 100_000_000},
            {"month": "2026-09", "expected_cash_out": 400_000_000, "projected_closing_cash": 200_000_000},
        ],
    )
    revised = apply_crisis_changes(
        parent,
        [FactChange(
            change_type="cost_change",
            field="cost_change_percent",
            before=0,
            after=15,
            unit="percent",
            source_refs=["FOUNDER-CONFIRMED:cost_change_percent"],
        )],
        revision_number=2,
    )

    assert revised.team_pack_context.cashflow_series[0]["expected_cash_out"] == pytest.approx(460_000_000)
    assert revised.team_pack_context.cashflow_series[0]["projected_closing_cash"] == pytest.approx(40_000_000)
    assert revised.team_pack_context.cashflow_series[1]["projected_closing_cash"] == pytest.approx(80_000_000)
