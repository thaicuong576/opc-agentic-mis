import pandas as pd

from opc_mis.contracts import CaseIntake
from opc_mis.matching import resolve_match
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository


def build_repository():
    return WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame(
                [
                    {
                        "customer_id": "CUS-008",
                        "customer_name": "Mekong Export",
                        "customer_type": "SME",
                        "province": "Can Tho",
                    }
                ]
            ),
            "04_CONTRACTS": pd.DataFrame(
                [
                    {
                        "contract_id": "CON-005",
                        "customer_id": "CUS-008",
                        "status": "Negotiation",
                        "description": "Trade documentation and reporting workflow",
                        "contract_value": 1850000000,
                        "payment_terms": "Possible LC/trade finance",
                    },
                    {
                        "contract_id": "CON-004",
                        "customer_id": "CUS-008",
                        "status": "Pending expansion",
                        "description": "20-province cooperative network rollout",
                        "contract_value": 4200000000,
                        "payment_terms": "Performance bond required",
                    },
                ]
            ),
            "06_ORDERS": pd.DataFrame(
                [
                    {
                        "order_id": "ORD-007",
                        "contract_id": "CON-005",
                        "customer_id": "CUS-008",
                        "status": "Planned",
                        "delivery_note": "May require LC support",
                    }
                ]
            ),
            "07_INVOICES": pd.DataFrame(
                [
                    {
                        "invoice_id": "INV-006",
                        "order_id": "ORD-007",
                        "customer_id": "CUS-008",
                        "status": "Not issued",
                    }
                ]
            ),
            "08_BANK_TXN": pd.DataFrame(
                [
                    {
                        "txn_id": "TXN-005",
                        "txn_date": "2026-06-08",
                        "bank": "VietinBank",
                        "account_id": "ACC-003",
                        "direction": "in",
                        "description": "Customer settlement",
                        "amount": 120000000,
                        "counterparty_id": "CUS-008",
                        "txn_status": "completed",
                        "transaction_risk_score": 15,
                    },
                    {
                        "txn_id": "TXN-006",
                        "txn_date": "2026-06-09",
                        "bank": "VietinBank",
                        "account_id": "ACC-HQ-001",
                        "direction": "out",
                        "description": "Company-level flagged transfer",
                        "amount": 450000000,
                        "counterparty_id": "OPC-001",
                        "txn_status": "completed",
                        "transaction_risk_score": 97,
                    },
                    {
                        "txn_id": "TXN-007",
                        "txn_date": "2026-06-10",
                        "bank": "VietinBank",
                        "account_id": "ACC-HQ-002",
                        "direction": "out",
                        "description": "Company-level flagged cash movement",
                        "amount": 520000000,
                        "counterparty_id": "OPC-001",
                        "txn_status": "completed",
                        "transaction_risk_score": 99,
                    },
                ]
            ),
            "09_CASHFLOW": pd.DataFrame(
                [
                    {
                        "month": "2026-06",
                        "projected_closing_cash": -160000000,
                        "cash_reserve_minimum": 550000000,
                        "management_note": "Short-term pressure",
                    },
                    {
                        "month": "2026-07",
                        "projected_closing_cash": -130000000,
                        "cash_reserve_minimum": 550000000,
                        "management_note": "Needs credit line",
                    },
                    {
                        "month": "2026-10",
                        "projected_closing_cash": 150000000,
                        "cash_reserve_minimum": 550000000,
                        "management_note": "Trade workflow collection",
                    }
                ]
            ),
            "10_CREDIT_PROFILE": pd.DataFrame(
                [
                    {
                        "credit_case_id": "CR-999",
                        "request_type": "Working capital line",
                        "collateral_or_basis": "Contract CON-999",
                        "precheck_note": "Generic working capital fit",
                    },
                    {
                        "credit_case_id": "CR-003",
                        "request_type": "Trade finance/LC support",
                        "collateral_or_basis": "CON-005 documentation",
                        "precheck_note": "Missing supplier confirmation",
                    },
                ]
            ),
            "11_BANK_PRODUCTS": pd.DataFrame(
                [
                    {
                        "bank_product_id": "BANKPROD-001",
                        "bank": "VietinBank",
                        "product_name": "Corporate cash management",
                        "target_segment": "SME/Enterprise",
                        "fit_note": "Generic treasury workflow",
                    },
                    {
                        "bank_product_id": "BANKPROD-003",
                        "bank": "VietinBank",
                        "product_name": "Trade finance/LC workflow",
                        "target_segment": "Trade SME",
                        "fit_note": "Relevant to CON-005 documentation workflow",
                    },
                    {
                        "bank_product_id": "BANKPROD-004",
                        "bank": "VietinBank",
                        "product_name": "SME working capital line",
                        "target_segment": "SME",
                        "fit_note": "Short-term credit line",
                    },
                ]
            ),
            "13_RISK_RULES": pd.DataFrame([{"rule_id": "RR-001"}]),
            "14_ALERTS": pd.DataFrame(
                [
                    {
                        "alert_id": "AL-001",
                        "related_record": "TXN-006,TXN-007",
                        "severity": "Critical",
                        "description": "Company-level critical cash anomaly linked to flagged transactions",
                    },
                    {
                        "alert_id": "AL-002",
                        "related_record": "2026-07",
                        "severity": "High",
                        "description": "Projected closing cash below reserve minimum",
                    },
                    {
                        "alert_id": "AL-004",
                        "related_record": "CR-003",
                        "severity": "Medium",
                        "description": "Supplier confirmation missing for trade finance precheck",
                    }
                ]
            ),
        }
    )


