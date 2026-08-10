from __future__ import annotations

import pytest

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.decision_reporting import (
    _dashboard_view,
    _hero_rule_ids,
    compose_decision_report,
    validate_decision_report_sources,
)
from opc_mis.contracts import DecisionPolicyEvaluation, DecisionRuleEvaluation


def _finance() -> FinanceAssessment:
    return FinanceAssessment(
        artifact_id="CASE-001:finance:v2",
        produced_by="finance_agent",
        evidence_refs=["09_CASHFLOW", "04_CONTRACTS"],
        summary="Projected peak funding gap is 1718000000 VND.",
        calculation={
            "peak_funding_gap": 1_718_000_000,
            "peak_gap_month": "2026-08",
            "evidence_coverage": 1.0,
            "periods": [
                {"period": "2026-06", "closing_cash": 420_000_000, "reserve_gap": 0},
                {"period": "2026-07", "closing_cash": -610_000_000, "reserve_gap": 910_000_000},
                {"period": "2026-08", "closing_cash": -1_418_000_000, "reserve_gap": 1_718_000_000},
                {"period": "2026-09", "closing_cash": 180_000_000, "reserve_gap": 120_000_000},
            ],
        },
    )


def _risk() -> RiskAssessment:
    return RiskAssessment(
        artifact_id="CASE-001:risk:v2",
        produced_by="risk_agent",
        evidence_refs=["13_RISK_RULES", "14_ALERTS"],
        summary="Critical funding and execution risk.",
        rule_codes=["RR-002", "RR-005"],
        payload={"risk_level": "critical"},
    )


def _draft() -> DecisionDraft:
    return DecisionDraft(
        artifact_id="CASE-001:decision:v2",
        produced_by="decision_agent",
        evidence_refs=[
            "CASE-001:finance:v2",
            "CASE-001:risk:v2",
            "11_BANK_PRODUCTS:PROD-001",
        ],
        summary="Accept with conditions.",
        recommendation="accept_with_conditions",
        payload={
            "required_actions": [
                "Confirm funding coverage for the projected cash gap before execution."
            ],
            "partner_recommendation": "SME working capital line",
            "risk_level": "critical",
        },
    )


def _authored_narrative() -> dict:
    return {
        "executive_rationale": (
            "Nên chấp nhận có điều kiện vì phương án còn thiếu 1.718.000.000 VND "
            "và rủi ro tổng hợp đang ở mức nghiêm trọng."
        ),
        "blocks": [
            {
                "section_id": "financial_viability",
                "lead": "Dòng tiền là điều kiện quyết định.",
                "body": "Khoảng thiếu hụt vốn lớn nhất là 1.718.000.000 VND.",
                "citation_sources": ["finance"],
            },
            {
                "section_id": "risk_and_execution",
                "lead": "Rủi ro cần Founder kiểm soát.",
                "body": "Đánh giá Risk xác định mức rủi ro nghiêm trọng.",
                "citation_sources": ["risk"],
            },
            {
                "section_id": "partner_fit",
                "lead": "Nguồn vốn đối tác có thể bù khoảng trống.",
                "body": "SME working capital line của VietinBank là phương án phù hợp.",
                "citation_sources": ["partner"],
            },
            {
                "section_id": "conditions_and_uncertainty",
                "lead": "Chỉ triển khai sau khi khóa nguồn vốn.",
                "body": "Founder cần xác nhận nguồn bù thiếu hụt trước khi thực hiện.",
                "citation_sources": ["finance", "risk"],
            },
        ],
    }


