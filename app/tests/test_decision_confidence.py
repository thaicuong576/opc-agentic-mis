from opc_mis.decision_confidence import evaluate_decision_confidence


def test_high_confidence_requires_high_coverage_and_both_upstream_lineages():
    result = evaluate_decision_confidence(
        evidence_coverage=1.0,
        finance_evidence_refs=["09_CASHFLOW", "04_CONTRACTS"],
        risk_evidence_refs=["13_RISK_RULES"],
    )

    assert result.level == "high"
    assert result.score == 100
    assert result.evidence_coverage == 1.0
    assert "100%" in result.basis
    assert sum(item.points for item in result.factors) == 100


def test_medium_confidence_explains_partial_or_unmeasured_coverage():
    partial = evaluate_decision_confidence(
        evidence_coverage=0.75,
        finance_evidence_refs=["09_CASHFLOW"],
        risk_evidence_refs=["13_RISK_RULES"],
    )
    unmeasured = evaluate_decision_confidence(
        evidence_coverage=None,
        finance_evidence_refs=["09_CASHFLOW"],
        risk_evidence_refs=["13_RISK_RULES"],
    )

    assert partial.level == "medium"
    assert partial.score == 85
    assert "75%" in partial.basis
    assert unmeasured.level == "medium"
    assert unmeasured.score == 70
    assert "chưa đo được" in unmeasured.basis.lower()


def test_low_confidence_is_for_material_evidence_or_consistency_failures():
    low_coverage = evaluate_decision_confidence(
        evidence_coverage=0.4,
        finance_evidence_refs=["09_CASHFLOW"],
        risk_evidence_refs=["13_RISK_RULES"],
    )
    missing_lineage = evaluate_decision_confidence(
        evidence_coverage=1.0,
        finance_evidence_refs=[],
        risk_evidence_refs=["13_RISK_RULES"],
    )
    unresolved = evaluate_decision_confidence(
        evidence_coverage=1.0,
        finance_evidence_refs=["09_CASHFLOW"],
        risk_evidence_refs=["13_RISK_RULES"],
        missing_evidence=["payment_schedule"],
        cross_agent_conflicts=["funding_need"],
    )

    assert low_coverage.level == "low"
    assert low_coverage.score == 59
    assert sum(item.points for item in low_coverage.factors) == 59
    assert missing_lineage.level == "low"
    assert missing_lineage.score == 59
    assert sum(item.points for item in missing_lineage.factors) == 59
    assert any(
        "Finance Assessment" in item.rationale
        for item in missing_lineage.factors
    )
    assert unresolved.level == "low"
    assert unresolved.score == 49
    assert sum(item.points for item in unresolved.factors) == 49
    assert any(
        "chưa được giải quyết" in item.rationale
        for item in unresolved.factors
    )
