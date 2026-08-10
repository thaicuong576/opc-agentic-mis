from pathlib import Path
import json
import subprocess
import sys

from opc_mis.benchmark import (
    EvidenceRecordRef,
    TeamPackEvidenceMap,
    audit_team_pack,
    file_sha256,
    validate_team_pack_evidence_map,
)
from opc_mis.repository import WorkbookRepository


WORKBOOK = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"
)


def test_benchmark_map_uses_only_existing_team_pack_records():
    repository = WorkbookRepository.from_excel(WORKBOOK)
    mapping = TeamPackEvidenceMap(
        case_key="finals-baseline-20-provinces",
        workbook_sha256=file_sha256(WORKBOOK),
        records=[
            EvidenceRecordRef(sheet="04_CONTRACTS", record_id="CON-004", purpose="contract economics"),
            EvidenceRecordRef(sheet="06_ORDERS", record_id="ORD-005", purpose="delivery cost"),
            EvidenceRecordRef(sheet="10_CREDIT_PROFILE", record_id="CR-002", purpose="bond requirement"),
            EvidenceRecordRef(sheet="13_RISK_RULES", record_id="RR-002", purpose="reserve rule"),
        ],
    )

    validation = validate_team_pack_evidence_map(mapping, repository)

    assert validation.valid
    assert validation.missing_records == []


def test_benchmark_map_reports_missing_team_pack_record():
    repository = WorkbookRepository.from_excel(WORKBOOK)
    mapping = TeamPackEvidenceMap(
        case_key="invalid",
        workbook_sha256=file_sha256(WORKBOOK),
        records=[EvidenceRecordRef(sheet="04_CONTRACTS", record_id="CON-404", purpose="fictional contract")],
    )

    validation = validate_team_pack_evidence_map(mapping, repository)

    assert not validation.valid
    assert validation.missing_records == ["04_CONTRACTS:CON-404"]


def test_audit_hash_helper_observes_workbook_without_changing_it():
    before = file_sha256(WORKBOOK)

    inventory = audit_team_pack(WORKBOOK)

    assert file_sha256(WORKBOOK) == before
    assert inventory["workbook_sha256"] == before
    assert inventory["sheets"]["04_CONTRACTS"]["record_ids"] == [
        "CON-001",
        "CON-002",
        "CON-003",
        "CON-004",
        "CON-005",
    ]


def test_audit_script_writes_json_inventory_without_touching_workbook(tmp_path):
    before = file_sha256(WORKBOOK)
    output = tmp_path / "inventory.json"
    script = Path(__file__).resolve().parents[1] / "scripts" / "audit_team_pack_benchmark.py"

    result = subprocess.run(
        [sys.executable, str(script), "--workbook", str(WORKBOOK), "--output", str(output)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["workbook_sha256"] == before
    assert file_sha256(WORKBOOK) == before

