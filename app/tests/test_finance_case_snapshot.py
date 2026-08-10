from pathlib import Path

from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.contracts import CaseIntake, EvidenceBlock, SourceLocation
from opc_mis.persistence import SQLitePersistenceStore
from opc_mis.repository import WorkbookRepository


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def _ready_input():
    intake = CaseIntake(
        case_id="FINANCE-SNAPSHOT-CON-004",
        request_type="performance_bond_request",
        requested_action="assess_bond",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="benchmark",
    )
    block = EvidenceBlock(
        evidence_id="EVD-SNAPSHOT-0001",
        document_id="DOC-SNAPSHOT",
        content_type="text",
        content="Raw submitted contract content must never enter the persisted snapshot.",
        source_location=SourceLocation(line_start=1, line_end=1),
        sensitivity_class="confidential",
        masked_preview="Safe summary of submitted contract evidence.",
    )
    result = assemble_finance_input(
        intake,
        [block],
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )
    assert result.ready_input is not None
    return result.ready_input


def test_ready_input_is_persisted_only_when_a_case_run_snapshot_is_saved(tmp_path):
    store = SQLitePersistenceStore(tmp_path / "runtime.db")

    assert store.get_finance_input_snapshot("CASE-1", "RUN-1") is None
    store.save_finance_input_snapshot("CASE-1", "RUN-1", _ready_input().safe_snapshot())

    snapshot = store.get_finance_input_snapshot("CASE-1", "RUN-1")
    assert snapshot is not None
    assert snapshot["case_id"] == "CASE-1"
    assert snapshot["run_id"] == "RUN-1"
    assert snapshot["submission_evidence_ids"] == ["EVD-SNAPSHOT-0001"]


def test_snapshot_omits_raw_document_content_and_token_mapping(tmp_path):
    store = SQLitePersistenceStore(tmp_path / "runtime.db")

    store.save_finance_input_snapshot("CASE-1", "RUN-1", _ready_input().safe_snapshot())

    snapshot = store.get_finance_input_snapshot("CASE-1", "RUN-1")
    serialized = str(snapshot)
    assert "Raw submitted contract content" not in serialized
    assert "token_mapping" not in serialized

