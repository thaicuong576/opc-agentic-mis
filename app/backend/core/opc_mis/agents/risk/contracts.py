from __future__ import annotations

from pydantic import BaseModel, Field

from opc_mis.artifacts import FinanceAssessment
from opc_mis.contracts import CaseIntake, CasePackage, EvidenceBlock
from opc_mis.workspace import CaseWorkspace


class RiskInputIssue(BaseModel):
    code: str
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)


class RiskReadyInput(BaseModel):
    intake: CaseIntake
    case_package: CasePackage
    finance_assessment: FinanceAssessment
    workspace: CaseWorkspace
    submission_blocks: list[EvidenceBlock] = Field(default_factory=list)
    submission_evidence_ids: list[str] = Field(default_factory=list)
    team_pack_evidence_refs: list[str] = Field(default_factory=list)
    artifact_version: int = Field(default=1, ge=1)


class RiskInputAssembly(BaseModel):
    ready_input: RiskReadyInput | None = None
    issues: list[RiskInputIssue] = Field(default_factory=list)
