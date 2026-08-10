from opc_mis.finance_tools import calculate_project_cashflow
from opc_mis.risk_tools import evaluate_contract_exposure, evaluate_delivery_capacity
from opc_mis.workspace import CaseFacts, TeamPackContext


def test_delivery_capacity_reports_deterministic_shortfall_rule():
    facts = CaseFacts(capacity_drivers={"available_contractors": 3, "required_contractors": 5})

    result = evaluate_delivery_capacity(facts, TeamPackContext(source_workbook="TeamPack.xlsx"))

    assert result.rule_codes == ["CAPACITY_SHORTFALL"]
    assert result.shortfall == 2


def test_contract_exposure_reports_reserve_and_penalty_rules():
    facts = CaseFacts(
        contract_value=900_000_000,
        opening_cash=300_000_000,
        reserve_threshold=300_000_000,
        payment_schedule=[{"period": "2026-11", "amount": 900_000_000}],
        delivery_cost_schedule=[{"period": "2026-10", "amount": 420_000_000}],
        penalty_terms={"planned_delay_days": 8, "rate": 0.015, "threshold_days": 7},
    )
    finance = calculate_project_cashflow(facts, TeamPackContext(source_workbook="TeamPack.xlsx"))

    result = evaluate_contract_exposure(facts, finance)

    assert result.rule_codes == ["CASH_RESERVE_BREACH", "LATE_DELIVERY_PENALTY"]
    assert result.penalty_exposure == 13_500_000


def test_unknown_capacity_and_delay_are_not_reported_as_zero_risk():
    facts = CaseFacts(
        contract_value=900_000_000,
        opening_cash=300_000_000,
        reserve_threshold=300_000_000,
        payment_schedule=[{"period": "2026-11", "amount": 900_000_000}],
        delivery_cost_schedule=[{"period": "2026-10", "amount": 420_000_000}],
    )
    finance = calculate_project_cashflow(facts, TeamPackContext(source_workbook="TeamPack.xlsx"))

    capacity = evaluate_delivery_capacity(facts, TeamPackContext(source_workbook="TeamPack.xlsx"))
    exposure = evaluate_contract_exposure(facts, finance)

    assert capacity.status == "not_evaluable"
    assert capacity.shortfall == 0
    assert exposure.penalty_status == "not_evaluable"
    assert exposure.penalty_exposure == 0
