from types import SimpleNamespace

import pandas as pd

from opc_mis.agents.finance.production import (
    ProductionFinanceExecutor,
    assemble_from_gated_package,
    source_blocks_from_documents,
)
from opc_mis.agents.finance.events import FinanceAgentEvent
from opc_mis.agents.finance.live_loop import MiniMaxFinanceToolLoop
from opc_mis.agents.finance.runner import FinanceAgentRunner
from opc_mis.case_revisions import FactChange
from opc_mis.contracts import CaseIntake
from opc_mis.finance_tools import calculate_project_cashflow
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository


def build_ready_finance_input():
    repository = WorkbookRepository.from_frames({
        "03_CUSTOMERS": pd.DataFrame([{"customer_id": "CUS-001", "customer_name": "Example", "customer_type": "SME"}]),
        "04_CONTRACTS": pd.DataFrame([{"contract_id": "CON-001", "customer_id": "CUS-001", "contract_value": 100, "gross_margin": 0.2, "payment_terms": "30 days"}]),
        "06_ORDERS": pd.DataFrame([{"order_id": "ORD-001", "contract_id": "CON-001", "customer_id": "CUS-001", "due_date": "2026-08-31", "order_revenue": 100, "estimated_cost": 60}]),
        "07_INVOICES": pd.DataFrame([{"invoice_id": "INV-001", "order_id": "ORD-001", "customer_id": "CUS-001", "invoice_amount": 100}]),
        "09_CASHFLOW": pd.DataFrame([{"month": "2026-08", "expected_cash_in": 100, "expected_cash_out": 80, "cash_reserve_minimum": 10, "projected_closing_cash": 20}]),
    })
    intake = CaseIntake(
        case_id="CASE-001", request_type="review", requested_action="review",
        customer_id="CUS-001", contract_id="CON-001", submission_channel="raw_document_flow",
    )
    package = build_case_package(intake, repository, match_result=resolve_match(intake, repository), source_documents=[])
    documents = [{"document_id": "DOC-001", "blocks": [{
        "evidence_id": "EVD-001", "document_id": "DOC-001", "content_type": "text", "content": "Approved submitted evidence.",
        "source_location": {"line_start": 1, "line_end": 1}, "sensitivity_class": "confidential", "masked_preview": "Approved evidence.",
    }]}]
    return intake, package, documents


def test_source_blocks_from_documents_uses_only_declared_evidence_blocks():
    blocks = source_blocks_from_documents([
        {
            "document_id": "DOC-001",
            "blocks": [{
                "evidence_id": "EVD-001",
                "document_id": "DOC-001",
                "content_type": "text",
                "content": "safe server-side content",
                "source_location": {"line_start": 1, "line_end": 1},
                "sensitivity_class": "confidential",
                "masked_preview": "safe preview",
            }],
        },
        {"document_id": "DOC-IGNORED", "filename": "not-an-evidence-container"},
    ])

    assert [block.evidence_id for block in blocks] == ["EVD-001"]
    assert blocks[0].document_id == "DOC-001"


def test_provider_boot_failure_is_projected_as_a_safe_semantic_activity():
    intake, package, documents = build_ready_finance_input()
    observed = []
    diagnostics = []

    class FailingLoop:
        def run(self, *_args, **_kwargs):
            raise RuntimeError("provider unavailable")

    result = ProductionFinanceExecutor(loop_factory=FailingLoop).run(
        case_package=package,
        intake=intake,
        source_documents=documents,
        source_workbook="Team Pack",
        activity_sink=observed.append,
        observability_sink=diagnostics.append,
    )

    assert result.assessment is None
    assert result.finance_output.status == "need_more_data"
    assert any(activity.activity_id == "finance.assessment" and activity.status == "blocked" for activity in observed)
    assert diagnostics[-1].kind == "blocked"
    assert diagnostics[-1].metadata["diagnostic"]["error_code"] == "FINANCE_AGENT_EXECUTION_FAILED"
    assert diagnostics[-1].payload_ref.startswith("ERR-")
    assert "provider unavailable" not in str(diagnostics[-1].model_dump())


