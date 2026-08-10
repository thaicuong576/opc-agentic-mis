import pytest

from opc_mis.workspace import (
    CaseFacts,
    CaseWorkspace,
    EvidenceLink,
    TeamPackContext,
    WorkspaceBlocked,
)


def ready_workspace(**fact_overrides):
    fact_values = {
        "contract_value": 4_200_000_000,
        "opening_cash": 300_000_000,
        "reserve_threshold": 550_000_000,
        "payment_schedule": [{"period": "2026-09", "amount": 1_600_000_000}],
        "delivery_cost_schedule": [{"period": "2026-08", "amount": 1_216_000_000}],
    }
    fact_values.update(fact_overrides)
    facts = CaseFacts(
        **fact_values,
    )
    return CaseWorkspace(
        case_id="finals-baseline-20-provinces",
        facts=facts,
        evidence_links=[EvidenceLink(field="contract_value", evidence_ref="04_CONTRACTS:CON-004")],
        team_pack_context=TeamPackContext(source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"),
    )


def test_workspace_blocks_finance_when_opening_cash_is_absent():
    workspace = ready_workspace(opening_cash=None)

    with pytest.raises(WorkspaceBlocked, match="opening_cash"):
        workspace.require_financial_drivers()


def test_workspace_accepts_explicit_financial_drivers():
    workspace = ready_workspace()

    workspace.require_financial_drivers()

    assert workspace.facts.contract_value == 4_200_000_000
