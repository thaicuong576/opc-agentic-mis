from __future__ import annotations

from opc_mis.contracts import (
    CitationRef,
    DecisionBrief,
    DecisionCashflowPoint,
    DecisionClaim,
    DecisionDashboardView,
    DecisionPrimaryVisual,
    DecisionReport,
    DecisionRuleEvaluation,
    DecisionSection,
)
from opc_mis.decision_comparison import compare_decision_reports
from opc_mis.decision_scoring import RULE_SPECS, build_decision_policy


def _policy(scores: list[int]):
    evaluations = []
    for (rule_id, spec), score in zip(RULE_SPECS.items(), scores, strict=True):
        evaluations.append(DecisionRuleEvaluation(
            rule_id=rule_id,
            risk_type=spec["risk_type"],
            owner_agent=spec["owner_agent"],
            trigger_condition=spec["trigger_condition"],
            severity=spec["severity"],
            required_action=spec["required_action"],
            status="hit" if score <= 2 else "passed",
            score=score,
            weight=spec["weight"],
            weighted_points=spec["weight"] * score / 5 * 100,
            rationale="Versioned fixture.",
        ))
    return build_decision_policy(evaluations)


def _report(
    version: int,
    *,
    recommendation: str,
    funding_need: float,
    risk_level: str,
    partner_name: str,
    condition: str,
    scores: list[int] | None = None,
) -> DecisionReport:
    citation = CitationRef(
        citation_id=f"CIT-{version}",
        source_type="agent_artifact",
        source_id=f"CASE-001:finance:v{version}",
        display_label=f"Finance Assessment v{version}",
    )
    return DecisionReport(
        report_id=f"REPORT-{version}",
        case_id="CASE-001",
        revision_id=f"REV-00{version}",
        decision_version=version,
        recommendation=recommendation,
        executive_rationale="Structured rationale.",
        sections=[
            DecisionSection(
                section_id="financial_viability",
                title="Khả năng tài chính",
                claims=[
                    DecisionClaim(
                        claim_id=f"claim-{version}",
                        text="Funding assessment.",
                        citation_ids=[f"CIT-{version}"],
                    )
                ],
            )
        ],
        required_conditions=[condition],
        confidence="high",
        confidence_basis="Evidence is complete.",
        citations=[citation],
        policy_evaluation=_policy(scores) if scores is not None else None,
        decision_brief=DecisionBrief(
            funding_need=funding_need,
            risk_level=risk_level,
            evidence_coverage=1.0,
            partner_product="Working capital line",
            partner_name=partner_name,
            protective_condition=condition,
        ),
    )


def test_comparison_explains_changed_recommendation_and_metrics() -> None:
    previous = _report(
        1,
        recommendation="accept",
        funding_need=1_000_000_000,
        risk_level="medium",
        partner_name="VietinBank",
        condition="Monitor cash monthly.",
    )
    current = _report(
        2,
        recommendation="accept_with_conditions",
        funding_need=1_718_000_000,
        risk_level="critical",
        partner_name="BIDV",
        condition="Confirm committed funding before execution.",
    )

    comparison = compare_decision_reports(
        previous,
        current,
        [
            {
                "change_type": "payment_change",
                "field": "payment_terms",
                "before": "Net 30",
                "after": "Net 60",
                "unit": "text",
                "source_refs": ["CRISIS-001"],
            }
        ],
    )

    assert comparison.recommendation_changed is True
    assert comparison.previous_recommendation == "accept"
    assert comparison.current_recommendation == "accept_with_conditions"
    funding = next(item for item in comparison.metric_changes if item.metric == "funding_need")
    assert funding.before == 1_000_000_000
    assert funding.after == 1_718_000_000
    assert funding.direction == "increased"
    assert comparison.risk_changed is True
    assert comparison.partner_changed is True
    assert "điều khoản thanh toán" in comparison.explanation
    assert "accept_with_conditions" not in comparison.explanation


def test_comparison_explains_why_recommendation_stayed_stable() -> None:
    previous = _report(
        1,
        recommendation="accept_with_conditions",
        funding_need=1_000_000_000,
        risk_level="high",
        partner_name="VietinBank",
        condition="Confirm funding.",
    )
    current = _report(
        2,
        recommendation="accept_with_conditions",
        funding_need=1_020_000_000,
        risk_level="high",
        partner_name="VietinBank",
        condition="Confirm funding.",
    )

    comparison = compare_decision_reports(
        previous,
        current,
        [
            {
                "change_type": "cost_change",
                "field": "estimated_cost",
                "before": 900_000_000,
                "after": 920_000_000,
                "unit": "VND",
                "source_refs": ["CRISIS-002"],
            }
        ],
    )

    assert comparison.recommendation_changed is False
    assert comparison.stability_reason
    assert "chi phí dự kiến" in comparison.stability_reason
    assert "không vượt qua ngưỡng" in comparison.stability_reason


