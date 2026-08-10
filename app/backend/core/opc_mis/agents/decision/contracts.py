from pydantic import BaseModel, Field

from opc_mis.artifacts import FinanceAssessment, RiskAssessment
from opc_mis.contracts import CaseIntake, CasePackage, EvidenceBlock
from opc_mis.workspace import CaseWorkspace


class DecisionInputIssue(BaseModel):
    code: str
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)


class DecisionReadyInput(BaseModel):
    intake: CaseIntake
    case_package: CasePackage
    finance_assessment: FinanceAssessment
    risk_assessment: RiskAssessment
    workspace: CaseWorkspace
    submission_blocks: list[EvidenceBlock] = Field(default_factory=list)
    submission_evidence_ids: list[str] = Field(default_factory=list)
    decision_context_refs: list[str] = Field(default_factory=list)
    revision_id: str = "REV-BASELINE"
    decision_version: int = Field(default=1, ge=1)
    confirmed_changes: list[dict] = Field(default_factory=list)


class DecisionInputAssembly(BaseModel):
    ready_input: DecisionReadyInput | None = None
    issues: list[DecisionInputIssue] = Field(default_factory=list)
