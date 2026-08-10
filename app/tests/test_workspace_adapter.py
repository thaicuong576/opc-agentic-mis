from pathlib import Path

from opc_mis.contracts import CaseIntake
from opc_mis.finance_tools import calculate_project_cashflow
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository
from opc_mis.workspace_adapter import build_case_workspace


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def test_workspace_is_derived_only_from_matched_team_pack_records():
    repository = WorkbookRepository.from_excel(WORKBOOK)
    intake = CaseIntake(
        case_id="WORKSPACE-CON-004",
        request_type="performance_bond_request",
        requested_action="assess_bond",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="benchmark",
        attached_documents=["contract_scan"],
    )
    package = build_case_package(intake, repository, resolve_match(intake, repository))

    workspace = build_case_workspace(package, source_workbook=WORKBOOK.name)

    assert workspace.facts.contract_value == 4_200_000_000
    assert workspace.facts.payment_schedule
    assert workspace.facts.delivery_cost_schedule
    assert workspace.facts.opening_cash is not None
    assert workspace.facts.reserve_threshold == 550_000_000
    assert {link.evidence_ref for link in workspace.evidence_links} >= {
        "04_CONTRACTS:CON-004",
        "06_ORDERS:ORD-005",
        "06_ORDERS:ORD-006",
        "09_CASHFLOW:2026-06",
    }
    assert workspace.missing_drivers == []
    assert workspace.team_pack_context.cashflow_baseline_scope == "includes_reconciled_orders"
    assert workspace.team_pack_context.reconciled_payment_periods == ["2026-09", "2026-11"]
    assert workspace.team_pack_context.reconciled_scheduled_value == 3_100_000_000

    result = calculate_project_cashflow(workspace.facts, workspace.team_pack_context)
    assert result.peak_funding_gap == 710_000_000
    assert result.lowest_cash_period == "2026-06"
    assert len(result.scenarios) == 1