def test_missing_finance_driver_is_projected_before_the_tool_loop_starts():
    intake, package, documents = build_ready_finance_input()
    observed = []

    result = ProductionFinanceExecutor().run(
        case_package=package.model_copy(update={"orders": []}),
        intake=intake,
        source_documents=documents,
        source_workbook="Team Pack",
        activity_sink=observed.append,
    )

    assert result.assessment is None
    assert result.blocked_reason == "No order revenue schedule exists in the Team Pack."
    assert [(activity.activity_id, activity.status) for activity in observed] == [("finance.input_validation", "blocked")]


def test_finance_production_forwards_raw_safe_observability_separately() -> None:
    intake, package, documents = build_ready_finance_input()
    observed_raw = []

    class NarratingLoop:
        def run(self, _ready_input, *, event_sink):
            event_sink(FinanceAgentEvent(
                kind="narration",
                summary="Public finance plan.",
                payload_ref="MSG-FIN-1",
                metadata={"public_reasoning": {"kind": "plan"}},
            ))
            raise RuntimeError("stop after observable event")

    ProductionFinanceExecutor(loop_factory=NarratingLoop).run(
        case_package=package,
        intake=intake,
        source_documents=documents,
        source_workbook="Team Pack",
        observability_sink=observed_raw.append,
    )

    assert observed_raw[0].payload_ref == "MSG-FIN-1"
    assert observed_raw[-1].kind == "blocked"
    assert observed_raw[-1].metadata["diagnostic"]["error_code"] == "FINANCE_AGENT_EXECUTION_FAILED"


def test_revision_finance_input_applies_confirmed_change_and_versions_artifact():
    intake, package, documents = build_ready_finance_input()
    prepared = assemble_from_gated_package(
        case_package=package,
        intake=intake,
        source_documents=documents,
        source_workbook="Team Pack",
        revision_number=2,
        confirmed_changes=[
            FactChange(
                change_type="payment_change",
                field="payment_terms",
                before="Net 30",
                after="Net 60",
                unit="text",
                    source_refs=[
                        "CRISIS-001",
                        "FOUNDER-CONFIRMED:payment_scope:all",
                    ],
            )
        ],
    )

    assert prepared.ready_input is not None
    assert prepared.ready_input.workspace.version == 2
    assert prepared.ready_input.workspace.facts.payment_schedule[0].period == "2026-09"
    result = FinanceAgentRunner().run(prepared.ready_input)
    assert result.assessment is not None
    assert result.assessment.artifact_id == "CASE-001:finance:v2"
    assert "CRISIS-001" in result.assessment.evidence_refs


def test_cost_revision_recalculates_margin_in_the_finance_assessment() -> None:
    intake, package, documents = build_ready_finance_input()
    prepared = assemble_from_gated_package(
        case_package=package,
        intake=intake,
        source_documents=documents,
        source_workbook="Team Pack",
        revision_number=2,
        confirmed_changes=[
            FactChange(
                change_type="cost_change",
                field="cost_change_vnd",
                before=0,
                after=15,
                unit="VND",
                source_refs=["CRISIS-COST-001"],
            )
        ],
    )

    assert prepared.ready_input is not None
    assessment = MiniMaxFinanceToolLoop._deterministic_assessment(
        prepared.ready_input,
        calculate_project_cashflow(
            prepared.ready_input.workspace.facts,
            prepared.ready_input.workspace.team_pack_context,
        ),
    )
    rr003 = next(
        item for item in assessment.rule_evaluations
        if item.rule_id == "RR-003"
    )
    assert rr003.raw_value == 0.25
    assert rr003.score == 3
    assert assessment.payload["finance_metrics"]["gross_margin"] == 0.25
    assert assessment.payload["finance_metrics"]["gross_margin_basis"] == "scheduled_scope"
