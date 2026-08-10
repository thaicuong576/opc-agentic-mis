import pandas as pd

from opc_mis.contracts import CaseIntake
from opc_mis.matching import resolve_match
from opc_mis.metrics import build_finance_metrics
from opc_mis.package_builder import build_case_package
from opc_mis.repository import WorkbookRepository


def build_repository():
    return WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame(
                [
                    {
                        "customer_id": "CUS-005",
                        "customer_name": "Customer 5",
                        "customer_type": "SME",
                        "province": "Dong Nai",
                    }
                ]
            ),
            "04_CONTRACTS": pd.DataFrame(
                [
                    {
                        "contract_id": "CON-004",
                        "customer_id": "CUS-005",
                        "status": "Draft",
                        "description": "Pilot rollout",
                        "contract_value": 420000000,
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
                        "status": "Planned",
                        "delivery_note": "Ready for rollout",
                    }
                ]
            ),
            "07_INVOICES": pd.DataFrame(
                [
                    {
                        "invoice_id": "INV-001",
                        "order_id": "ORD-001",
                        "customer_id": "CUS-005",
                        "status": "Issued",
                    }
                ]
            ),
            "09_CASHFLOW": pd.DataFrame(
                [
                    {
                        "month": "2026-06",
                        "projected_closing_cash": 120000000,
                        "cash_reserve_minimum": 100000000,
                        "management_note": "Stable",
                    },
                    {
                        "month": "2026-07",
                        "projected_closing_cash": 80000000,
                        "cash_reserve_minimum": 100000000,
                        "management_note": "Reserve pressure",
                    },
                    {
                        "month": "2026-08",
                        "projected_closing_cash": 60000000,
                        "cash_reserve_minimum": 100000000,
                        "management_note": "Needs support",
                    },
                ]
            ),
            "10_CREDIT_PROFILE": pd.DataFrame(
                [
                    {
                        "credit_case_id": "CR-002",
                        "request_type": "Performance bond",
                        "requested_amount": 210000000,
                        "collateral_or_basis": "Contract CON-004 performance support",
                    },
                    {
                        "credit_case_id": "CR-001",
                        "request_type": "Working capital line",
                        "requested_amount": 150000000,
                        "collateral_or_basis": "invoice flow",
                    },
                ]
            ),
            "11_BANK_PRODUCTS": pd.DataFrame(
                [
                    {
                        "bank_product_id": "BP-001",
                        "bank": "VietinBank",
                        "product_name": "Working capital line",
                        "fit_note": "Short-term cashflow support",
                    }
                ]
            ),
            "13_RISK_RULES": pd.DataFrame([{"rule_id": "RR-001"}]),
            "14_ALERTS": pd.DataFrame([]),
        }
    )


def build_intake():
    return CaseIntake(
        case_id="CASE-001",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )


def test_build_finance_metrics_computes_current_and_peak_reserve_gap():
    repository = build_repository()
    intake = build_intake()
    case_package = build_case_package(intake, repository, resolve_match(intake, repository))

    metrics = build_finance_metrics(case_package)

    assert metrics["current_reserve_gap"] >= 0
    assert metrics["peak_reserve_gap"] >= metrics["current_reserve_gap"]


def test_build_finance_metrics_counts_breach_months_and_credit_totals():
    repository = build_repository()
    intake = build_intake()
    case_package = build_case_package(intake, repository, resolve_match(intake, repository))

    metrics = build_finance_metrics(case_package)

    assert metrics["breach_month_count"] >= 1
    assert metrics["total_credit_requested"] >= 0


def test_build_finance_metrics_projects_contract_schedule_and_invoice_limits():
    repository = build_repository()
    intake = build_intake()
    case_package = build_case_package(intake, repository, resolve_match(intake, repository))
    case_package.contract["gross_margin"] = 0.24
    case_package.contract["contract_value"] = 600
    case_package.orders[0]["order_revenue"] = 420
    case_package.orders[0]["estimated_cost"] = 300
    case_package.invoices[0]["status"] = "Not issued"
    case_package.invoices[0]["invoice_amount"] = 420

    metrics = build_finance_metrics(case_package)

    assert metrics["gross_margin"] == 0.24
    assert metrics["schedule_coverage_ratio"] == 0.7
    assert metrics["unscheduled_contract_value"] == 180
    assert metrics["unissued_invoice_count"] == 1
    assert metrics["unissued_invoice_amount"] == 420
