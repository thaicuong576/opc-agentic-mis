from types import SimpleNamespace

import pytest

from opc_mis.contracts import CasePackage, DecisionRuleEvaluation
from opc_mis.decision_scoring import (
    RULE_SPECS,
    build_decision_policy,
    evaluate_decision_rule,
    evaluate_finance_rules,
    evaluate_risk_rules,
)


def _package(**updates) -> CasePackage:
    payload = dict(
        case_meta={"case_id": "CASE-001", "document_sent_to_partner": False},
        customer={"customer_id": "CUS-001"},
        contract={"contract_id": "CON-001", "gross_margin": 0.24},
        orders=[],
        bank_txn=[],
        cashflow_series=[{"month": "2026-01", "cash_reserve_minimum": 100}],
        credit_profiles=[],
        risk_rules=[],
        match_status="matched",
        readiness_status="decision_ready",
    )
    payload.update(updates)
    return CasePackage(**payload)


def _workspace() -> SimpleNamespace:
    return SimpleNamespace(
        facts=SimpleNamespace(reserve_threshold=100, penalty_terms={}),
        evidence_links=[],
    )


def _rule(rule_id: str, score: int, *, hard: bool = False) -> DecisionRuleEvaluation:
    spec = RULE_SPECS[rule_id]
    return DecisionRuleEvaluation(
        rule_id=rule_id,
        risk_type=spec["risk_type"],
        owner_agent=spec["owner_agent"],
        trigger_condition=spec["trigger_condition"],
        severity=spec["severity"],
        required_action=spec["required_action"],
        status="hit" if score <= 2 else "passed",
        raw_value=score,
        threshold=None,
        score=score,
        weight=spec["weight"],
        weighted_points=spec["weight"] * score / 5 * 100,
        rationale="fixture",
        hard_gate_triggered=hard,
    )


def test_agent_ownership_is_locked_to_the_seven_rule_model() -> None:
    finance = evaluate_finance_rules(
        _package(),
        {
            "periods": [{"period": "2026-01", "closing_cash": 90}],
            "peak_funding_gap": 420,
        },
        workspace=_workspace(),
    )
    risk = evaluate_risk_rules(_package(), workspace=_workspace())
    decision = evaluate_decision_rule(90)

    assert [item.rule_id for item in finance] == ["RR-002", "RR-003", "RR-005"]
    assert {item.owner_agent for item in finance} == {"Data & Finance Agent"}
    assert [item.rule_id for item in risk] == ["RR-001", "RR-004", "RR-007"]
    assert {item.owner_agent for item in risk} == {"Risk & Compliance Agent"}
    assert decision.rule_id == "RR-006"
    assert decision.owner_agent == "Decision & Partner Agent"


def test_weighted_score_matches_the_approved_example() -> None:
    scores = [2, 4, 4, 5, 4, 4, 3]
    policy = build_decision_policy([
        _rule(rule_id, score)
        for rule_id, score in zip(RULE_SPECS, scores, strict=True)
    ])

    assert policy.weighted_score == 72
    assert policy.recommendation == "accept_with_conditions"
    assert policy.disposition == "pending_founder_approval"


def test_rr001_hold_does_not_rewrite_the_weighted_business_recommendation() -> None:
    evaluations = [_rule(rule_id, 5) for rule_id in RULE_SPECS]
    evaluations[0] = _rule("RR-001", 1, hard=True)

    policy = build_decision_policy(evaluations)

    assert policy.weighted_score == 84
    assert policy.recommendation == "accept_with_conditions"
    assert policy.disposition == "hold"
    assert policy.founder_approval_required is True
    assert policy.hard_gate_rule_ids == ["RR-001"]
    condition = next(
        item for item in policy.option_evaluations
        if item.option == "accept_with_conditions"
    )
    assert condition.selected is True
    assert condition.eligible is True


def test_rr005_above_300m_requires_founder_without_rewriting_score_band() -> None:
    evaluations = [_rule(rule_id, 5) for rule_id in RULE_SPECS]
    evaluations[4] = _rule("RR-005", 2, hard=True)

    policy = build_decision_policy(evaluations)

    assert policy.weighted_score == 88
    assert policy.recommendation == "accept"
    assert policy.disposition == "pending_founder_approval"
    assert policy.founder_approval_required is True
    accept_option = next(item for item in policy.option_evaluations if item.option == "accept")
    assert accept_option.selected is True
    assert accept_option.eligible is True