def test_comparison_exposes_weighted_and_owned_rule_score_deltas() -> None:
    previous = _report(
        1,
        recommendation="accept",
        funding_need=100_000_000,
        risk_level="low",
        partner_name="VietinBank",
        condition="Monitor delivery.",
        scores=[5, 5, 5, 5, 5, 5, 5],
    )
    current = _report(
        2,
        recommendation="accept",
        funding_need=100_000_000,
        risk_level="high",
        partner_name="VietinBank",
        condition="Monitor delivery.",
        scores=[5, 5, 5, 5, 5, 5, 2],
    )

    comparison = compare_decision_reports(
        previous,
        current,
        [{
            "change_type": "deadline_change",
            "field": "delivery_deadline",
            "before": "2026-09-01",
            "after": "2026-09-12",
            "unit": "date",
            "source_refs": ["CRISIS-003"],
        }],
    )

    changes = {item.metric: item for item in comparison.metric_changes}
    assert changes["weighted_score"].before == 100
    assert changes["weighted_score"].after == 94
    assert changes["RR-007"].before == 5
    assert changes["RR-007"].after == 2


def test_comparison_explains_cited_agent_impact_and_changed_cashflow_periods() -> None:
    previous = _report(
        1,
        recommendation="accept_with_conditions",
        funding_need=710_000_000,
        risk_level="high",
        partner_name="VietinBank",
        condition="Confirm funding.",
    ).model_copy(update={
        "dashboard_view": DecisionDashboardView(
            primary_visual=DecisionPrimaryVisual(
                type="cashflow_timeline",
                title="Cashflow",
                takeaway="V1",
                citation_ids=["CIT-1"],
                points=[
                    DecisionCashflowPoint(
                        period="2026-08",
                        expected_cash_in=600_000_000,
                        expected_cash_out=800_000_000,
                        closing_cash=-160_000_000,
                        reserve_gap=710_000_000,
                    )
                ],
            )
        )
    })
    current = _report(
        2,
        recommendation="accept_with_conditions",
        funding_need=1_921_000_000,
        risk_level="high",
        partner_name="VietinBank",
        condition="Confirm funding.",
    ).model_copy(update={
        "dashboard_view": DecisionDashboardView(
            primary_visual=DecisionPrimaryVisual(
                type="cashflow_timeline",
                title="Cashflow",
                takeaway="V2",
                citation_ids=["CIT-2"],
                points=[
                    DecisionCashflowPoint(
                        period="2026-08",
                        expected_cash_in=0,
                        expected_cash_out=800_000_000,
                        closing_cash=-1_371_000_000,
                        reserve_gap=1_921_000_000,
                    )
                ],
            )
        )
    })

    comparison = compare_decision_reports(
        previous,
        current,
        [{
            "change_type": "payment_change",
            "field": "payment_delay_days",
            "before": 0,
            "after": 61,
            "unit": "days",
            "source_refs": ["FOUNDER-CONFIRMED:payment_delay_days"],
        }],
    )

    assert [step.stage for step in comparison.impact_steps] == [
        "founder_change", "finance", "risk", "decision"
    ]
    assert "710,000,000" in comparison.impact_steps[1].outcome
    assert "1,921,000,000" in comparison.impact_steps[1].outcome
    assert "sau khi" in comparison.impact_steps[3].outcome
    assert comparison.cashflow_comparison[0].previous_expected_cash_in == 600_000_000
    assert comparison.cashflow_comparison[0].current_expected_cash_in == 0
    assert comparison.cashflow_comparison[0].previous_reserve_gap == 710_000_000
    assert comparison.cashflow_comparison[0].current_reserve_gap == 1_921_000_000


def test_rule_version_impact_keeps_value_delta_separate_from_conclusion() -> None:
    reports = [
        _report(1, recommendation="accept_with_conditions", funding_need=710_000_000, risk_level="high", partner_name="VietinBank", condition="Confirm funding.", scores=[5, 1, 1, 5, 1, 3, 5]),
        _report(2, recommendation="accept_with_conditions", funding_need=1_921_000_000, risk_level="high", partner_name="VietinBank", condition="Confirm funding.", scores=[5, 1, 1, 5, 1, 3, 5]),
        _report(3, recommendation="accept_with_conditions", funding_need=1_921_000_000, risk_level="high", partner_name="VietinBank", condition="Confirm funding.", scores=[5, 1, 1, 5, 1, 3, 5]),
    ]
    for index, amount in enumerate((710_000_000, 1_921_000_000, 1_921_000_000)):
        policy = reports[index].policy_evaluation
        rr005 = next(item for item in policy.rule_evaluations if item.rule_id == "RR-005")
        rules = [item.model_copy(update={"raw_value": amount}) if item.rule_id == "RR-005" else item for item in policy.rule_evaluations]
        reports[index] = reports[index].model_copy(update={
            "policy_evaluation": policy.model_copy(update={"rule_evaluations": rules})
        })

    comparison = compare_decision_reports(
        reports[1], reports[2], [], history=reports
    )
    rr005 = next(item for item in comparison.rule_version_impacts if item.rule_id == "RR-005")

    assert rr005.value_changed_versions == [2]
    assert rr005.conclusion_changed_versions == []
    assert "V2:" in rr005.summary
    assert "V3 không làm thay đổi kết luận" in rr005.summary
    assert "kết luận không đổi" in rr005.summary
