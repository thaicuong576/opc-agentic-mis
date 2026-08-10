from opc_mis.agents.risk.production import ProductionRiskExecutor
from opc_mis.agents.risk.input_assembler import assemble_risk_input
from opc_mis.agents.risk.live_loop import MiniMaxRiskToolLoop
from opc_mis.agents.risk.events import RiskAgentEvent
from opc_mis.agents.finance.production import (
    ProductionFinanceExecutor,
    source_blocks_from_documents,
)
from opc_mis.artifacts import FinanceAssessment
from opc_mis.case_revisions import FactChange

from test_production_finance_stage import build_ready_finance_input


def test_provider_boot_failure_is_projected_as_safe_risk_activity():
    intake, package, documents = build_ready_finance_input()
    finance = ProductionFinanceExecutor().run(
        case_package=package, intake=intake, source_documents=documents, source_workbook="Team Pack",
    )
    assert finance.assessment is not None
    observed = []
    diagnostics = []

    class FailingLoop:
        def run(self, *_args, **_kwargs):
            raise RuntimeError("provider unavailable")

    result = ProductionRiskExecutor(loop_factory=FailingLoop).run(
        case_package=package, intake=intake, finance_assessment=finance.assessment,
        source_documents=documents, source_workbook="Team Pack", activity_sink=observed.append,
        observability_sink=diagnostics.append,
    )

    assert result.assessment is None
    assert result.risk_output.status == "need_more_data"
    assert observed[-1].activity_id == "risk.assessment"
    assert observed[-1].status == "blocked"
    assert diagnostics[-1].kind == "blocked"
    assert diagnostics[-1].metadata["diagnostic"]["error_code"] == "RISK_AGENT_EXECUTION_FAILED"
    assert diagnostics[-1].payload_ref.startswith("ERR-")
    assert "provider unavailable" not in str(diagnostics[-1].model_dump())


def test_risk_production_forwards_raw_safe_observability_separately():
    intake, package, documents = build_ready_finance_input()
    finance = ProductionFinanceExecutor().run(
        case_package=package, intake=intake, source_documents=documents, source_workbook="Team Pack",
    )
    observed_raw = []

    class NarratingLoop:
        def run(self, _ready_input, *, event_sink):
            event_sink(RiskAgentEvent(
                kind="narration",
                summary="Public risk plan.",
                payload_ref="MSG-RISK-1",
                metadata={"public_reasoning": {"kind": "plan"}},
            ))
            raise RuntimeError("stop after observable event")

    ProductionRiskExecutor(loop_factory=NarratingLoop).run(
        case_package=package,
        intake=intake,
        finance_assessment=finance.assessment,
        source_documents=documents,
        source_workbook="Team Pack",
        observability_sink=observed_raw.append,
    )

    assert observed_raw[0].payload_ref == "MSG-RISK-1"
    assert observed_raw[-1].kind == "blocked"
    assert observed_raw[-1].metadata["diagnostic"]["error_code"] == "RISK_AGENT_EXECUTION_FAILED"


def test_deadline_revision_enters_risk_controls_and_versions_assessment():
    intake, package, documents = build_ready_finance_input()
    finance = FinanceAssessment(
        artifact_id=f"{intake.case_id}:finance:v1",
        produced_by="test",
        evidence_refs=["EVD-001", "09_CASHFLOW"],
        summary="Validated Finance Assessment.",
        calculation={
            "periods": [],
            "peak_funding_gap": 10,
            "lowest_cash_period": "2026-08",
        },
    )
    assembly = assemble_risk_input(
        intake,
        package,
        finance,
        source_blocks_from_documents(documents),
        source_workbook="Team Pack",
        revision_number=2,
        confirmed_changes=[
            FactChange(
                change_type="deadline_change",
                field="deadline_days",
                before=0,
                after=14,
                unit="days",
                source_refs=["CRISIS-004"],
            )
        ],
    )

    assert assembly.ready_input is not None
    _payload, assessment = MiniMaxRiskToolLoop._risk_controls(assembly.ready_input)
    assert assessment.artifact_id == "CASE-001:risk:v2"
    assert "LATE_DELIVERY_PENALTY" in assessment.rule_codes
    assert "CRISIS-004" in assessment.evidence_refs