def test_rr006_below_65_blocks_recommendation_even_when_other_rules_are_strong() -> None:
    evaluations = [_rule(rule_id, 5) for rule_id in RULE_SPECS]
    evaluations[5] = _rule("RR-006", 2, hard=True)

    policy = build_decision_policy(evaluations)

    assert policy.recommendation == "need_more_data"
    assert policy.disposition == "blocked"


def test_missing_rule_never_becomes_zero_or_passed() -> None:
    policy = build_decision_policy([
        _rule(rule_id, 5) for rule_id in list(RULE_SPECS)[:-1]
    ])

    assert policy.weighted_score is None
    assert policy.score_status == "provisional"
    assert policy.missing_rule_ids == ["RR-007"]
    assert policy.recommendation == "need_more_data"


def test_company_wide_transaction_does_not_become_case_rr001() -> None:
    package = _package(
        bank_txn=[{
            "txn_id": "TXN-GLOBAL",
            "counterparty_id": "OTHER",
            "transaction_risk_score": 99,
        }]
    )

    rr001 = evaluate_risk_rules(package, workspace=_workspace())[0]

    assert rr001.rule_id == "RR-001"
    assert rr001.status == "not_applicable"
    assert rr001.score == 5
    assert rr001.hard_gate_triggered is False


def test_pre_execution_delivery_rule_is_not_scored_as_zero_days() -> None:
    package = _package(orders=[
        {"order_id": "ORD-1", "status": "Pending approval"},
        {"order_id": "ORD-2", "status": "Planned"},
    ])

    rr007 = evaluate_risk_rules(package, workspace=_workspace())[-1]

    assert rr007.rule_id == "RR-007"
    assert rr007.status == "not_applicable"
    assert rr007.score == 5
    assert rr007.weighted_points == 10


def test_not_applicable_rule_keeps_its_explicit_neutral_score() -> None:
    evaluations = [_rule(rule_id, 5) for rule_id in RULE_SPECS]
    evaluations[-1] = evaluations[-1].model_copy(update={
        "status": "not_applicable",
        "raw_value": None,
        "score": 5,
        "weighted_points": 10,
    })

    policy = build_decision_policy(evaluations)

    assert policy.score_status == "complete"
    assert policy.assessed_weight == 1
    assert policy.weighted_score == 100


def test_explicit_transaction_hold_review_may_score_the_company_anomaly() -> None:
    package = _package(
        case_meta={
            "case_id": "CASE-TXN",
            "request_type": "contract_acceptance_review",
            "requested_action": "review_risk_hold",
            "document_sent_to_partner": False,
        },
        bank_txn=[
            {
                "txn_id": "TXN-006",
                "counterparty_id": "UNK-ECOM",
                "txn_status": "Suspicious",
                "transaction_risk_score": 88,
            },
            {
                "txn_id": "TXN-007",
                "counterparty_id": "UNK-ECOM",
                "txn_status": "Suspicious",
                "transaction_risk_score": 91,
            },
        ],
    )

    rr001 = evaluate_risk_rules(package, workspace=_workspace())[0]

    assert rr001.status == "hit"
    assert rr001.raw_value == 91
    assert rr001.score == 1
    assert rr001.hard_gate_triggered is True


@pytest.mark.parametrize(
    ("risk_score", "expected"),
    [(49, 5), (50, 4), (65, 3), (80, 2), (85, 1)],
)
def test_rr001_score_boundaries(risk_score: float, expected: int) -> None:
    package = _package(bank_txn=[{
        "counterparty_id": "CUS-001",
        "transaction_risk_score": risk_score,
    }])
    assert evaluate_risk_rules(package, workspace=_workspace())[0].score == expected


@pytest.mark.parametrize(
    ("closing_cash", "expected"),
    [(120, 5), (100, 4), (85, 3), (50, 2), (49, 1)],
)
def test_rr002_score_boundaries(closing_cash: float, expected: int) -> None:
    calculation = {
        "periods": [{"period": "2026-01", "closing_cash": closing_cash}],
        "peak_funding_gap": 0,
    }
    assert evaluate_finance_rules(_package(), calculation, workspace=_workspace())[0].score == expected


@pytest.mark.parametrize(
    ("margin", "expected"),
    [(0.35, 5), (0.28, 4), (0.24, 3), (0.20, 2), (0.19, 1)],
)
def test_rr003_score_boundaries(margin: float, expected: int) -> None:
    package = _package(contract={"contract_id": "CON-001", "gross_margin": margin})
    calculation = {"periods": [{"period": "2026-01", "closing_cash": 120}], "peak_funding_gap": 0}
    assert evaluate_finance_rules(package, calculation, workspace=_workspace())[1].score == expected


