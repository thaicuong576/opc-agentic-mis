from __future__ import annotations

from opc_mis.agents.risk.contracts import RiskInputAssembly, RiskInputIssue, RiskReadyInput
from opc_mis.artifacts import FinanceAssessment
from opc_mis.contracts import CaseIntake, CasePackage, EvidenceBlock
from opc_mis.workspace_adapter import build_case_workspace
from opc_mis.case_revisions import FactChange
from opc_mis.crisis_workspace import apply_crisis_changes


def assemble_risk_input(
    intake: CaseIntake,
    case_package: CasePackage,
    finance_assessment: FinanceAssessment,
    submission_blocks: list[EvidenceBlock],
    *,
    source_workbook: str,
    revision_number: int = 1,
    confirmed_changes: list[FactChange] | None = None,
) -> RiskInputAssembly:
    if not submission_blocks:
        return RiskInputAssembly(issues=[RiskInputIssue(
            code="missing_authorised_risk_source",
            summary="Risk cannot start because no authorised submitted evidence blocks are attached to this run.",
        )])
    calculation = finance_assessment.calculation or finance_assessment.payload.get("project_cashflow")
    if not calculation:
        return RiskInputAssembly(issues=[RiskInputIssue(
            code="missing_finance_calculation",
            summary="Risk cannot start without the validated Finance Assessment calculation.",
            evidence_refs=list(finance_assessment.evidence_refs),
        )])
    workspace = build_case_workspace(case_package, source_workbook=source_workbook)
    if confirmed_changes:
        workspace = apply_crisis_changes(
            workspace,
            confirmed_changes,
            revision_number=revision_number,
        )
    risk_refs = ["13_RISK_RULES", "14_ALERTS", *[link.evidence_ref for link in workspace.evidence_links]]
    return RiskInputAssembly(ready_input=RiskReadyInput(
        intake=intake,
        case_package=case_package,
        finance_assessment=finance_assessment,
        workspace=workspace,
        submission_blocks=submission_blocks,
        submission_evidence_ids=[block.evidence_id for block in submission_blocks],
        team_pack_evidence_refs=list(dict.fromkeys(risk_refs)),
        artifact_version=revision_number,
    ))