def _dashboard_policy() -> DecisionPolicyEvaluation:
    specifications = [
        ("RR-002", "Data & Finance Agent", "hit", -876_000_000, 550_000_000, 1, 0.15, 3.0, False),
        ("RR-003", "Data & Finance Agent", "hit", 0.24, 0.28, 3, 0.10, 6.0, False),
        ("RR-005", "Data & Finance Agent", "hit", 1_426_000_000, 300_000_000, 1, 0.20, 4.0, True),
        ("RR-006", "Decision & Partner Agent", "warning", 0.70, 0.65, 3, 0.15, 9.0, False),
    ]
    rules = [
        DecisionRuleEvaluation(
            rule_id=rule_id,
            risk_type=f"Risk {rule_id}",
            owner_agent=owner,
            trigger_condition="verified threshold",
            severity="High" if rule_id != "RR-003" else "Medium",
            required_action="Review verified result",
            status=status,
            raw_value=raw_value,
            threshold=threshold,
            score=score,
            weight=weight,
            weighted_points=weighted_points,
            rationale="Deterministic score from verified evidence.",
            citation_ids=["CIT-FINANCE-V1"],
            hard_gate_triggered=hard_gate,
        )
        for rule_id, owner, status, raw_value, threshold, score, weight, weighted_points, hard_gate in specifications
    ]
    return DecisionPolicyEvaluation(
        weighted_score=62,
        assessed_weight=1,
        score_status="complete",
        recommendation="accept_with_conditions",
        disposition="pending_founder_approval",
        founder_approval_required=True,
        hard_gate_rule_ids=["RR-005"],
        decisive_rule_ids=["RR-005", "RR-002", "RR-006"],
        rationale="Weighted score and hard gate determine the outcome.",
        rule_evaluations=rules,
    )


def test_dashboard_projection_prioritizes_the_three_largest_negative_drivers() -> None:
    policy = _dashboard_policy()

    assert _hero_rule_ids(policy) == ["RR-005", "RR-002", "RR-003"]

    view = _dashboard_view(
        calculation={
            "peak_funding_gap": 1_426_000_000,
            "peak_gap_month": "2026-08",
            "periods": [
                {"period": "2026-06", "closing_cash": 0, "reserve_gap": 550_000_000},
                {"period": "2026-07", "closing_cash": -300_000_000, "reserve_gap": 850_000_000},
                {"period": "2026-08", "closing_cash": -876_000_000, "reserve_gap": 1_426_000_000},
            ],
        },
        risk_level="high",
        selected_partner={},
        partner_product=None,
        partner_name=None,
        required_conditions=[],
        finance_citation_id="CIT-FINANCE-V1",
        risk_citation_id="CIT-RISK-V1",
        partner_citation_id="CIT-PARTNER-V1",
        partner_citation_ids={},
        policy_evaluation=policy,
        partner_products=[],
    )

    metrics = {metric.code: metric for metric in view.metrics}
    assert metrics["gross_margin"].value == 0.24
    assert "evidence_coverage" not in metrics
    assert view.hero_rule_ids == ["RR-005", "RR-002", "RR-003"]


def test_authored_report_preserves_agent_narrative_and_maps_verified_citations() -> None:
    """Replacing agent prose with backend templates would erase the Decision Agent's rationale."""
    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[{
            "product_id": "PROD-001",
            "product_name": "SME working capital line",
            "bank_name": "VietinBank",
        }],
        confirmed_changes=[],
        authored_narrative=_authored_narrative(),
    )

    assert report.executive_rationale == _authored_narrative()["executive_rationale"]
    assert report.sections[0].claims[0].lead == "Dòng tiền là điều kiện quyết định."
    assert report.sections[0].claims[0].text == (
        "Khoảng thiếu hụt vốn lớn nhất là 1.718.000.000 VND."
    )
    assert report.sections[0].claims[0].citation_ids == ["CIT-FINANCE-V2"]
    assert report.sections[2].claims[0].citation_ids == ["CIT-PARTNER-V2"]


def test_authored_report_rejects_a_numeric_claim_absent_from_handoffs() -> None:
    """A valid citation ID must not launder a fabricated financial number."""
    narrative = _authored_narrative()
    narrative["blocks"][0]["body"] = (
        "Khoảng thiếu hụt vốn lớn nhất là 9.999.999.999 VND."
    )

    with pytest.raises(ValueError, match="unsupported numeric claim"):
        compose_decision_report(
            case_id="CASE-001",
            revision_id="REV-002",
            decision_version=2,
            decision_draft=_draft(),
            finance_assessment=_finance(),
            risk_assessment=_risk(),
            partner_products=[],
            confirmed_changes=[],
            authored_narrative=narrative,
        )