def test_rr003_uses_confirmed_revision_schedule_not_stale_contract_margin() -> None:
    package = _package(contract={"contract_id": "CON-001", "gross_margin": 0.24})
    workspace = SimpleNamespace(
        facts=SimpleNamespace(
            reserve_threshold=100,
            penalty_terms={},
            payment_schedule=[SimpleNamespace(amount=3_100_000_000)],
            delivery_cost_schedule=[SimpleNamespace(amount=2_709_400_000)],
        ),
        evidence_links=[],
    )
    calculation = {"periods": [{"period": "2026-01", "closing_cash": 120}], "peak_funding_gap": 0}

    rr003 = evaluate_finance_rules(package, calculation, workspace=workspace)[1]

    assert rr003.raw_value == pytest.approx(0.126)
    assert rr003.score == 1
    assert "phạm vi đã có lịch" in rr003.rationale


@pytest.mark.parametrize(
    ("approved", "masked", "expected"),
    [(True, True, 4), (False, True, 3), (True, False, 2), (False, False, 1)],
)
def test_rr004_release_state_bands(approved: bool, masked: bool, expected: int) -> None:
    package = _package(case_meta={
        "case_id": "CASE-001",
        "document_sent_to_partner": True,
        "document_release_approved": approved,
        "document_release_masked": masked,
    })
    assert evaluate_risk_rules(package, workspace=_workspace())[1].score == expected


def test_rr004_no_release_is_the_score_five_state() -> None:
    rr004 = evaluate_risk_rules(_package(), workspace=_workspace())[1]
    assert rr004.status == "passed"
    assert rr004.score == 5


def test_baseline_non_events_keep_the_full_scorecard() -> None:
    evaluations = [
        _rule("RR-002", 1),
        _rule("RR-003", 3),
        _rule("RR-005", 2, hard=True),
        _rule("RR-006", 3),
        _rule("RR-001", 5).model_copy(update={"status": "not_applicable"}),
        _rule("RR-004", 5),
        _rule("RR-007", 5).model_copy(update={"status": "not_applicable"}),
    ]

    policy = build_decision_policy(evaluations)

    assert policy.assessed_weight == 1
    assert policy.weighted_score == 66
    assert policy.score_status == "complete"
    assert policy.missing_rule_ids == []
    assert policy.recommendation == "accept_with_conditions"
    assert policy.disposition == "pending_founder_approval"


@pytest.mark.parametrize(
    ("requested_amount", "expected"),
    [
        (100_000_000, 5),
        (200_000_000, 4),
        (300_000_000, 3),
        (800_000_000, 2),
        (801_000_000, 1),
    ],
)
def test_rr005_score_boundaries(requested_amount: float, expected: int) -> None:
    calculation = {
        "periods": [{"period": "2026-01", "closing_cash": 120}],
        "peak_funding_gap": 999_000_000,
        "confirmed_requested_amount": requested_amount,
    }
    assert evaluate_finance_rules(_package(), calculation, workspace=_workspace())[2].score == expected


def test_provisional_contract_model_still_scores_rules_from_authoritative_team_pack_sources() -> None:
    calculation = {
        "calculation_status": "provisional",
        "periods": [{"period": "2026-08", "closing_cash": -876_000_000}],
        "peak_funding_gap": 1_426_000_000,
        "schedule_coverage_ratio": 3_100_000_000 / 4_200_000_000,
        "unscheduled_contract_value": 1_100_000_000,
    }
    package = _package(
        customer={"customer_id": "CUS-005"},
        contract={"contract_id": "CON-004", "gross_margin": 0.24},
        cashflow_series=[
            {
                "month": "2026-06",
                "projected_closing_cash": -160_000_000,
                "cash_reserve_minimum": 550_000_000,
            },
            {
                "month": "2026-07",
                "projected_closing_cash": -130_000_000,
                "cash_reserve_minimum": 550_000_000,
            },
        ],
        credit_profiles=[{
            "credit_case_id": "CR-002",
            "request_type": "Performance bond",
            "requested_amount": 420_000_000,
            "collateral_or_basis": "Contract CON-004",
        }],
    )
    workspace = SimpleNamespace(
        facts=SimpleNamespace(reserve_threshold=550_000_000, penalty_terms={}),
        evidence_links=[],
    )

    evaluations = evaluate_finance_rules(
        package,
        calculation,
        workspace=workspace,
    )

    assert evaluations[0].rule_id == "RR-002"
    assert evaluations[0].raw_value == -160_000_000
    assert evaluations[0].score == 1
    assert evaluations[0].evidence_refs == ["09_CASHFLOW:2026-06", "09_CASHFLOW:2026-07"]
    assert evaluations[1].rule_id == "RR-003"
    assert evaluations[1].score == 3
    assert evaluations[2].rule_id == "RR-005"
    assert evaluations[2].raw_value == 420_000_000
    assert evaluations[2].score == 2
    assert evaluations[2].evidence_refs == ["10_CREDIT_PROFILE:CR-002"]


