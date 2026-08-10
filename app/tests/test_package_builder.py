import pandas as pd
from pathlib import Path

from opc_mis.contracts import CaseIntake
from opc_mis.masking import mask_case_package_for_llm
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository


def build_repository(include_credit_profile=True, include_cashflow=True, include_invoice=True):
    sheets = {
        "03_CUSTOMERS": pd.DataFrame(
            [
                {
                    "customer_id": "CUS-005",
                    "customer_name": "Customer 5",
                    "customer_type": "SME",
                    "province": "Dong Nai",
                    "industry": "Retail",
                    "strategic_value": "High",
                    "revenue_model": "Recurring",
                    "payment_reliability": "Medium",
                    "banking_fit_hint": "Working capital",
                }
            ]
        ),
        "04_CONTRACTS": pd.DataFrame(
            [
                {
                    "contract_id": "CON-004",
                    "customer_id": "CUS-005",
                    "start_date": "2026-06-01",
                    "end_date": "2026-12-31",
                    "status": "Draft",
                    "description": "Pilot rollout",
                    "contract_value": 420000000,
                    "gross_margin": 0.31,
                    "payment_terms": "30 days",
                }
            ]
        ),
        "06_ORDERS": pd.DataFrame(
            [
                {
                    "order_id": "ORD-001",
                    "contract_id": "CON-004",
                    "customer_id": "CUS-005",
                    "order_date": "2026-06-04",
                    "due_date": "2026-06-20",
                    "status": "Planned",
                    "service_id": "SVC-001",
                    "order_revenue": 200000000,
                    "estimated_cost": 140000000,
                    "delivery_note": "Ready for rollout",
                }
            ]
        ),
        "13_RISK_RULES": pd.DataFrame(
            [
                {
                    "rule_id": "RR-001",
                    "risk_type": "Reserve breach",
                    "trigger_condition": "projected_closing_cash < cash_reserve_minimum",
                    "severity": "High",
                    "required_action": "founder_approval",
                    "owner_agent": "risk_compliance_agent",
                }
            ]
        ),
        "08_BANK_TXN": pd.DataFrame(
            [
                {
                    "txn_id": "TXN-001",
                    "txn_date": "2026-06-06",
                    "bank": "VietinBank",
                    "account_id": "ACC-001",
                    "direction": "in",
                    "description": "Customer settlement",
                    "amount": 90000000,
                    "counterparty_id": "CUS-005",
                    "txn_status": "completed",
                    "transaction_risk_score": 12,
                },
                {
                    "txn_id": "TXN-006",
                    "txn_date": "2026-06-11",
                    "bank": "VietinBank",
                    "account_id": "ACC-HQ-001",
                    "direction": "out",
                    "description": "Company-level flagged transfer",
                    "amount": 460000000,
                    "counterparty_id": "OPC-001",
                    "txn_status": "completed",
                    "transaction_risk_score": 95,
                },
                {
                    "txn_id": "TXN-007",
                    "txn_date": "2026-06-12",
                    "bank": "VietinBank",
                    "account_id": "ACC-HQ-002",
                    "direction": "out",
                    "description": "Company-level flagged cash movement",
                    "amount": 510000000,
                    "counterparty_id": "OPC-001",
                    "txn_status": "completed",
                    "transaction_risk_score": 98,
                },
            ]
        ),
        "14_ALERTS": pd.DataFrame(
            [
                {
                    "alert_id": "AL-001",
                    "alert_date": "2026-06-05",
                    "alert_type": "cash_warning",
                    "related_record": "TXN-006,TXN-007",
                    "severity": "Critical",
                    "risk_score": 91,
                    "description": "Company-level critical anomaly linked to flagged transactions.",
                    "recommended_action": "Review working capital options",
                }
            ]
        ),
        "11_BANK_PRODUCTS": pd.DataFrame(
            [
                {
                    "bank_product_id": "BP-001",
                    "bank": "VietinBank",
                    "product_name": "Working capital line",
                    "target_segment": "SME",
                    "description": "Short-term cashflow support",
                    "annual_rate_or_fee": 0.12,
                    "processing_fee_rate": 0.01,
                    "collateral_ratio": 0.5,
                    "minimum_amount": 100000000,
                    "automation_level": "assisted",
                    "fit_note": "Strong fit for recurring retail customers",
                }
            ]
        ),
    }
    if include_invoice:
        sheets["07_INVOICES"] = pd.DataFrame(
            [
                {
                    "invoice_id": "INV-001",
                    "order_id": "ORD-001",
                    "customer_id": "CUS-005",
                    "issue_date": "2026-06-07",
                    "due_date": "2026-06-30",
                    "status": "Issued",
                    "invoice_amount": 200000000,
                    "paid_date": None,
                }
            ]
        )
    if include_cashflow:
        sheets["09_CASHFLOW"] = pd.DataFrame(
            [
                {
                    "month": "2026-06",
                    "expected_cash_in": 240000000,
                    "expected_cash_out": 210000000,
                    "direct_cost": 140000000,
                    "opex": 40000000,
                    "cash_reserve_minimum": 100000000,
                    "projected_closing_cash": 120000000,
                    "management_note": "Stable",
                },
                {
                    "month": "2026-07",
                    "expected_cash_in": 200000000,
                    "expected_cash_out": 240000000,
                    "direct_cost": 150000000,
                    "opex": 45000000,
                    "cash_reserve_minimum": 100000000,
                    "projected_closing_cash": 80000000,
                    "management_note": "Reserve pressure",
                },
                {
                    "month": "2026-08",
                    "expected_cash_in": 220000000,
                    "expected_cash_out": 260000000,
                    "direct_cost": 155000000,
                    "opex": 50000000,
                    "cash_reserve_minimum": 100000000,
                    "projected_closing_cash": 60000000,
                    "management_note": "Needs support",
                }
            ]
        )
    if include_credit_profile:
        sheets["10_CREDIT_PROFILE"] = pd.DataFrame(
            [
                {
                    "credit_case_id": "CR-002",
                    "company_id": "OPC-001",
                    "request_type": "Performance bond",
                    "requested_amount": 210000000,
                    "tenor": "4 months",
                    "collateral_or_basis": "Contract CON-004 performance support",
                    "eligibility_score": 0.86,
                    "precheck_note": "Best fit when contract acceptance is approved",
                    "approval_status": "precheck_ready",
                },
                {
                    "credit_case_id": "CR-001",
                    "company_id": "OPC-001",
                    "request_type": "Working capital line",
                    "requested_amount": 150000000,
                    "tenor": "6 months",
                    "collateral_or_basis": "invoice flow",
                    "eligibility_score": 0.82,
                    "precheck_note": "Strong fit",
                    "approval_status": "precheck_ready",
                }
            ]
        )

    return WorkbookRepository.from_frames(sheets)


