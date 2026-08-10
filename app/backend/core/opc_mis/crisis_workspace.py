"""Apply confirmed revision facts to deterministic Finance workspace inputs."""

from __future__ import annotations

import re
from datetime import date

from opc_mis.case_revisions import FactChange
from opc_mis.workspace import CaseWorkspace, EvidenceLink, ScheduleLine


def _shift_month(period: str, offset: int) -> str:
    year, month = (int(part) for part in period.split("-", 1))
    index = year * 12 + month - 1 + offset
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _net_days(value: object) -> int:
    match = re.search(r"(\d+)", str(value))
    if not match:
        raise ValueError(f"Payment terms must contain an explicit day count: {value}")
    return int(match.group(1))


def _date_month(value: object) -> int:
    parsed = date.fromisoformat(str(value))
    return parsed.year * 12 + parsed.month


def _payment_scope(change: FactChange) -> str:
    """Read the explicitly confirmed payment scope carried with the delta.

    A delay without an invoice/milestone/month is ambiguous.  It must never be
    expanded to every scheduled receipt simply because the finance table has
    more than one row.
    """

    prefix = "FOUNDER-CONFIRMED:payment_scope:"
    for reference in change.source_refs:
        if reference.startswith(prefix):
            scope = reference.removeprefix(prefix).strip()
            if scope:
                return scope
    raise ValueError(
        "Payment change requires a confirmed affected payment period or an "
        "explicit all-payments scope."
    )


def _shift_scoped_schedule(
    lines: list[ScheduleLine],
    *,
    scope: str,
    offset: int,
) -> list[ScheduleLine]:
    if scope == "all":
        return [
            ScheduleLine(period=_shift_month(line.period, offset), amount=line.amount)
            for line in lines
        ]
    selected = [line for line in lines if line.period == scope]
    if not selected:
        raise ValueError(
            f"No confirmed scheduled payment exists for affected period {scope}."
        )
    return [
        ScheduleLine(
            period=_shift_month(line.period, offset) if line.period == scope else line.period,
            amount=line.amount,
        )
        for line in lines
    ]


def _scale(lines: list[ScheduleLine], factor: float) -> list[ScheduleLine]:
    return [
        ScheduleLine(period=line.period, amount=line.amount * factor)
        for line in lines
    ]


def _scale_to_total(lines: list[ScheduleLine], total: float) -> list[ScheduleLine]:
    current = sum(line.amount for line in lines)
    if current == 0:
        raise ValueError("Cannot scale a zero-value schedule.")
    return _scale(lines, total / current)


def _apply_reconciled_payment_delta(
    workspace: CaseWorkspace,
    *,
    before: list[ScheduleLine],
    after: list[ScheduleLine],
) -> None:
    """Apply a confirmed payment revision to a reconciled 09_CASHFLOW base.

    When the adapter proved that scheduled contract receipts are already inside
    the Team Pack cashflow, changing only the side payment schedule would make
    a crisis invisible in the official chart.  We therefore apply the net
    receipt delta to the matched baseline and carry it through projected cash.
    """

    context = workspace.team_pack_context
    if context.cashflow_baseline_scope != "includes_reconciled_orders":
        return
    matched = set(context.reconciled_payment_periods)
    delta_by_period: dict[str, float] = {}
    for previous, revised in zip(before, after, strict=True):
        if previous.period not in matched:
            continue
        delta_by_period[previous.period] = (
            delta_by_period.get(previous.period, 0.0) - previous.amount
        )
        delta_by_period[revised.period] = (
            delta_by_period.get(revised.period, 0.0) + revised.amount
        )
    if not delta_by_period:
        return

    carried_delta = 0.0
    adjusted_rows: list[dict] = []
    for original in sorted(context.cashflow_series, key=lambda row: str(row.get("month") or "")):
        row = dict(original)
        period = str(row.get("month") or "")
        period_delta = delta_by_period.get(period, 0.0)
        if period_delta:
            row["expected_cash_in"] = float(row.get("expected_cash_in") or 0.0) + period_delta
        carried_delta += period_delta
        if row.get("projected_closing_cash") is not None:
            row["projected_closing_cash"] = float(row["projected_closing_cash"]) + carried_delta
        adjusted_rows.append(row)
    context.cashflow_series = adjusted_rows


def _apply_reconciled_cost_delta(
    workspace: CaseWorkspace,
    *,
    before: list[ScheduleLine],
    after: list[ScheduleLine],
) -> None:
    """Carry a confirmed cost revision into a reconciled cashflow baseline.

    The 09_CASHFLOW baseline already contains the matched project's known
    receipts and costs.  Updating only the side cost schedule would therefore
    make a confirmed cost crisis invisible to the reserve-gap calculation.
    This applies the *incremental* cost at its evidenced schedule period and
    carries the resulting cash impact into subsequent supplied snapshots.
    """

    context = workspace.team_pack_context
    if context.cashflow_baseline_scope != "includes_reconciled_orders":
        return
    delta_by_period: dict[str, float] = {}
    for previous, revised in zip(before, after, strict=True):
        delta_by_period[revised.period] = (
            delta_by_period.get(revised.period, 0.0)
            + revised.amount
            - previous.amount
        )
    if not delta_by_period:
        return

    carried_cash_delta = 0.0
    adjusted_rows: list[dict] = []
    for original in sorted(context.cashflow_series, key=lambda row: str(row.get("month") or "")):
        row = dict(original)
        period = str(row.get("month") or "")
        cost_delta = delta_by_period.get(period, 0.0)
        if cost_delta:
            row["expected_cash_out"] = float(row.get("expected_cash_out") or 0.0) + cost_delta
        carried_cash_delta -= cost_delta
        if row.get("projected_closing_cash") is not None:
            row["projected_closing_cash"] = float(row["projected_closing_cash"]) + carried_cash_delta
        adjusted_rows.append(row)
    context.cashflow_series = adjusted_rows