def test_authored_report_accepts_exact_vietnamese_billion_notation() -> None:
    """Founder prose may abbreviate an exact verified VND amount without becoming a new fact."""
    narrative = _authored_narrative()
    narrative["executive_rationale"] = (
        "Nên chấp nhận có điều kiện vì phương án còn thiếu 1,718 tỷ đồng "
        "và rủi ro tổng hợp đang ở mức nghiêm trọng."
    )
    narrative["blocks"][0]["body"] = (
        "Khoảng thiếu hụt vốn lớn nhất là 1,718 tỷ đồng."
    )

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
        authored_narrative=narrative,
    )

    assert "1,718 tỷ đồng" in report.executive_rationale


def test_authored_report_accepts_percent_notation_for_verified_ratio() -> None:
    """A stored ratio of 1.0 and the Founder-facing phrase 100% are the same fact."""
    narrative = _authored_narrative()
    narrative["blocks"][0]["body"] = (
        "Bằng chứng cho mô hình dòng tiền đã đạt độ đầy đủ 100%."
    )

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
        authored_narrative=narrative,
    )

    assert "100%" in report.sections[0].claims[0].text


def test_authored_report_rejects_unverified_short_business_number() -> None:
    """Small business numbers such as province counts are claims too."""
    narrative = _authored_narrative()
    narrative["blocks"][1]["body"] = (
        "Kế hoạch triển khai tại 99 tỉnh tạo rủi ro thực thi nghiêm trọng."
    )

    with pytest.raises(ValueError, match="unsupported numeric claim"):
        compose_decision_report(
            case_id="CASE-001",
            revision_id="REV-002",
            decision_version=2,
            decision_draft=_draft(),
            finance_assessment=_finance(),
            risk_assessment=_risk(),
            partner_products=[],
            confirmed_changes=[],
            authored_narrative=narrative,
        )


def test_authored_report_rejects_unknown_source_aliases() -> None:
    """Decision Agent cannot cite Team Pack sheets outside its allowed artifacts."""
    narrative = _authored_narrative()
    narrative["blocks"][0]["citation_sources"] = ["09_CASHFLOW"]

    with pytest.raises(ValueError, match="citation"):
        compose_decision_report(
            case_id="CASE-001",
            revision_id="REV-002",
            decision_version=2,
            decision_draft=_draft(),
            finance_assessment=_finance(),
            risk_assessment=_risk(),
            partner_products=[],
            confirmed_changes=[],
            authored_narrative=narrative,
        )


