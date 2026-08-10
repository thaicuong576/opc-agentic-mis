from __future__ import annotations

from typing import Any

from opc_mis.contracts import CasePackage


def _to_float(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _to_optional_float(value: object) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _reserve_gap(snapshot: dict[str, Any] | None) -> float:
    if not snapshot:
        return 0.0
    reserve_minimum = _to_float(snapshot.get("cash_reserve_minimum"))
    projected_closing_cash = _to_float(snapshot.get("projected_closing_cash"))
    return max(reserve_minimum - projected_closing_cash, 0.0)


def _cashflow_series(case_package: CasePackage) -> list[dict[str, Any]]:
    if case_package.cashflow_series:
        return list(case_package.cashflow_series)
    if case_package.cashflow:
        return [case_package.cashflow]
    return []


def _credit_profiles(case_package: CasePackage) -> list[dict[str, Any]]:
    if case_package.credit_profiles:
        return list(case_package.credit_profiles)
    if case_package.credit_profile:
        return [case_package.credit_profile]
    return []


def build_finance_metrics(case_package: CasePackage) -> dict[str, object]:
    cashflow_series = _cashflow_series(case_package)
    breach_months: list[str] = []
    peak_reserve_gap = 0.0

    for snapshot in cashflow_series:
        reserve_gap = _reserve_gap(snapshot)
        peak_reserve_gap = max(peak_reserve_gap, reserve_gap)
        if _to_float(snapshot.get("projected_closing_cash")) < _to_float(
            snapshot.get("cash_reserve_minimum")
        ):
            month = snapshot.get("month")
            if month is not None:
                breach_months.append(str(month))

    current_snapshot = case_package.cashflow or (cashflow_series[-1] if cashflow_series else None)
    credit_profiles = _credit_profiles(case_package)
    requested_amounts = [_to_float(profile.get("requested_amount")) for profile in credit_profiles]

    contract = case_package.contract or {}
    contract_value = _to_optional_float(contract.get("contract_value"))
    gross_margin = _to_optional_float(contract.get("gross_margin"))
    scheduled_revenue = sum(_to_float(order.get("order_revenue")) for order in case_package.orders)
    scheduled_cost = sum(_to_float(order.get("estimated_cost")) for order in case_package.orders)
    schedule_coverage_ratio = (
        min(scheduled_revenue / contract_value, 1.0)
        if contract_value and contract_value > 0
        else None
    )
    unscheduled_contract_value = (
        max(contract_value - scheduled_revenue, 0.0)
        if contract_value is not None
        else None
    )
    unissued_invoices = [
        invoice
        for invoice in case_package.invoices
        if str(invoice.get("status") or "").strip().lower()
        in {"not issued", "unissued", "draft", "pending issuance"}
    ]

    return {
        "current_reserve_gap": _reserve_gap(current_snapshot),
        "peak_reserve_gap": peak_reserve_gap,
        "breach_month_count": len(breach_months),
        "breach_months": breach_months,
        "total_credit_requested": sum(requested_amounts),
        "largest_credit_request": max(requested_amounts, default=0.0),
        "gross_margin": gross_margin,
        "contract_value": contract_value,
        "scheduled_order_revenue": scheduled_revenue,
        "scheduled_order_cost": scheduled_cost,
        "schedule_coverage_ratio": schedule_coverage_ratio,
        "unscheduled_contract_value": unscheduled_contract_value,
        "unissued_invoice_count": len(unissued_invoices),
        "unissued_invoice_amount": sum(
            _to_float(invoice.get("invoice_amount")) for invoice in unissued_invoices
        ),
    }