def test_build_case_package_uses_contract_context_to_choose_credit_profile():
    intake = CaseIntake(
        case_id="DEMO-002",
        request_type="partner_precheck_review",
        requested_action="decide_external_precheck_or_hold",
        customer_id="CUS-008",
        contract_id="CON-005",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.credit_profile is not None
    assert package.credit_profile["credit_case_id"] == "CR-003"


def test_cashflow_snapshot_prefers_alert_linked_cashflow_month_over_global_worst_or_latest():
    repository = build_repository()

    snapshot = repository.cashflow_snapshot()

    assert snapshot is not None
    assert snapshot["month"] == "2026-07"
    assert snapshot["projected_closing_cash"] == -130000000


def test_build_case_package_expands_business_missing_evidence_for_partner_precheck():
    intake = CaseIntake(
        case_id="DEMO-002",
        request_type="partner_precheck_review",
        requested_action="decide_external_precheck_or_hold",
        customer_id="CUS-008",
        contract_id="CON-005",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.readiness_status == "reviewable"
    assert package.missing_evidence == [
        "supplier_confirmation",
        "document_release_clearance",
        "external_submission_readiness",
    ]


def test_build_case_package_narrows_bank_products_to_trade_finance_context():
    intake = CaseIntake(
        case_id="DEMO-002",
        request_type="partner_precheck_review",
        requested_action="decide_external_precheck_or_hold",
        customer_id="CUS-008",
        contract_id="CON-005",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert [product["bank_product_id"] for product in package.bank_products] == ["BANKPROD-003"]


def test_build_case_package_includes_cashflow_context_alerts():
    intake = CaseIntake(
        case_id="DEMO-002",
        request_type="partner_precheck_review",
        requested_action="decide_external_precheck_or_hold",
        customer_id="CUS-008",
        contract_id="CON-005",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert {alert["alert_id"] for alert in package.alerts} == {"AL-001", "AL-002", "AL-004"}


def test_case_package_includes_alert_linked_company_level_critical_transactions():
    intake = CaseIntake(
        case_id="DEMO-002",
        request_type="partner_precheck_review",
        requested_action="decide_external_precheck_or_hold",
        customer_id="CUS-008",
        contract_id="CON-005",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert {"TXN-006", "TXN-007"}.issubset({txn["txn_id"] for txn in package.bank_txn})


def test_case_package_keeps_cashflow_series_and_spotlight_snapshot():
    intake = CaseIntake(
        case_id="DEMO-002",
        request_type="partner_precheck_review",
        requested_action="decide_external_precheck_or_hold",
        customer_id="CUS-008",
        contract_id="CON-005",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )
    repository = build_repository()
    match_result = resolve_match(intake, repository)

    package = build_case_package(intake, repository, match_result)

    assert package.cashflow is not None
    assert package.cashflow["month"] == "2026-07"
    assert len(package.cashflow_series) >= 3