def test_compose_decision_report_creates_readable_sections_brief_and_lineage() -> None:
    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[
            {
                "product_id": "PROD-001",
                "product_name": "SME working capital line",
                "bank_name": "VietinBank",
            }
        ],
        confirmed_changes=[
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

    assert report.recommendation == "accept_with_conditions"
    assert [section.section_id for section in report.sections] == [
        "financial_viability",
        "risk_and_execution",
        "partner_fit",
        "conditions_and_uncertainty",
    ]
    assert "1,718 tỷ đồng" in report.sections[0].claims[0].text
    assert report.decision_brief.funding_need == 1_718_000_000
    assert report.decision_brief.risk_level == "critical"
    assert report.decision_brief.partner_name == "VietinBank"
    assert report.decision_brief.evidence_coverage == 1.0
    assert report.confidence == "high"
    assert report.confidence_score == 100
    assert "100%" in report.confidence_basis
    assert {item.code for item in report.confidence_factors} == {
        "evidence_coverage",
        "finance_lineage",
        "risk_lineage",
        "cross_agent_consistency",
    }
    assert all(item.citation_ids for item in report.confidence_factors)
    assert {
        citation_id
        for factor in report.confidence_factors
        for citation_id in factor.citation_ids
    } <= {item.citation_id for item in report.citations}
    finance_citation = next(
        item for item in report.citations if item.source_id == "CASE-001:finance:v2"
    )
    assert finance_citation.display_label == "Finance Assessment v2"
    assert {item.source_id for item in finance_citation.lineage} >= {
        "project_cashflow",
        "09_CASHFLOW",
    }
    assert report.change_summary[0].field == "payment_terms"
    assert report.dashboard_view is not None
    assert report.dashboard_view.primary_visual.type == "cashflow_timeline"
    assert len(report.dashboard_view.primary_visual.points) == 4
    assert report.dashboard_view.primary_visual.points[2].reserve_gap == 1_718_000_000
    assert {metric.code for metric in report.dashboard_view.metrics} == {
        "funding_need",
        "lowest_cash_period",
        "risk_level",
        "evidence_coverage",
    }
    assert {driver.code for driver in report.dashboard_view.drivers} == {
        "finance",
        "risk",
        "partner",
        "evidence",
    }
    change_citation = next(
        item for item in report.citations
        if item.source_type == "confirmed_change"
    )
    assert "điều khoản thanh toán" in change_citation.display_label
    assert "payment_terms" not in change_citation.display_label


def test_decision_report_uses_revision_aware_partner_projection() -> None:
    draft = _draft().model_copy(
        update={
            "payload": {
                **_draft().payload,
                "partner_option_evaluation": {
                    "selected_product_name": "SME working capital line",
                    "candidates": [
                        {
                            "product_id": "PROD-001",
                            "bank": "VietinBank",
                            "product_name": "SME working capital line",
                            "minimum_amount": 500_000_000,
                            "annual_rate_or_fee": 0.105,
                            "processing_fee_rate": 0.005,
                            "collateral_ratio": 0.20,
                            "adjusted_conditions": {"collateral_ratio": 0.20},
                            "rank": 1,
                            "selected_for_review": True,
                        }
                    ],
                },
            }
        }
    )

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=draft,
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[
            {
                "product_id": "PROD-001",
                "product_name": "SME working capital line",
                "bank_name": "VietinBank",
                "collateral_ratio": 0.15,
            }
        ],
        confirmed_changes=[
            {
                "change_type": "finance_condition_change",
                "field": "collateral_ratio_delta",
                "before": 0,
                "after": 0.05,
                "unit": "percent",
                "source_refs": ["FOUNDER-CONFIRMED:collateral_ratio_delta"],
            }
        ],
    )

    candidate = report.dashboard_view.partner_candidates[0]
    assert candidate["collateral_ratio"] == 0.20
    assert candidate["selected_for_review"] is True
    assert report.change_summary[0].field == "collateral_ratio_delta"


def test_provisional_finance_is_presented_as_a_range_not_a_confirmed_funding_need() -> None:
    finance = _finance().model_copy(update={
        "summary": (
            "Kết quả tạm tính: khoản thiếu vốn lớn nhất nằm trong khoảng "
            "705.000.000–710.000.000 VND."
        ),
        "calculation": {
            "calculation_status": "provisional",
            "conclusion_stability": "stable",
            "schedule_coverage_ratio": 0.1875,
            "unscheduled_contract_value": 585_000_000,
            "peak_funding_gap": 710_000_000,
            "lowest_cash_period": "2026-08",
            "scenarios": [
                {
                    "scenario_id": "baseline_as_reported",
                    "title": "Cách tính 1",
                    "periods": [],
                    "peak_funding_gap": 710_000_000,
                    "lowest_cash_period": "2026-08",
                    "explanation": "Giữ nguyên số dư Team Pack.",
                },
                {
                    "scenario_id": "baseline_plus_known_orders",
                    "title": "Cách tính 2",
                    "periods": [],
                    "peak_funding_gap": 705_000_000,
                    "lowest_cash_period": "2026-08",
                    "explanation": "Cộng phần đơn hàng đã có lịch.",
                },
            ],
            "periods": [
                {"period": "2026-06", "closing_cash": -160_000_000, "reserve_gap": 710_000_000},
                {"period": "2026-07", "closing_cash": -130_000_000, "reserve_gap": 680_000_000},
                {"period": "2026-08", "closing_cash": -155_000_000, "reserve_gap": 705_000_000},
            ],
        },
    })
    draft = _draft().model_copy(update={
        "recommendation": "need_more_data",
        "payload": {
            **_draft().payload,
            "required_actions": ["Bổ sung lịch thu–chi cho phần hợp đồng còn lại."],
        },
    })

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=draft,
        finance_assessment=finance,
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
    )

    financial_claim = report.sections[0].claims[0].text
    funding_metric = next(
        item for item in report.dashboard_view.metrics if item.code == "funding_need"
    )
    assert "tạm tính" in financial_claim.lower()
    assert "705" in financial_claim and "710" in financial_claim
    assert "phần chưa có lịch được giữ là chưa biết" in financial_claim.lower()
    assert "trước khi chấm chính thức" not in financial_claim.lower()
    assert "tạm tính" in funding_metric.label.lower()
    assert "hai cách tính" in report.dashboard_view.primary_visual.takeaway.lower()
    assert "tạm tính" in next(
        item for item in report.dashboard_view.drivers if item.code == "finance"
    ).finding.lower()


