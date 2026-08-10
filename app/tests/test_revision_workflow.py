from __future__ import annotations

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.case_revisions import FactChange
from opc_mis.revision_workflow import RevisionExecutors, run_revision_workflow


def _finance(version: int, gap: float) -> FinanceAssessment:
    return FinanceAssessment(
        artifact_id=f"CASE-001:finance:v{version}",
        produced_by="finance_agent",
        evidence_refs=["09_CASHFLOW"],
        summary=f"Peak funding gap is {gap}.",
        calculation={"peak_funding_gap": gap, "gross_margin": 0.31},
    )


def _risk(version: int, level: str = "high") -> RiskAssessment:
    return RiskAssessment(
        artifact_id=f"CASE-001:risk:v{version}",
        produced_by="risk_agent",
        evidence_refs=["13_RISK_RULES"],
        summary=f"Risk is {level}.",
        rule_codes=["RR-002"] if level == "high" else [],
        payload={"risk_level": level},
    )


def _decision(version: int) -> DecisionDraft:
    return DecisionDraft(
        artifact_id=f"CASE-001:decision:v{version}",
        produced_by="decision_agent",
        evidence_refs=[f"CASE-001:finance:v{version}", f"CASE-001:risk:v{version}"],
        summary="Accept with conditions.",
        recommendation="accept_with_conditions",
    )


def test_payment_change_runs_finance_risk_and_decision() -> None:
    calls: list[str] = []

    def finance_runner(context):
        calls.append("finance")
        assert context.parent_revision_id == "REV-001"
        assert context.changes[0].field == "payment_terms"
        return _finance(2, 1_718_000_000)

    def risk_runner(context, finance):
        calls.append("risk")
        assert finance.artifact_id.endswith(":v2")
        return _risk(2, "critical")

    def decision_runner(context, finance, risk):
        calls.append("decision")
        assert finance.artifact_id.endswith(":v2")
        assert risk.artifact_id.endswith(":v2")
        return _decision(2)

    result = run_revision_workflow(
        case_id="CASE-001",
        revision_id="REV-002",
        parent_revision_id="REV-001",
        revision_number=2,
        changes=[
            FactChange(
                change_type="payment_change",
                field="payment_terms",
                before="Net 30",
                after="Net 60",
                unit="text",
                source_refs=["CRISIS-001"],
            )
        ],
        parent_finance=_finance(1, 1_000_000_000),
        parent_risk=_risk(1),
        executors=RevisionExecutors(
            finance=finance_runner,
            risk=risk_runner,
            decision=decision_runner,
        ),
    )

    assert calls == ["finance", "risk", "decision"]
    assert result.impact_plan.earliest_stage == "finance"
    assert result.finance_assessment.artifact_id.endswith(":v2")
    assert result.risk_assessment.payload["risk_level"] == "critical"
    assert result.decision_draft.artifact_id.endswith(":v2")


def test_revision_context_keeps_current_delta_separate_from_effective_history() -> None:
    current = FactChange(
        change_type="payment_change",
        field="payment_terms",
        before="Net 30",
        after="Net 60",
        unit="text",
        source_refs=["CRISIS-PAYMENT"],
    )
    inherited = FactChange(
        change_type="cost_change",
        field="cost_change_percent",
        before=0,
        after=15,
        unit="percent",
        source_refs=["CRISIS-COST"],
    )

    def finance_runner(context):
        assert [change.field for change in context.changes] == ["payment_terms"]
        assert [change.field for change in context.effective_changes] == [
            "cost_change_percent", "payment_terms"
        ]
        return _finance(3, 1_500_000_000)

    result = run_revision_workflow(
        case_id="CASE-001",
        revision_id="REV-003",
        parent_revision_id="REV-002",
        revision_number=3,
        changes=[current],
        effective_changes=[inherited, current],
        parent_finance=_finance(2, 1_200_000_000),
        parent_risk=_risk(2),
        executors=RevisionExecutors(
            finance=finance_runner,
            risk=lambda _context, _finance_value: _risk(3),
            decision=lambda _context, _finance_value, _risk_value: _decision(3),
        ),
    )

    assert result.context.changes == [current]
    assert result.context.effective_changes == [inherited, current]


def test_deadline_and_finance_condition_start_at_the_mapped_stage() -> None:
    deadline_calls: list[str] = []
    deadline_result = run_revision_workflow(
        case_id="CASE-001",
        revision_id="REV-002",
        parent_revision_id="REV-001",
        revision_number=2,
        changes=[
            FactChange(
                change_type="deadline_change",
                field="expected_start_date",
                before="2026-08-01",
                after="2026-08-15",
                unit="date",
                source_refs=["CRISIS-001"],
            )
        ],
        parent_finance=_finance(1, 1_000_000_000),
        parent_risk=_risk(1),
        executors=RevisionExecutors(
            finance=lambda _context: deadline_calls.append("finance") or _finance(2, 0),
            risk=lambda _context, _finance: deadline_calls.append("risk") or _risk(2),
            decision=lambda _context, _finance, _risk: deadline_calls.append("decision")
            or _decision(2),
        ),
    )
    assert deadline_calls == ["risk", "decision"]
    assert deadline_result.finance_assessment.artifact_id.endswith(":v1")

    condition_calls: list[str] = []
    condition_result = run_revision_workflow(
        case_id="CASE-001",
        revision_id="REV-002",
        parent_revision_id="REV-001",
        revision_number=2,
        changes=[
            FactChange(
                change_type="finance_condition_change",
                field="interest_rate",
                before=8.2,
                after=9.1,
                unit="percent",
                source_refs=["CRISIS-001"],
            )
        ],
        parent_finance=_finance(1, 1_000_000_000),
        parent_risk=_risk(1),
        executors=RevisionExecutors(
            finance=lambda _context: condition_calls.append("finance") or _finance(2, 0),
            risk=lambda _context, _finance: condition_calls.append("risk") or _risk(2),
            decision=lambda _context, _finance, _risk: condition_calls.append("decision")
            or _decision(2),
        ),
    )
    assert condition_calls == ["decision"]
    assert condition_result.risk_assessment.artifact_id.endswith(":v1")


def test_unchanged_finance_materiality_creates_new_risk_passthrough() -> None:
    calls: list[str] = []
    result = run_revision_workflow(
        case_id="CASE-001",
        revision_id="REV-002",
        parent_revision_id="REV-001",
        revision_number=2,
        changes=[
            FactChange(
                change_type="cost_change",
                field="estimated_cost",
                before=900_000_000,
                after=901_000_000,
                unit="VND",
                source_refs=["CRISIS-001"],
            )
        ],
        parent_finance=_finance(1, 1_000_000_000),
        parent_risk=_risk(1),
        executors=RevisionExecutors(
            finance=lambda _context: calls.append("finance") or _finance(2, 1_000_000_000),
            risk=lambda _context, _finance: calls.append("risk") or _risk(2),
            decision=lambda _context, _finance, _risk: calls.append("decision")
            or _decision(2),
        ),
    )

    assert calls == ["finance", "decision"]
    assert result.risk_assessment.artifact_id == "CASE-001:risk:v2"
    assert result.risk_assessment.payload["status"] == "no_material_change"
    assert result.risk_assessment.payload["reused_from"] == "CASE-001:risk:v1"
    assert "CASE-001:risk:v1" in result.risk_assessment.evidence_refs