def build_intake(request_type="contract_acceptance_review"):
    return CaseIntake(
        case_id="CASE-001",
        request_type=request_type,
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )


def test_build_case_package_returns_decision_ready_when_core_records_exist():
    intake = build_intake()
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.match_status == "matched"
    assert package.readiness_status == "decision_ready"
    assert package.bank_txn[0]["txn_id"] == "TXN-001"
    assert package.document_status["has_contract_scan"] is True
    assert package.missing_evidence == []


def test_case_package_carries_opc_profile_and_catalog_evidence_when_available():
    intake = build_intake()
    repository = build_repository()
    repository._sheets["02_OPC_PROFILE"] = pd.DataFrame(
        [
            {"field": "company_name", "value": "OPC Digital Operations Co."},
            {"field": "founder", "value": "Nguyen Minh An"},
            {"field": "operating_constraint", "value": "Founder-led operating model"},
        ]
    )
    repository._sheets["05_PRODUCTS"] = pd.DataFrame(
        [
            {
                "service_id": "SVC-001",
                "service_name": "Digital Sales Setup",
                "list_price": 120000000,
                "target_margin": 0.32,
            }
        ]
    )

    package = build_case_package(intake, repository, resolve_match(intake, repository))

    assert package.opc_profile["company_name"] == "OPC Digital Operations Co."
    assert package.service_catalog[0]["list_price"] == 120000000
    assert package.relevant_services == [{
        "service_id": "SVC-001",
        "service_name": "Digital Sales Setup",
        "list_price": 120000000,
        "target_margin": 0.32,
        "match_reason": "order_service_id",
    }]
    masked = mask_case_package_for_llm(package)
    assert masked["opc_profile"]["operating_constraint"] == "Founder-led operating model"
    assert masked["opc_profile"]["founder"] != "Nguyen Minh An"


def test_real_team_pack_exposes_opc_profile_and_service_catalog_as_read_only_evidence():
    workbook = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"
    repository = WorkbookRepository.from_excel(workbook)

    assert repository.opc_profile()["company_id"] == "OPC-001"
    catalog = repository.service_catalog()
    assert len(catalog) == 5
    assert {"service_id", "service_name", "list_price", "target_margin"}.issubset(catalog[0])


def test_build_case_package_returns_reviewable_when_funding_case_lacks_credit_profile():
    intake = build_intake("working_capital_request")
    repository = build_repository(include_credit_profile=False)
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.readiness_status == "reviewable"
    assert "credit_profile" in package.missing_evidence


def test_build_case_package_returns_reviewable_when_cashflow_is_missing():
    intake = build_intake()
    repository = build_repository(include_cashflow=False)
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.readiness_status == "reviewable"
    assert "cashflow_snapshot" in package.missing_evidence


def test_build_case_package_maps_internal_request_type_to_credit_profile_label():
    intake = build_intake("working_capital_request")
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.credit_profile is not None
    assert package.credit_profile["credit_case_id"] == "CR-001"


def test_case_package_includes_company_level_critical_alert_for_con_004():
    intake = build_intake()
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert "AL-001" in {alert["alert_id"] for alert in package.alerts}


def test_case_package_can_hold_multiple_credit_profiles_for_same_case():
    intake = build_intake()
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert [item["credit_case_id"] for item in package.credit_profiles] == ["CR-002", "CR-001"]


def test_case_package_keeps_credit_profile_explicitly_linked_to_contract_for_generic_review():
    intake = build_intake("contract_continuation_review")
    repository = build_repository()

    package = build_case_package(intake, repository, resolve_match(intake, repository))

    assert [item["credit_case_id"] for item in package.credit_profiles] == ["CR-001", "CR-002"]
    assert package.credit_profile["credit_case_id"] == "CR-001"


def test_build_case_package_populates_deterministic_finance_metrics():
    intake = build_intake()
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.derived_metrics["breach_month_count"] >= 1
    assert package.derived_metrics["largest_credit_request"] == 210000000

