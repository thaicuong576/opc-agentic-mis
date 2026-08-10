"""Build a transient, evidence-bounded input for Finance assessment."""
from __future__ import annotations

from opc_mis.agents.finance.contracts import (
    FinanceInputAssembly,
    FinanceInputIssue,
    FinanceReadyInput,
)
from opc_mis.contracts import CaseIntake, EvidenceBlock
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository
from opc_mis.workspace_adapter import build_case_workspace


def _source_documents(blocks: list[EvidenceBlock]) -> list[dict]:
    by_document: dict[str, list[EvidenceBlock]] = {}
    for block in blocks:
        by_document.setdefault(block.document_id, []).append(block)
    return [
        {
            "document_id": document_id,
            "blocks": [block.model_dump(mode="json") for block in document_blocks],
        }
        for document_id, document_blocks in by_document.items()
    ]


def assemble_finance_input(
    intake: CaseIntake,
    submission_blocks: list[EvidenceBlock],
    repository: WorkbookRepository,
    *,
    source_workbook: str,
) -> FinanceInputAssembly:
    """Return a ready Finance context or pre-run issues without persistence."""
    match_result = resolve_match(intake, repository)
    package = build_case_package(
        intake,
        repository,
        match_result,
        source_documents=_source_documents(submission_blocks),
        source_workbook=source_workbook,
    )
    workspace = build_case_workspace(package, source_workbook=source_workbook)
    issues = [
        FinanceInputIssue(
            code="missing_critical_finance_driver",
            summary=driver.reason,
            evidence_refs=[link.evidence_ref for link in workspace.evidence_links if link.field == driver.field],
        )
        for driver in workspace.missing_drivers
    ]
    if workspace.conflicts:
        issues.extend(
            FinanceInputIssue(
                code="unresolved_finance_conflict",
                summary=conflict.detail,
                evidence_refs=conflict.evidence_refs,
            )
            for conflict in workspace.conflicts
            if conflict.blocking
        )
    if issues:
        return FinanceInputAssembly(issues=issues)
    return FinanceInputAssembly(
        ready_input=FinanceReadyInput(
            intake=intake,
            case_package=package,
            workspace=workspace,
            submission_blocks=submission_blocks,
            submission_evidence_ids=[block.evidence_id for block in submission_blocks],
            team_pack_evidence_refs=[link.evidence_ref for link in workspace.evidence_links],
        )
    )
