"""Test-only provenance contracts for finals benchmark dossiers.

This module audits submitted facts against the immutable Team Pack.  It is
deliberately not imported by the runtime dossier loader, so provenance and
expected outcomes cannot leak into agent context.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

from opc_mis.repository import WorkbookRepository


class ClaimSource(BaseModel):
    sheet: str = Field(min_length=1)
    record: str = Field(min_length=1)
    field: str = Field(min_length=1)


class DossierClaim(BaseModel):
    claim_id: str = Field(min_length=1)
    claim_type: Literal["team_pack_fact", "derived_fact", "narrative"]
    value: Any
    sources: list[ClaimSource] = Field(default_factory=list)
    derivation: Literal["sum", "difference", "product", "percent_of"] | None = None


class DossierProvenance(BaseModel):
    case_key: str = Field(min_length=1)
    claims: list[DossierClaim] = Field(min_length=1)


class ClaimAudit(BaseModel):
    claim_id: str
    status: Literal[
        "verified",
        "narrative",
        "missing_source",
        "missing_record",
        "mismatch",
        "invalid_derivation",
    ]
    expected: Any = None
    actual: Any = None
    message: str = ""


class ProvenanceAudit(BaseModel):
    case_key: str
    passed: bool
    claims: list[ClaimAudit]


def load_dossier_provenance(dossier_path: str | Path) -> DossierProvenance:
    path = Path(dossier_path).resolve()
    payload = json.loads((path / "provenance.json").read_text(encoding="utf-8"))
    provenance = DossierProvenance.model_validate(payload)
    if provenance.case_key != path.name:
        raise ValueError("Provenance case_key must match dossier folder name.")
    return provenance


def _normalise_scalar(value: Any) -> Any:
    if value is None or (not isinstance(value, (str, list, dict)) and pd.isna(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _source_value(source: ClaimSource, repository: WorkbookRepository) -> tuple[bool, Any]:
    frame = repository.get_sheet(source.sheet)
    if frame.empty or source.field not in frame.columns:
        return False, None
    record = str(source.record).strip()
    mask = frame.apply(
        lambda column: column.map(lambda value: str(_normalise_scalar(value)).strip() == record)
    ).any(axis=1)
    matches = frame[mask]
    if len(matches) != 1:
        return False, None
    return True, _normalise_scalar(matches.iloc[0][source.field])


def _derive(name: str | None, values: list[Any]) -> tuple[bool, Any]:
    try:
        numbers = [float(value) for value in values]
    except (TypeError, ValueError):
        return False, None
    if name == "sum":
        return True, sum(numbers)
    if name == "difference" and len(numbers) == 2:
        return True, numbers[0] - numbers[1]
    if name == "product" and numbers:
        return True, math.prod(numbers)
    if name == "percent_of" and len(numbers) == 2:
        return True, numbers[0] * numbers[1] / 100
    return False, None


def _equal(left: Any, right: Any) -> bool:
    left = _normalise_scalar(left)
    right = _normalise_scalar(right)
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-9)
    return left == right


def audit_dossier_provenance(
    dossier_path: str | Path,
    repository: WorkbookRepository,
) -> ProvenanceAudit:
    provenance = load_dossier_provenance(dossier_path)
    results: list[ClaimAudit] = []
    for claim in provenance.claims:
        if claim.claim_type == "narrative":
            results.append(ClaimAudit(claim_id=claim.claim_id, status="narrative"))
            continue
        if not claim.sources:
            results.append(
                ClaimAudit(
                    claim_id=claim.claim_id,
                    status="missing_source",
                    actual=claim.value,
                    message="Every factual claim requires at least one Team Pack source.",
                )
            )
            continue

        found_values: list[Any] = []
        missing = False
        for source in claim.sources:
            found, value = _source_value(source, repository)
            if not found:
                missing = True
                break
            found_values.append(value)
        if missing:
            results.append(
                ClaimAudit(
                    claim_id=claim.claim_id,
                    status="missing_record",
                    actual=claim.value,
                    message="A cited Team Pack sheet, record, or field was not uniquely resolvable.",
                )
            )
            continue

        if claim.claim_type == "team_pack_fact":
            expected = found_values[0] if len(found_values) == 1 else found_values
        else:
            valid, expected = _derive(claim.derivation, found_values)
            if not valid:
                results.append(
                    ClaimAudit(
                        claim_id=claim.claim_id,
                        status="invalid_derivation",
                        actual=claim.value,
                    )
                )
                continue
        status = "verified" if _equal(expected, claim.value) else "mismatch"
        results.append(
            ClaimAudit(
                claim_id=claim.claim_id,
                status=status,
                expected=expected,
                actual=claim.value,
            )
        )

    return ProvenanceAudit(
        case_key=provenance.case_key,
        passed=all(result.status in {"verified", "narrative"} for result in results),
        claims=results,
    )
