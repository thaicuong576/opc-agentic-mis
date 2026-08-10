"""Transient raw-dossier preparation for Finance rehearsal runs.

This is deliberately separate from the persisted operator workflow.  It lets
the developer rehearse the same security-review and normalisation boundary
without creating a Case, draft, document record, or snapshot.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError

from opc_mis.agents.finance.contracts import FinanceInputAssembly, FinanceInputIssue
from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.benchmark_dossiers import BenchmarkDossier
from opc_mis.contracts import CaseIntake, NormalizedIntakeDraft, RawCaseSubmission
from opc_mis.intake_normalization import normalize_case_submission
from opc_mis.intake_readiness import evaluate_intake_readiness
from opc_mis.repository import WorkbookRepository
from opc_mis.security_review import build_security_review


class _TransientNormalizationStore:
    """The normalizer's minimal store contract, intentionally with no writes."""

    @staticmethod
    def next_draft_version(_case_id: str) -> int:
        return 1

    @staticmethod
    def save_draft(_draft: dict[str, Any]) -> None:
        return None

    @staticmethod
    def update_case_status(_case_id: str, _status: str) -> None:
        return None


class FinanceRehearsalPreparation(BaseModel):
    case_key: str
    normalized_draft: NormalizedIntakeDraft
    finance_input: FinanceInputAssembly
    persisted: bool = False
    document_count: int = Field(ge=1)


def _transient_case(case_key: str) -> RawCaseSubmission:
    return RawCaseSubmission(
        case_submission_id=f"REHEARSAL-{case_key.upper()}",
        case_title="Finance rehearsal",
        request_type="",
        requested_action="",
        customer_hint="",
        created_by="developer",
        created_at=datetime.now(timezone.utc),
    )


def _documents_for_security_review(dossier: BenchmarkDossier) -> list[dict[str, Any]]:
    return [
        {
            "document_id": document.document_id,
            "filename": document.filename,
            "mime_type": document.mime_type,
            # Benchmark manifests intentionally model files, not an operator's
            # manual classification. "other" is an honest fallback required by
            # the normalizer's attached-document provenance contract.
            "document_role": "other",
            "sha256": "",
            "extraction_status": "extracted" if document.blocks else "extraction_failed",
            "blocks": [block.model_dump(mode="json") for block in document.blocks],
        }
        for document in dossier.documents
    ]


def prepare_finance_rehearsal(
    dossier: BenchmarkDossier,
    *,
    repository: WorkbookRepository,
    source_workbook: str,
    workbook: str | Path,
    normalizer: Callable[..., NormalizedIntakeDraft] = normalize_case_submission,
) -> FinanceRehearsalPreparation:
    """Safely normalize a raw benchmark dossier in memory before Finance assembly."""
    case = _transient_case(dossier.case_key)
    documents = _documents_for_security_review(dossier)
    review, token_mapping = build_security_review(
        case=case,
        documents=documents,
        workbook=workbook,
        qwen=None,
    )
    draft = normalizer(
        case,
        documents,
        store=_TransientNormalizationStore(),
        safe_payload=review.safe_intake_payload,
        internal_token_mapping=token_mapping,
    )
    readiness = evaluate_intake_readiness(
        draft.normalized_intake,
        documents=documents,
        evidence_map=draft.evidence_map,
        conflicting_fields=draft.conflicting_fields,
    )
    draft = draft.model_copy(update={"readiness": readiness})
    try:
        intake = CaseIntake.model_validate(draft.normalized_intake.model_dump())
    except ValidationError as error:
        finance_input = FinanceInputAssembly(issues=[FinanceInputIssue(
            code="normalized_intake_invalid",
            summary="Normalized intake cannot enter Finance assessment yet.",
            evidence_refs=[],
        )])
    else:
        blocks = [block for document in dossier.documents for block in document.blocks]
        finance_input = assemble_finance_input(
            intake,
            blocks,
            repository,
            source_workbook=source_workbook,
        )
    return FinanceRehearsalPreparation(
        case_key=dossier.case_key,
        normalized_draft=draft,
        finance_input=finance_input,
        document_count=len(documents),
    )
