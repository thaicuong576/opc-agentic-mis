from __future__ import annotations

import pytest
from pydantic import ValidationError

from opc_mis.case_revisions import FactChange, RevisionCandidate, route_impact
from opc_mis.crisis_registry import SPECS_BY_FIELD
from opc_mis.contracts import CitationRef, DecisionClaim, DecisionReport, DecisionSection


@pytest.mark.parametrize(
    ("change_type", "field", "expected_stage", "expected_stages"),
    [
        ("deadline_change", "expected_start_date", "risk", ["risk", "decision"]),
        ("cost_change", "estimated_cost", "finance", ["finance", "risk", "decision"]),
        ("payment_change", "payment_terms", "finance", ["finance", "risk", "decision"]),
        (
            "finance_condition_change",
            "interest_rate",
            "decision",
            ["decision"],
        ),
        ("scope_change", "location_scope", "finance", ["finance", "risk", "decision"]),
    ],
)
def test_route_impact_uses_team_pack_crisis_mapping(
    change_type: str,
    field: str,
    expected_stage: str,
    expected_stages: list[str],
) -> None:
    spec = SPECS_BY_FIELD[field]
    change = FactChange(
        change_type=change_type,
        field=field,
        before="before",
        after="after",
        unit=spec.unit,
        source_refs=["CRISIS-CARD-001"],
    )

    plan = route_impact([change])

    assert plan.earliest_stage == expected_stage
    assert plan.stages_to_run == expected_stages


def test_route_impact_chooses_earliest_stage_for_two_changes() -> None:
    changes = [
        FactChange(
            change_type="finance_condition_change",
            field="interest_rate",
            before=8.2,
            after=9.1,
            unit="percent",
            source_refs=["CRISIS-CARD-001"],
        ),
        FactChange(
            change_type="deadline_change",
            field="delivery_deadline",
            before="2026-08-01",
            after="2026-08-15",
            unit="date",
            source_refs=["CRISIS-CARD-001"],
        ),
    ]

    plan = route_impact(changes)

    assert plan.earliest_stage == "risk"
    assert plan.stages_to_run == ["risk", "decision"]
    assert plan.change_types == ["finance_condition_change", "deadline_change"]


def test_revision_candidate_rejects_zero_changes() -> None:
    with pytest.raises(ValidationError):
        RevisionCandidate(
            case_id="CASE-001",
            parent_revision_id="REV-001",
            source="founder_revision",
            changes=[],
        )


def test_revision_candidate_accepts_three_or_more_unique_changes() -> None:
    candidate = RevisionCandidate(
        case_id="CASE-001",
        parent_revision_id="REV-001",
        source="founder_revision",
        changes=[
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
        ],
    )

    assert len(candidate.changes) == 3
    assert route_impact(candidate.changes).stages_to_run == [
        "finance",
        "risk",
        "decision",
    ]


def test_fact_change_rejects_unchanged_or_unsourced_value() -> None:
    with pytest.raises(ValidationError):
        FactChange(
            change_type="payment_change",
            field="payment_terms",
            before="Net 30",
            after="Net 30",
            unit="text",
            source_refs=["CRISIS-CARD-001"],
        )

    with pytest.raises(ValidationError):
        FactChange(
            change_type="payment_change",
            field="payment_terms",
            before="Net 30",
            after="Net 60",
            unit="text",
            source_refs=[],
        )


def test_decision_claim_requires_citation_and_report_has_reading_order() -> None:
    with pytest.raises(ValidationError):
        DecisionClaim(
            claim_id="claim-finance-1",
            text="The projected peak funding gap is 1.718 billion VND.",
            citation_ids=[],
        )

    citation = CitationRef(
        citation_id="CIT-FIN-001",
        source_type="agent_artifact",
        source_id="CASE-001:finance:v2",
        display_label="Finance Assessment v2",
        lineage=[
            {
                "source_type": "calculation",
                "source_id": "project_cashflow",
                "display_label": "Project Cashflow Calculator",
            },
            {
                "source_type": "team_pack",
                "source_id": "09_CASHFLOW",
                "display_label": "OPC cashflow baseline",
            },
        ],
    )
    report = DecisionReport(
        report_id="REPORT-001",
        case_id="CASE-001",
        revision_id="REV-002",
        decision_version=2,
        recommendation="accept_with_conditions",
        executive_rationale="The opportunity remains viable if the projected funding gap is covered.",
        sections=[
            DecisionSection(
                section_id="financial_viability",
                title="Khả năng tài chính",
                claims=[
                    DecisionClaim(
                        claim_id="claim-finance-1",
                        text="Nhu cầu vốn cực đại dự kiến là 1,718 tỷ đồng.",
                        citation_ids=["CIT-FIN-001"],
                    )
                ],
            )
        ],
        decisive_reasons=["Funding coverage is required before execution."],
        required_conditions=["Confirm committed funding coverage."],
        confidence="high",
        confidence_basis="All critical financial drivers are cited.",
        citations=[citation],
    )

    assert report.sections[0].section_id == "financial_viability"
    assert report.citations[0].display_label == "Finance Assessment v2"
    assert report.citations[0].lineage[-1].source_id == "09_CASHFLOW"


def test_decision_report_rejects_claim_with_unknown_citation() -> None:
    with pytest.raises(ValidationError):
        DecisionReport(
            report_id="REPORT-001",
            case_id="CASE-001",
            revision_id="REV-001",
            decision_version=1,
            recommendation="accept",
            executive_rationale="The opportunity is supported by available evidence.",
            sections=[
                DecisionSection(
                    section_id="financial_viability",
                    title="Khả năng tài chính",
                    claims=[
                        DecisionClaim(
                            claim_id="claim-1",
                            text="No funding gap is projected.",
                            citation_ids=["CIT-MISSING"],
                        )
                    ],
                )
            ],
            confidence="high",
            confidence_basis="Evidence is complete.",
            citations=[],
        )