def test_dashboard_projects_verified_cashflow_and_schedule_coverage_from_finance_artifact() -> None:
    finance = _finance().model_copy(update={
        "payload": {
            "assessment_status": "completed",
            "cashflow_model_status": "provisional",
            "schedule_coverage": {
                "scheduled_revenue": 3_100_000_000,
                "contract_value": 4_200_000_000,
                "coverage_ratio": 3_100_000_000 / 4_200_000_000,
                "unscheduled_contract_value": 1_100_000_000,
            },
            "official_cashflow": [
                {
                    "month": "2026-06",
                    "expected_cash_in": 428_000_000,
                    "expected_cash_out": 610_000_000,
                    "projected_closing_cash": -160_000_000,
                    "cash_reserve_minimum": 550_000_000,
                    "reserve_gap": 710_000_000,
                    "evidence_ref": "09_CASHFLOW:2026-06",
                },
                {
                    "month": "2026-07",
                    "expected_cash_in": 390_000_000,
                    "expected_cash_out": 1_030_000_000,
                    "projected_closing_cash": -130_000_000,
                    "cash_reserve_minimum": 550_000_000,
                    "reserve_gap": 680_000_000,
                    "evidence_ref": "09_CASHFLOW:2026-07",
                },
                {
                    "month": "2026-08",
                    "expected_cash_in": 260_000_000,
                    "expected_cash_out": 720_000_000,
                    "projected_closing_cash": -155_000_000,
                    "cash_reserve_minimum": 550_000_000,
                    "reserve_gap": 705_000_000,
                    "evidence_ref": "09_CASHFLOW:2026-08",
                },
            ],
        },
        "calculation": {
            "calculation_status": "provisional",
            "peak_funding_gap": 1_426_000_000,
            "lowest_cash_period": "2026-08",
            "periods": [
                {"period": "2026-06", "closing_cash": -876_000_000, "reserve_gap": 1_426_000_000},
            ],
        },
    })

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-001",
        decision_version=1,
        decision_draft=_draft(),
        finance_assessment=finance,
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
    )

    view = report.dashboard_view
    assert view is not None
    assert view.schedule_coverage is not None
    assert view.schedule_coverage.coverage_ratio == 3_100_000_000 / 4_200_000_000
    assert view.schedule_coverage.unscheduled_contract_value == 1_100_000_000
    assert view.primary_visual.type == "cashflow_timeline"
    assert view.primary_visual.points[0].period == "2026-06"
    assert view.primary_visual.points[0].closing_cash == -160_000_000
    assert view.primary_visual.points[0].expected_cash_in == 428_000_000
    assert view.primary_visual.points[0].expected_cash_out == 610_000_000
    assert view.primary_visual.points[0].reserve_minimum == 550_000_000
    funding = next(item for item in view.metrics if item.code == "funding_need")
    assert funding.value == 710_000_000
    assert funding.label == "Khoảng thiếu dự trữ lớn nhất"


