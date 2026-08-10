from pathlib import Path

from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.contracts import CaseIntake, EvidenceBlock, SourceLocation
from opc_mis.repository import WorkbookRepository


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def _submission_block() -> EvidenceBlock:
    return EvidenceBlock(
        evidence_id="EVD-SUB-0001",
        document_id="DOC-CONTRACT",
        content_type="text",
        content="Submitted contract appendix identifies the requested performance bond.",
        source_location=SourceLocation(line_start=1, line_end=1),
        sensitivity_class="confidential",
        masked_preview="Submitted contract appendix identifies the requested performance bond.",
    )


def _intake(*, contract_id: str = "CON-004") -> CaseIntake:
    return CaseIntake(
        case_id="FINANCE-INPUT-CON-004",
        request_type="performance_bond_request",
        requested_action="assess_bond",
        customer_id="CUS-005",
        contract_id=contract_id,
        submission_channel="benchmark",
        attached_documents=["contract_appendix.docx"],
    )


def test_assembler_returns_ready_input_with_required_team_pack_drivers():
    result = assemble_finance_input(
        _intake(),
        [_submission_block()],
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )

    assert result.ready_input is not None
    assert result.issues == []
    assert result.ready_input.workspace.facts.contract_value == 4_200_000_000
    assert result.ready_input.workspace.facts.opening_cash is not None
    assert result.ready_input.workspace.facts.reserve_threshold == 550_000_000
    assert result.ready_input.submission_evidence_ids == ["EVD-SUB-0001"]
    assert "04_CONTRACTS:CON-004" in result.ready_input.team_pack_evidence_refs


def test_assembler_returns_missing_driver_issue_without_ready_input():
    result = assemble_finance_input(
        _intake(contract_id="CON-404"),
        [_submission_block()],
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )

    assert result.ready_input is None
    assert {issue.code for issue in result.issues} >= {"missing_critical_finance_driver"}

