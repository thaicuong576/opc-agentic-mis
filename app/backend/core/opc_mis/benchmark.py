"""Contracts for Team-Pack-mapped benchmark cases.

This module deliberately validates references against a read-only
``WorkbookRepository``.  It never produces or mutates Team Pack data.
"""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from opc_mis.repository import WorkbookRepository
from opc_mis.contracts import CaseIntake
from opc_mis.benchmark_dossiers import load_benchmark_dossier


class EvidenceRecordRef(BaseModel):
    sheet: str
    record_id: str
    purpose: str = Field(min_length=1)


class TeamPackEvidenceMap(BaseModel):
    case_key: str = Field(min_length=1)
    workbook_sha256: str = Field(min_length=64, max_length=64)
    records: list[EvidenceRecordRef] = Field(min_length=1)


class EvidenceMapValidation(BaseModel):
    valid: bool
    missing_records: list[str] = Field(default_factory=list)
    unsupported_sheets: list[str] = Field(default_factory=list)


class DecisionLedger(BaseModel):
    expected_terminal_state: Literal["decision_ready", "need_more_data", "approval_pending"]
    expected_recommendation: str
    expected_rule_codes: list[str] = Field(default_factory=list)
    expected_missing_driver_codes: list[str] = Field(default_factory=list)
    expected_artifacts: list[str] = Field(min_length=1)
    expected_metrics: dict[str, float | str] = Field(default_factory=dict)


class CrisisVariant(BaseModel):
    variant_id: str
    changed_facts: dict[str, object] = Field(min_length=1)


class BenchmarkCaseSpec(BaseModel):
    case_key: str = Field(min_length=1)
    scenario_type: Literal["decision_ready", "need_more_data", "approval_pending", "finals_baseline"]
    team_pack_evidence_map: TeamPackEvidenceMap
    decision_ledger: DecisionLedger
    crisis_variants: list[CrisisVariant] = Field(default_factory=list)

    @property
    def crisis_variant_count(self) -> int:
        return len(self.crisis_variants)


class BenchmarkPortfolio(BaseModel):
    schema_version: Literal["2.0"]
    cases: list[BenchmarkCaseSpec] = Field(min_length=1)

    def count_by_terminal_state(self, terminal_state: str) -> int:
        return sum(
            case.decision_ledger.expected_terminal_state == terminal_state
            for case in self.cases
            if case.scenario_type != "finals_baseline"
        )

    @property
    def finals_baseline(self) -> BenchmarkCaseSpec:
        return next(case for case in self.cases if case.scenario_type == "finals_baseline")


class PortfolioValidation(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)


_RECORD_ID_COLUMNS = {
    "03_CUSTOMERS": "customer_id",
    "04_CONTRACTS": "contract_id",
    "05_PRODUCTS": "service_id",
    "06_ORDERS": "order_id",
    "07_INVOICES": "invoice_id",
    "08_BANK_TXN": "txn_id",
    "09_CASHFLOW": "month",
    "10_CREDIT_PROFILE": "credit_case_id",
    "11_BANK_PRODUCTS": "bank_product_id",
    "12_API_CATALOG": "api_id",
    "13_RISK_RULES": "rule_id",
    "14_ALERTS": "alert_id",
    "15_AGENT_TASKS": "task_id",
    "17_CRISIS_CARD_TEMPLATE": "crisis_field",
}


def file_sha256(path: str | Path) -> str:
    """Return a content digest without changing the referenced file."""
    digest = sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_team_pack_evidence_map(
    mapping: TeamPackEvidenceMap,
    repository: WorkbookRepository,
) -> EvidenceMapValidation:
    """Confirm that every benchmark reference points to an actual Team Pack row."""
    missing_records: list[str] = []
    unsupported_sheets: list[str] = []
    for reference in mapping.records:
        id_column = _RECORD_ID_COLUMNS.get(reference.sheet)
        if not id_column:
            unsupported_sheets.append(reference.sheet)
            continue
        frame = repository.get_sheet(reference.sheet)
        if id_column not in frame.columns or not (frame[id_column].astype(str) == reference.record_id).any():
            missing_records.append(f"{reference.sheet}:{reference.record_id}")
    return EvidenceMapValidation(
        valid=not missing_records and not unsupported_sheets,
        missing_records=missing_records,
        unsupported_sheets=unsupported_sheets,
    )


def audit_team_pack(workbook_path: str | Path) -> dict[str, object]:
    """Create a serializable, read-only inventory for benchmark authors."""
    repository = WorkbookRepository.from_excel(workbook_path)
    sheets: dict[str, dict[str, object]] = {}
    for sheet_name, record_id_column in _RECORD_ID_COLUMNS.items():
        frame = repository.get_sheet(sheet_name)
        if frame.empty or record_id_column not in frame.columns:
            continue
        sheets[sheet_name] = {
            "record_id_column": record_id_column,
            "record_ids": frame[record_id_column].dropna().astype(str).tolist(),
            "record_count": len(frame),
        }
    return {
        "workbook_name": Path(workbook_path).name,
        "workbook_sha256": file_sha256(workbook_path),
        "sheets": sheets,
    }


def load_benchmark_portfolio(path: str | Path) -> BenchmarkPortfolio:
    return BenchmarkPortfolio.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_benchmark_case_inputs(path: str | Path, portfolio: BenchmarkPortfolio) -> dict[str, CaseIntake]:
    """Load the external benchmark inputs that accompany immutable Team Pack evidence."""
    input_path = Path(path).resolve()
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    expected = {case.case_key for case in portfolio.cases}
    if set(raw) != expected:
        raise ValueError("Benchmark case inputs must match the portfolio case keys exactly.")
    if all(isinstance(value, dict) and "submission_path" in value for value in raw.values()):
        inputs: dict[str, CaseIntake] = {}
        for case_key, entry in raw.items():
            if entry.get("case_key") != case_key:
                raise ValueError("Benchmark dossier index case_key must match its portfolio key.")
            dossier_path = (input_path.parent / str(entry["submission_path"])).resolve()
            inputs[case_key] = load_benchmark_dossier(dossier_path.parent, case_key).intake
    else:
        inputs = {case_key: CaseIntake.model_validate(value) for case_key, value in raw.items()}
    if any(item.submission_channel != "benchmark" for item in inputs.values()):
        raise ValueError("Benchmark case inputs must use submission_channel=benchmark.")
    return inputs


def validate_benchmark_portfolio(
    portfolio: BenchmarkPortfolio,
    repository: WorkbookRepository,
) -> PortfolioValidation:
    errors: list[str] = []
    for case in portfolio.cases:
        mapping = validate_team_pack_evidence_map(case.team_pack_evidence_map, repository)
        errors.extend(f"{case.case_key}: {item}" for item in mapping.missing_records)
        errors.extend(f"{case.case_key}: unsupported {item}" for item in mapping.unsupported_sheets)
        if not case.decision_ledger.expected_artifacts:
            errors.append(f"{case.case_key}: decision ledger has no artifacts")
    return PortfolioValidation(valid=not errors, errors=errors)