def test_source_validation_enforces_decision_access_boundary() -> None:
    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[
            {
                "product_id": "PROD-001",
                "product_name": "SME working capital line",
                "bank_name": "VietinBank",
            }
        ],
        confirmed_changes=[],
    )

    validate_decision_report_sources(
        report,
        finance_artifact_id="CASE-001:finance:v2",
        risk_artifact_id="CASE-001:risk:v2",
    )

    partner_citation = next(
        item for item in report.citations if item.source_type == "team_pack"
    )
    partner_citation.source_id = "09_CASHFLOW:ROW-001"
    with pytest.raises(ValueError, match="not allowed"):
        validate_decision_report_sources(
            report,
            finance_artifact_id="CASE-001:finance:v2",
            risk_artifact_id="CASE-001:risk:v2",
        )


def test_report_uses_the_team_pack_partner_catalog_field_names() -> None:
    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[
            {
                "bank_product_id": "BANKPROD-004",
                "product_name": "SME working capital line",
                "bank": "VietinBank",
            }
        ],
        confirmed_changes=[],
    )

    assert report.decision_brief.partner_name == "VietinBank"
    partner = next(
        item for item in report.citations if item.source_type == "team_pack"
    )
    assert partner.source_id == "11_BANK_PRODUCTS:BANKPROD-004"
    assert "VietinBank" in report.sections[2].claims[0].text


def test_report_does_not_promote_a_partner_when_decision_agent_selected_no_product() -> None:
    draft = _draft()
    draft.payload["partner_recommendation"] = None

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        decision_draft=draft,
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[
            {
                "bank_product_id": "BANKPROD-004",
                "product_name": "SME working capital line",
                "bank": "VietinBank",
            }
        ],
        confirmed_changes=[],
    )

    assert report.decision_brief.partner_product is None
    assert report.decision_brief.partner_name is None


def test_report_uses_a_human_recommendation_in_the_rationale() -> None:
    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-001",
        decision_version=1,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[
            {
                "bank_product_id": "BANKPROD-004",
                "product_name": "SME working capital line",
                "bank": "VietinBank",
            }
        ],
        confirmed_changes=[],
    )

    assert "chấp nhận kèm điều kiện" in report.executive_rationale.lower()
    assert "accept_with_conditions" not in report.executive_rationale


def test_report_confidence_is_deterministic_not_authored_by_decision_draft() -> None:
    finance = _finance()
    finance.calculation["evidence_coverage"] = 0.75
    draft = _draft()
    draft.payload["confidence"] = "high"

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-001",
        decision_version=1,
        decision_draft=draft,
        finance_assessment=finance,
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
    )

    assert report.confidence == "medium"
    assert report.confidence_score == 85
    assert "Mức chắc chắn của khuyến nghị 85%" in report.confidence_basis


def test_report_falls_back_to_evidence_bound_drivers_without_a_time_series() -> None:
    finance = _finance()
    finance.calculation.pop("periods")

    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-001",
        decision_version=1,
        decision_draft=_draft(),
        finance_assessment=finance,
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
    )

    assert report.dashboard_view is not None
    assert report.dashboard_view.primary_visual.type == "decision_drivers"
    assert report.dashboard_view.primary_visual.points == []
    assert all(driver.citation_ids for driver in report.dashboard_view.drivers)


def test_dashboard_modules_cannot_reference_unknown_sources() -> None:
    report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-001",
        decision_version=1,
        decision_draft=_draft(),
        finance_assessment=_finance(),
        risk_assessment=_risk(),
        partner_products=[],
        confirmed_changes=[],
    )
    payload = report.model_dump(mode="json")
    payload["dashboard_view"]["metrics"][0]["citation_ids"] = ["CIT-UNKNOWN"]

    with pytest.raises(ValueError, match="unknown citations"):
        type(report).model_validate(payload)
