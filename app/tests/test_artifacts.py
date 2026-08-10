import pytest

from opc_mis.artifacts import FinanceAssessment
from opc_mis.workspace import CaseFacts, CaseWorkspace, TeamPackContext, WorkspaceBlocked


def workspace_without_artifacts():
    return CaseWorkspace(
        case_id="case-001",
        facts=CaseFacts(),
        team_pack_context=TeamPackContext(source_workbook="TeamPack.xlsx"),
    )


def test_workspace_blocks_risk_without_finance_artifact():
    workspace = workspace_without_artifacts()

    with pytest.raises(WorkspaceBlocked, match="FinanceAssessment"):
        workspace.require_artifact("finance_assessment")


def test_workspace_returns_registered_finance_artifact():
    workspace = workspace_without_artifacts()
    finance = FinanceAssessment(
        artifact_id="ART-FIN-001",
        produced_by="data_finance_agent",
        evidence_refs=["04_CONTRACTS:CON-004"],
        summary="Cashflow calculation completed.",
    )
    workspace.register_artifact(finance)

    assert workspace.require_artifact("finance_assessment") == finance
