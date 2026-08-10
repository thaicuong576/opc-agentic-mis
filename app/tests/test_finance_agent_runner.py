from pathlib import Path

from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.agents.finance.runner import FinanceAgentRunner
from opc_mis.contracts import CaseIntake, EvidenceBlock, SourceLocation
from opc_mis.repository import WorkbookRepository
from opc_mis.workspace import CaseFacts


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def _ready_input():
    intake = CaseIntake(
        case_id="FINANCE-RUNNER-CON-004",
        request_type="performance_bond_request",
        requested_action="assess_bond",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="benchmark",
    )
    block = EvidenceBlock(
        evidence_id="EVD-RUNNER-0001",
        document_id="DOC-RUNNER",
        content_type="text",
        content="Submitted contract appendix.",
        source_location=SourceLocation(line_start=1, line_end=1),
        sensitivity_class="confidential",
        masked_preview="Submitted contract appendix.",
    )
    assembly = assemble_finance_input(
        intake,
        [block],
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )
    assert assembly.ready_input is not None
    return assembly.ready_input


def test_runner_emits_tool_result_before_completed_finance_assessment():
    result = FinanceAgentRunner().run(_ready_input())

    assert [event.kind for event in result.events] == [
        "read", "fact", "tool", "finding", "artifact", "handoff",
    ]
    assert result.assessment is not None
    assert result.assessment.calculation is not None
    assert result.assessment.calculation["peak_funding_gap"] >= 0
    assert result.blocked_reason is None


def test_runner_blocks_and_emits_no_handoff_when_calculator_cannot_run():
    ready_input = _ready_input()
    ready_input.workspace.facts = CaseFacts(
        contract_value=None,
        opening_cash=ready_input.workspace.facts.opening_cash,
        reserve_threshold=ready_input.workspace.facts.reserve_threshold,
        payment_schedule=ready_input.workspace.facts.payment_schedule,
        delivery_cost_schedule=ready_input.workspace.facts.delivery_cost_schedule,
    )

    result = FinanceAgentRunner().run(ready_input)

    assert result.assessment is None
    assert result.blocked_reason is not None
    assert [event.kind for event in result.events][-1] == "blocked"
    assert "handoff" not in [event.kind for event in result.events]

