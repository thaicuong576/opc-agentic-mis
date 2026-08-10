import pytest

from opc_mis.finance_tools import MissingCriticalDriver, calculate_project_cashflow
from opc_mis.workspace import CaseFacts, TeamPackContext


def test_cashflow_calculator_returns_peak_gap_and_lowest_cash_period():
    facts = CaseFacts(
        contract_value=900_000_000,
        opening_cash=300_000_000,
        reserve_threshold=300_000_000,
        payment_schedule=[{"period": "2026-11", "amount": 900_000_000}],
        delivery_cost_schedule=[{"period": "2026-10", "amount": 420_000_000}],
    )

    result = calculate_project_cashflow(facts, TeamPackContext(source_workbook="TeamPack.xlsx"))

    assert result.peak_funding_gap == 420_000_000
    assert result.lowest_cash_period == "2026-10"
    assert result.periods[0].closing_cash == -120_000_000


def test_cashflow_calculator_never_defaults_absent_opening_cash_to_zero():
    facts = CaseFacts(
        contract_value=900_000_000,
        reserve_threshold=300_000_000,
        payment_schedule=[{"period": "2026-11", "amount": 900_000_000}],
        delivery_cost_schedule=[{"period": "2026-10", "amount": 420_000_000}],
    )

    with pytest.raises(MissingCriticalDriver, match="opening_cash"):
        calculate_project_cashflow(facts, TeamPackContext(source_workbook="TeamPack.xlsx"))


def test_an_phu_cashflow_uses_named_team_pack_scenarios_without_compounding_monthly_snapshots():
    """Catches the bug that turned Team Pack's -155m August snapshot into -1.168bn."""

    facts = CaseFacts(
        contract_value=720_000_000,
        opening_cash=22_000_000,
        reserve_threshold=550_000_000,
        payment_schedule=[
            {"period": "2026-05", "amount": 45_000_000},
            {"period": "2026-06", "amount": 45_000_000},
            {"period": "2026-07", "amount": 45_000_000},
        ],
        delivery_cost_schedule=[
            {"period": "2026-05", "amount": 14_000_000},
            {"period": "2026-06", "amount": 14_500_000},
            {"period": "2026-07", "amount": 14_500_000},
        ],
    )
    context = TeamPackContext(
        source_workbook="TeamPack.xlsx",
        cashflow_series=[
            {
                "month": "2026-06",
                "expected_cash_in": 428_000_000,
                "expected_cash_out": 610_000_000,
                "cash_reserve_minimum": 550_000_000,
                "projected_closing_cash": -160_000_000,
            },
            {
                "month": "2026-07",
                "expected_cash_in": 390_000_000,
                "expected_cash_out": 1_030_000_000,
                "cash_reserve_minimum": 550_000_000,
                "projected_closing_cash": -130_000_000,
            },
            {
                "month": "2026-08",
                "expected_cash_in": 260_000_000,
                "expected_cash_out": 720_000_000,
                "cash_reserve_minimum": 550_000_000,
                "projected_closing_cash": -155_000_000,
            },
            {
                "month": "2026-09",
                "expected_cash_in": 1_600_000_000,
                "expected_cash_out": 880_000_000,
                "cash_reserve_minimum": 550_000_000,
                "projected_closing_cash": 350_000_000,
            },
            {
                "month": "2026-10",
                "expected_cash_in": 800_000_000,
                "expected_cash_out": 640_000_000,
                "cash_reserve_minimum": 550_000_000,
                "projected_closing_cash": 150_000_000,
            },
            {
                "month": "2026-11",
                "expected_cash_in": 1_500_000_000,
                "expected_cash_out": 1_200_000_000,
                "cash_reserve_minimum": 550_000_000,
                "projected_closing_cash": 300_000_000,
            },
        ],
    )

    result = calculate_project_cashflow(facts, context)
    scenarios = {scenario.scenario_id: scenario for scenario in result.scenarios}

    assert result.scenario_policy_version == "finance-scenarios-v1"
    assert result.calculation_status == "provisional"
    assert result.conclusion_stability == "stable"
    assert result.schedule_coverage_ratio == pytest.approx(0.1875)
    assert result.unscheduled_contract_value == 585_000_000
    assert scenarios["baseline_as_reported"].peak_funding_gap == 710_000_000
    assert scenarios["baseline_plus_known_orders"].peak_funding_gap == 705_000_000
    assert result.peak_funding_gap == 710_000_000
    assert result.lowest_cash_period == "2026-06"
    assert -1_168_000_000 not in {
        period.closing_cash
        for scenario in result.scenarios
        for period in scenario.periods
    }


def test_reconciled_cashflow_does_not_add_known_orders_twice() -> None:
    facts = CaseFacts(
        contract_value=4_200_000_000,
        opening_cash=22_000_000,
        reserve_threshold=550_000_000,
        payment_schedule=[
            {"period": "2026-09", "amount": 1_600_000_000},
            {"period": "2026-11", "amount": 1_500_000_000},
        ],
        delivery_cost_schedule=[
            {"period": "2026-09", "amount": 400_000_000},
            {"period": "2026-11", "amount": 350_000_000},
        ],
    )
    context = TeamPackContext(
        source_workbook="TeamPack.xlsx",
        cashflow_baseline_scope="includes_reconciled_orders",
        reconciled_payment_periods=["2026-09", "2026-11"],
        reconciled_scheduled_value=3_100_000_000,
        cashflow_series=[
            {"month": "2026-06", "expected_cash_in": 428_000_000, "expected_cash_out": 610_000_000, "cash_reserve_minimum": 550_000_000, "projected_closing_cash": -160_000_000},
            {"month": "2026-07", "expected_cash_in": 390_000_000, "expected_cash_out": 1_030_000_000, "cash_reserve_minimum": 550_000_000, "projected_closing_cash": -130_000_000},
            {"month": "2026-08", "expected_cash_in": 260_000_000, "expected_cash_out": 720_000_000, "cash_reserve_minimum": 550_000_000, "projected_closing_cash": -155_000_000},
            {"month": "2026-09", "expected_cash_in": 1_600_000_000, "expected_cash_out": 880_000_000, "cash_reserve_minimum": 550_000_000, "projected_closing_cash": 350_000_000},
            {"month": "2026-10", "expected_cash_in": 800_000_000, "expected_cash_out": 640_000_000, "cash_reserve_minimum": 550_000_000, "projected_closing_cash": 150_000_000},
            {"month": "2026-11", "expected_cash_in": 1_500_000_000, "expected_cash_out": 1_200_000_000, "cash_reserve_minimum": 550_000_000, "projected_closing_cash": 300_000_000},
        ],
    )

    result = calculate_project_cashflow(facts, context)

    assert len(result.scenarios) == 1
    assert result.peak_funding_gap == 710_000_000
    assert result.lowest_cash_period == "2026-06"
    assert result.reconciled_scheduled_value == 3_100_000_000
    assert result.periods[0].expected_cash_in == 428_000_000
    assert result.periods[0].expected_cash_out == 610_000_000
    assert result.periods[0].closing_cash_basis == "team_pack_monthly_snapshot"
    assert any(item["code"] == "MONTHLY_CLOSING_CASH_SNAPSHOTS" for item in result.issues)
