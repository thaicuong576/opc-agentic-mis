"""Build a typed, read-only case workspace from an already gated CasePackage."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from opc_mis.contracts import CasePackage
from opc_mis.workspace import (
    CaseFacts,
    CaseWorkspace,
    EvidenceLink,
    MissingDriver,
    ScheduleLine,
    TeamPackContext,
)


def _excel_month(value: Any) -> str | None:
    """Convert a Team Pack Excel serial date to its YYYY-MM bucket."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return (datetime(1899, 12, 30) + timedelta(days=float(value))).strftime("%Y-%m")
    try:
        return datetime.fromisoformat(str(value)).strftime("%Y-%m")
    except ValueError:
        return None


def _record_id(record: dict[str, Any], key: str) -> str | None:
    value = record.get(key)
    return str(value) if value not in (None, "") else None


def _reconcile_scheduled_inflows(
    payment_schedule: list[ScheduleLine],
    baseline: list[dict[str, Any]],
) -> tuple[str, list[str], float]:
    """Prove that the baseline already includes known contract receipts.

    An exact month-total match is required. A looser match could turn an
    unrelated operating inflow into contract revenue and cause double counting.
    """

    scheduled_by_period: dict[str, float] = {}
    for line in payment_schedule:
        scheduled_by_period[line.period] = (
            scheduled_by_period.get(line.period, 0.0) + float(line.amount)
        )
    baseline_by_period = {
        str(row.get("month")): float(row.get("expected_cash_in") or 0.0)
        for row in baseline
        if row.get("month")
    }
    matched_periods = sorted(
        period
        for period, amount in scheduled_by_period.items()
        if amount > 0
        and period in baseline_by_period
        and abs(baseline_by_period[period] - amount) < 0.01
    )
    reconciled_value = sum(scheduled_by_period[period] for period in matched_periods)
    all_known_receipts_reconciled = (
        bool(payment_schedule)
        and len(matched_periods) == len(scheduled_by_period)
    )
    return (
        "includes_reconciled_orders" if all_known_receipts_reconciled else "unconfirmed",
        matched_periods,
        reconciled_value,
    )


def build_case_workspace(case_package: CasePackage, *, source_workbook: str) -> CaseWorkspace:
    """Translate matched Team Pack evidence into explicit calculation drivers.

    This adapter deliberately does not accept operator-entered defaults.  Every
    value comes from the gated package's existing workbook records, or is marked
    as missing so the graph can stop instead of making one up.
    """
    evidence_links: list[EvidenceLink] = []
    missing: list[MissingDriver] = []
    contract = case_package.contract or {}
    contract_id = _record_id(contract, "contract_id")
    contract_value = contract.get("contract_value")
    if contract_id and contract_value is not None:
        evidence_links.append(EvidenceLink(field="contract_value", evidence_ref=f"04_CONTRACTS:{contract_id}"))
    else:
        missing.append(MissingDriver(field="contract_value", reason="No matched Team Pack contract value."))

    payment_schedule: list[ScheduleLine] = []
    delivery_cost_schedule: list[ScheduleLine] = []
    # A linked invoice due date is the closest evidenced cash-collection date.
    # Order due date remains a fallback only when no invoice gives a date; this
    # avoids placing INV-005's 29/09 receipt in August just because its order
    # delivery due date is in August.
    invoice_by_order: dict[str, dict[str, Any]] = {}
    for invoice in case_package.invoices:
        invoice_order_id = _record_id(invoice, "order_id")
        if not invoice_order_id or _excel_month(invoice.get("due_date")) is None:
            continue
        invoice_by_order.setdefault(invoice_order_id, invoice)
    related_records = [record for record in (contract_id,) if record]
    for order in case_package.orders:
        order_id = _record_id(order, "order_id")
        invoice = invoice_by_order.get(order_id or "")
        period = _excel_month(
            invoice.get("due_date") if invoice is not None else order.get("due_date")
        )
        if not order_id or not period:
            continue
        related_records.append(order_id)
        if order.get("order_revenue") is not None:
            payment_schedule.append(ScheduleLine(period=period, amount=float(order["order_revenue"])))
            evidence_links.append(EvidenceLink(field="payment_schedule", evidence_ref=f"06_ORDERS:{order_id}"))
            if invoice is not None and _record_id(invoice, "invoice_id"):
                evidence_links.append(EvidenceLink(
                    field="payment_schedule",
                    evidence_ref=f"07_INVOICES:{_record_id(invoice, 'invoice_id')}",
                ))
        if order.get("estimated_cost") is not None:
            delivery_cost_schedule.append(ScheduleLine(period=period, amount=float(order["estimated_cost"])))
            evidence_links.append(EvidenceLink(field="delivery_cost_schedule", evidence_ref=f"06_ORDERS:{order_id}"))
    if not payment_schedule:
        missing.append(MissingDriver(field="payment_schedule", reason="No order revenue schedule exists in the Team Pack."))
    if not delivery_cost_schedule:
        missing.append(MissingDriver(field="delivery_cost_schedule", reason="No order cost schedule exists in the Team Pack."))

    baseline = list(case_package.cashflow_series)
    baseline_scope, reconciled_periods, reconciled_value = _reconcile_scheduled_inflows(
        payment_schedule, baseline
    )
    opening_cash: float | None = None
    reserve_threshold: float | None = None
    if baseline:
        earliest = sorted(baseline, key=lambda row: str(row.get("month") or ""))[0]
        projected = earliest.get("projected_closing_cash")
        cash_in = earliest.get("expected_cash_in")
        cash_out = earliest.get("expected_cash_out")
        if projected is not None and cash_in is not None and cash_out is not None:
            opening_cash = float(projected) - float(cash_in) + float(cash_out)
            evidence_links.append(EvidenceLink(field="opening_cash", evidence_ref=f"09_CASHFLOW:{earliest.get('month')}"))
        reserve = earliest.get("cash_reserve_minimum")
        if reserve is not None:
            reserve_threshold = float(reserve)
            evidence_links.append(EvidenceLink(field="reserve_threshold", evidence_ref=f"09_CASHFLOW:{earliest.get('month')}"))
    if opening_cash is None:
        missing.append(MissingDriver(field="opening_cash", reason="Cashflow baseline cannot establish opening cash."))
    if reserve_threshold is None:
        missing.append(MissingDriver(field="reserve_threshold", reason="Cashflow baseline lacks the reserve threshold."))

    return CaseWorkspace(
        case_id=str(case_package.case_meta["case_id"]),
        facts=CaseFacts(
            contract_value=float(contract_value) if contract_value is not None else None,
            opening_cash=opening_cash,
            reserve_threshold=reserve_threshold,
            payment_schedule=payment_schedule,
            delivery_cost_schedule=delivery_cost_schedule,
            capacity_drivers={"orders": len(case_package.orders)},
        ),
        evidence_links=evidence_links,
        missing_drivers=missing,
        team_pack_context=TeamPackContext(
            source_workbook=source_workbook,
            related_records=related_records,
            cashflow_series=baseline,
            cashflow_baseline_scope=baseline_scope,
            reconciled_payment_periods=reconciled_periods,
            reconciled_scheduled_value=reconciled_value,
        ),
    )