def test_rr005_never_uses_peak_funding_gap_as_requested_amount() -> None:
    calculation = {
        "calculation_status": "complete",
        "periods": [{"period": "2026-01", "closing_cash": 120}],
        "peak_funding_gap": 900_000_000,
    }

    rr005 = evaluate_finance_rules(_package(), calculation, workspace=_workspace())[2]

    assert rr005.status == "not_evaluable"
    assert rr005.raw_value is None
    assert rr005.score is None


def test_rr005_uses_a_stable_calculator_scenario_range_as_the_decision_amount() -> None:
    calculation = {
        "calculation_status": "provisional",
        "periods": [{"period": "2026-06", "closing_cash": -160_000_000}],
        "peak_funding_gap": 710_000_000,
        "scenarios": [
            {"scenario_id": "baseline_as_reported", "peak_funding_gap": 710_000_000},
            {"scenario_id": "baseline_plus_known_orders", "peak_funding_gap": 705_000_000},
        ],
    }

    rr005 = evaluate_finance_rules(
        _package(),
        calculation,
        workspace=_workspace(),
        evidence_refs=["09_CASHFLOW:2026-06"],
    )[2]

    assert rr005.status == "hit"
    assert rr005.raw_value == 710_000_000
    assert rr005.score == 2
    assert rr005.hard_gate_triggered is True
    assert rr005.evidence_refs == ["09_CASHFLOW:2026-06"]
    assert "705,000,000–710,000,000" in rr005.rationale
    assert "tạm tính nhưng ổn định" in rr005.rationale


def test_rr005_keeps_an_ambiguous_scenario_range_not_evaluable() -> None:
    calculation = {
        "calculation_status": "provisional",
        "periods": [{"period": "2026-06", "closing_cash": -160_000_000}],
        "peak_funding_gap": 850_000_000,
        "scenarios": [
            {"scenario_id": "low", "peak_funding_gap": 250_000_000},
            {"scenario_id": "high", "peak_funding_gap": 850_000_000},
        ],
    }

    rr005 = evaluate_finance_rules(
        _package(),
        calculation,
        workspace=_workspace(),
        evidence_refs=["09_CASHFLOW:2026-06"],
    )[2]

    assert rr005.status == "not_evaluable"
    assert rr005.raw_value is None
    assert rr005.score is None
    assert "250,000,000–850,000,000" in rr005.rationale
    assert "không cùng một mức điểm" in rr005.rationale


def test_rr005_does_not_treat_a_company_credit_candidate_as_the_case_decision_amount() -> None:
    package = _package(credit_profiles=[{
        "credit_case_id": "CR-001",
        "request_type": "Working capital line",
        "requested_amount": 950_000_000,
    }])
    calculation = {
        "calculation_status": "complete",
        "periods": [{"period": "2026-01", "closing_cash": 120}],
        "peak_funding_gap": 200_000_000,
        "recommended_financing_amount": 200_000_000,
    }

    rr005 = evaluate_finance_rules(package, calculation, workspace=_workspace())[2]

    assert rr005.raw_value == 200_000_000
    assert rr005.score == 4


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [(0.90, 5), (0.80, 4), (0.65, 3), (0.50, 2), (0.49, 1)],
)
def test_rr006_score_boundaries(confidence: float, expected: int) -> None:
    assert evaluate_decision_rule(confidence).score == expected


@pytest.mark.parametrize(
    ("delay_days", "expected"),
    [(0, 5), (1, 4), (4, 3), (8, 2), (15, 1)],
)
def test_rr007_score_boundaries(delay_days: float, expected: int) -> None:
    package = _package(orders=[{"delivery_delay_days": delay_days}])
    assert evaluate_risk_rules(package, workspace=_workspace())[2].score == expected
