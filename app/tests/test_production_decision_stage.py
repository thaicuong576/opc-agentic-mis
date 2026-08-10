from types import SimpleNamespace

from opc_mis.agents.decision.production import ProductionDecisionExecutor
from opc_mis.agents.decision.events import DecisionAgentEvent
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment

from test_production_finance_stage import build_ready_finance_input


def test_decision_output_uses_harness_confidence_instead_of_hardcoded_high():
    finance = FinanceAssessment(
        artifact_id="CASE-001:finance:v1",
        produced_by="test",
        evidence_refs=["09_CASHFLOW"],
        summary="Finance ready.",
        calculation={"evidence_coverage": 0.75},
    )
    risk = RiskAssessment(
        artifact_id="CASE-001:risk:v1",
        produced_by="test",
        evidence_refs=["13_RISK_RULES"],
        summary="Risk ready.",
        payload={"risk_level": "medium"},
    )
    draft = DecisionDraft(
        artifact_id="CASE-001:decision:v1",
        produced_by="test",
        evidence_refs=["09_CASHFLOW", "13_RISK_RULES"],
        summary="Accept with conditions.",
        recommendation="accept_with_conditions",
        payload={"risk_level": "medium"},
    )

    output = ProductionDecisionExecutor._output(draft, finance, risk)

    assert output.confidence == "medium"
def test_provider_boot_failure_is_projected_as_safe_decision_activity():
    intake, package, documents = build_ready_finance_input()
    finance = FinanceAssessment(
        artifact_id=f"{intake.case_id}:finance:v1", produced_by="test", evidence_refs=["EVD-001", "09_CASHFLOW"],
        summary="Validated Finance Assessment.", calculation={"peak_funding_gap": 0, "lowest_cash_period": "2026-06"},
    )
    risk = RiskAssessment(
        artifact_id=f"{intake.case_id}:risk:v1", produced_by="test", evidence_refs=["EVD-001", "13_RISK_RULES"],
        summary="Validated Risk Assessment.", payload={"risk_level": "medium"}, rule_codes=[],
    )
    observed = []
    diagnostics = []

    class FailingLoop:
        def run(self, *_args, **_kwargs):
            raise RuntimeError("provider unavailable")

    result = ProductionDecisionExecutor(loop_factory=FailingLoop).run(
        case_package=package, intake=intake, finance_assessment=finance,
        risk_assessment=risk, source_documents=documents, source_workbook="Team Pack",
        activity_sink=observed.append,
        observability_sink=diagnostics.append,
    )

    assert result.draft is None
    assert result.decision_output.status == "need_more_data"
    assert observed[-1].activity_id == "decision.draft"
    assert observed[-1].status == "blocked"
    assert diagnostics[-1].kind == "blocked"
    assert diagnostics[-1].metadata["diagnostic"]["error_code"] == "DECISION_AGENT_EXECUTION_FAILED"
    assert diagnostics[-1].payload_ref.startswith("ERR-")
    assert "provider unavailable" not in str(diagnostics[-1].model_dump())


def test_decision_production_forwards_raw_safe_observability_separately():
    intake, package, documents = build_ready_finance_input()
    finance = FinanceAssessment(
        artifact_id=f"{intake.case_id}:finance:v1", produced_by="test", evidence_refs=["EVD-001", "09_CASHFLOW"],
        summary="Validated Finance Assessment.", calculation={"peak_funding_gap": 0, "lowest_cash_period": "2026-06"},
    )
    risk = RiskAssessment(
        artifact_id=f"{intake.case_id}:risk:v1", produced_by="test", evidence_refs=["EVD-001", "13_RISK_RULES"],
        summary="Validated Risk Assessment.", payload={"risk_level": "medium"}, rule_codes=[],
    )
    observed_raw = []

    class NarratingLoop:
        def run(self, _ready_input, *, event_sink):
            event_sink(DecisionAgentEvent(
                kind="narration",
                summary="Public decision plan.",
                payload_ref="MSG-DEC-1",
                metadata={"public_reasoning": {"kind": "plan"}},
            ))
            raise RuntimeError("stop after observable event")

    ProductionDecisionExecutor(loop_factory=NarratingLoop).run(
        case_package=package,
        intake=intake,
        finance_assessment=finance,
        risk_assessment=risk,
        source_documents=documents,
        source_workbook="Team Pack",
        observability_sink=observed_raw.append,
    )

    assert observed_raw[0].payload_ref == "MSG-DEC-1"
    assert observed_raw[-1].kind == "blocked"
    assert observed_raw[-1].metadata["diagnostic"]["error_code"] == "DECISION_AGENT_EXECUTION_FAILED"


def test_decision_production_keeps_raw_submission_blocks_out_of_model_loop():
    intake, package, documents = build_ready_finance_input()
    finance = FinanceAssessment(
        artifact_id=f"{intake.case_id}:finance:v1",
        produced_by="test",
        evidence_refs=["EVD-001", "09_CASHFLOW"],
        summary="Validated Finance Assessment.",
        calculation={"peak_funding_gap": 0},
    )
    risk = RiskAssessment(
        artifact_id=f"{intake.case_id}:risk:v1",
        produced_by="test",
        evidence_refs=["EVD-001", "13_RISK_RULES"],
        summary="Validated Risk Assessment.",
        payload={"risk_level": "medium"},
    )
    received = []

    class CapturingLoop:
        def run(self, ready_input, **_kwargs):
            received.append(ready_input)
            return SimpleNamespace(
                draft=None,
                blocked_reason="capture_complete",
            )

    ProductionDecisionExecutor(loop_factory=CapturingLoop).run(
        case_package=package,
        intake=intake,
        finance_assessment=finance,
        risk_assessment=risk,
        source_documents=documents,
        source_workbook="Team Pack",
    )

    assert received
    assert received[0].submission_blocks == []
    assert received[0].submission_evidence_ids == []
