from opc_mis.agents.decision.contracts import DecisionInputAssembly, DecisionInputIssue, DecisionReadyInput
from opc_mis.artifacts import FinanceAssessment, RiskAssessment
from opc_mis.contracts import CaseIntake, CasePackage, EvidenceBlock
from opc_mis.workspace_adapter import build_case_workspace


def assemble_decision_input(intake: CaseIntake, case_package: CasePackage, finance_assessment: FinanceAssessment,
                            risk_assessment: RiskAssessment, submission_blocks: list[EvidenceBlock], *, source_workbook: str,
                            revision_id: str = "REV-BASELINE", decision_version: int = 1,
                            confirmed_changes: list[dict] | None = None) -> DecisionInputAssembly:
    if not submission_blocks:
        return DecisionInputAssembly(issues=[DecisionInputIssue(code="missing_authorised_decision_source", summary="Decision cannot start because no authorised submitted evidence blocks are attached to this run.")])
    if not finance_assessment.evidence_refs or not risk_assessment.evidence_refs:
        return DecisionInputAssembly(issues=[DecisionInputIssue(code="missing_upstream_assessment_evidence", summary="Decision cannot start without cited Finance and Risk assessments.", evidence_refs=[*finance_assessment.evidence_refs, *risk_assessment.evidence_refs])])
    workspace = build_case_workspace(case_package, source_workbook=source_workbook)
    direct_decision_sheets = {
        "10_CREDIT_PROFILE",
        "11_BANK_PRODUCTS",
        "12_API_CATALOG",
    }
    direct_refs = [
        link.evidence_ref
        for link in workspace.evidence_links
        if link.evidence_ref.split(":", 1)[0] in direct_decision_sheets
    ]
    refs = [
        finance_assessment.artifact_id,
        risk_assessment.artifact_id,
        *direct_refs,
    ]
    return DecisionInputAssembly(ready_input=DecisionReadyInput(
        intake=intake, case_package=case_package, finance_assessment=finance_assessment, risk_assessment=risk_assessment,
        workspace=workspace, submission_blocks=submission_blocks,
        submission_evidence_ids=[block.evidence_id for block in submission_blocks], decision_context_refs=list(dict.fromkeys(refs)),
        revision_id=revision_id, decision_version=decision_version,
        confirmed_changes=confirmed_changes or [],
    ))