def apply_crisis_changes(
    workspace: CaseWorkspace,
    changes: list[FactChange],
    *,
    revision_number: int,
) -> CaseWorkspace:
    """Return a new workspace; the Team Pack-derived parent remains immutable."""

    revised = workspace.model_copy(deep=True)
    revised.version = revision_number
    for change in changes:
        if change.change_type == "deadline_change":
            if change.field in {"deadline_days", "deadline_change_days"}:
                delay_days = int(change.after) - int(change.before)
            else:
                delay_days = (
                    date.fromisoformat(str(change.after))
                    - date.fromisoformat(str(change.before))
                ).days
            revised.facts.penalty_terms = {
                **revised.facts.penalty_terms,
                "planned_delay_days": max(delay_days, 0),
                "threshold_days": int(
                    revised.facts.penalty_terms.get("threshold_days") or 7
                ),
            }
        elif change.change_type == "payment_change":
            original_schedule = list(revised.facts.payment_schedule)
            if change.field == "payment_delay_days":
                scope = _payment_scope(change)
                offset = round(
                    (float(change.after) - float(change.before)) / 30
                )
                if offset == 0:
                    raise ValueError(
                        "A payment delay shorter than one monthly cashflow bucket needs an explicit due date."
                    )
                revised.facts.payment_schedule = _shift_scoped_schedule(
                    revised.facts.payment_schedule, scope=scope, offset=offset
                )
            elif change.field == "payment_terms":
                scope = _payment_scope(change)
                offset = round((_net_days(change.after) - _net_days(change.before)) / 30)
                revised.facts.payment_schedule = _shift_scoped_schedule(
                    revised.facts.payment_schedule, scope=scope, offset=offset
                )
            elif change.field == "payment_due_date":
                scope = _payment_scope(change)
                offset = _date_month(change.after) - _date_month(change.before)
                revised.facts.payment_schedule = _shift_scoped_schedule(
                    revised.facts.payment_schedule, scope=scope, offset=offset
                )
            elif change.field == "payment_percentage":
                scope = _payment_scope(change)
                if scope == "all":
                    revised.facts.payment_schedule = _scale(
                        revised.facts.payment_schedule,
                        float(change.after) / float(change.before),
                    )
                else:
                    if not any(line.period == scope for line in revised.facts.payment_schedule):
                        raise ValueError(
                            f"No confirmed scheduled payment exists for affected period {scope}."
                        )
                    factor = float(change.after) / float(change.before)
                    revised.facts.payment_schedule = [
                        ScheduleLine(
                            period=line.period,
                            amount=line.amount * factor if line.period == scope else line.amount,
                        )
                        for line in revised.facts.payment_schedule
                    ]
            _apply_reconciled_payment_delta(
                revised,
                before=original_schedule,
                after=revised.facts.payment_schedule,
            )
        elif change.change_type == "cost_change":
            original_schedule = list(revised.facts.delivery_cost_schedule)
            if change.field == "cost_change_vnd":
                revised.facts.delivery_cost_schedule = _scale_to_total(
                    revised.facts.delivery_cost_schedule,
                    sum(
                        line.amount
                        for line in revised.facts.delivery_cost_schedule
                    )
                    + float(change.after)
                    - float(change.before),
                )
            elif change.field in {"estimated_cost", "direct_cost"}:
                revised.facts.delivery_cost_schedule = _scale_to_total(
                    revised.facts.delivery_cost_schedule,
                    float(change.after),
                )
            elif change.field == "cost_change_percent":
                factor = (100 + float(change.after)) / (100 + float(change.before))
                revised.facts.delivery_cost_schedule = _scale(
                    revised.facts.delivery_cost_schedule,
                    factor,
                )
            _apply_reconciled_cost_delta(
                revised,
                before=original_schedule,
                after=revised.facts.delivery_cost_schedule,
            )
        elif change.change_type == "scope_change":
            # A scope count alone does not prove a proportional commercial
            # change.  Do not invent revenue, cost, payment timing or a new
            # contract value from "20 -> 24 provinces".  Finance and Risk are
            # rerun to surface the capacity review; commercial evidence can
            # later establish a quantified revision.
            revised.facts.capacity_drivers = {
                **revised.facts.capacity_drivers,
                "scope_change_requires_review": True,
                "scope_change_review": {
                    "field": change.field,
                    "before": change.before,
                    "after": change.after,
                    "source_refs": change.source_refs,
                },
            }
        for ref in change.source_refs:
            link = EvidenceLink(field=change.field, evidence_ref=ref)
            if link not in revised.evidence_links:
                revised.evidence_links.append(link)
    return revised
