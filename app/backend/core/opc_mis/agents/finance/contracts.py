"""Contracts for the bounded Finance Agent input layer."""
from __future__ import annotations

from pydantic import BaseModel, Field

from opc_mis.contracts import CaseIntake, CasePackage, EvidenceBlock
from opc_mis.workspace import CaseWorkspace


class FinanceInputIssue(BaseModel):
    code: str
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)


class FinanceReadyInput(BaseModel):
    intake: CaseIntake
    case_package: CasePackage
    workspace: CaseWorkspace
    submission_blocks: list[EvidenceBlock] = Field(default_factory=list)
    submission_evidence_ids: list[str] = Field(default_factory=list)
    team_pack_evidence_refs: list[str] = Field(default_factory=list)
    artifact_version: int = Field(default=1, ge=1)

    def safe_snapshot(self) -> dict:
        """Return retrievable case context without any document block content."""
        return {
            "intake": {
                "case_id": self.intake.case_id,
                "request_type": self.intake.request_type,
                "requested_action": self.intake.requested_action,
                "submission_channel": self.intake.submission_channel,
            },
            "submission_evidence_ids": list(self.submission_evidence_ids),
            "team_pack_evidence_refs": list(self.team_pack_evidence_refs),
            "workspace_facts": self.workspace.facts.model_dump(mode="json"),
            "workspace_evidence_links": [
                link.model_dump(mode="json") for link in self.workspace.evidence_links
            ],
            "source_workbook": self.workspace.team_pack_context.source_workbook,
            "team_pack_related_records": list(self.workspace.team_pack_context.related_records),
        }


class FinanceInputAssembly(BaseModel):
    ready_input: FinanceReadyInput | None = None
    issues: list[FinanceInputIssue] = Field(default_factory=list)
