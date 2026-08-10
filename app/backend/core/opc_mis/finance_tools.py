"""Deterministic, auditable project cash-flow calculation."""
from __future__ import annotations

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

from opc_mis.workspace import CaseFacts, TeamPackContext, WorkspaceBlocked


class MissingCriticalDriver(WorkspaceBlocked):
    pass


class ProjectCashflowPeriod(BaseModel):
    period: str
    opening_cash: float
    # These two fields are deliberately separate from contract_inflow and
    # project_outflow.  A Team Pack cashflow row can be an OPC-wide monthly
    # snapshot, whose closing balance is not reproducible from the visible
    # inflow/outflow columns alone.
    expected_cash_in: float | None = None
    expected_cash_out: float | None = None
    contract_inflow: float
    project_outflow: float
    team_pack_net_cash: float
    closing_cash: float
    reserve_gap: float
    closing_cash_basis: Literal[
        "calculated_schedule",
        "team_pack_monthly_snapshot",
        "team_pack_snapshot_adjusted_for_unreconciled_orders",
    ] = "calculated_schedule"


class ProjectCashflowResult(BaseModel):
    periods: list[ProjectCashflowPeriod] = Field(default_factory=list)
    peak_funding_gap: float
    lowest_cash_period: str | None = None
    scenario_policy_version: str = "finance-scenarios-v1"
    scenarios: list["ProjectCashflowScenario"] = Field(default_factory=list)
    calculation_status: Literal["complete", "provisional"] = "complete"
    conclusion_stability: Literal["stable", "unstable"] = "stable"
    schedule_coverage_ratio: float | None = None
    unscheduled_contract_value: float | None = None
    baseline_scope: Literal["includes_reconciled_orders", "unconfirmed"] = "unconfirmed"
    reconciled_scheduled_value: float = 0.0
    issues: list[dict[str, object]] = Field(default_factory=list)


class ProjectCashflowScenario(BaseModel):
    scenario_id: str
    title: str
    periods: list[ProjectCashflowPeriod] = Field(default_factory=list)
    peak_funding_gap: float
    lowest_cash_period: str | None = None
    explanation: str


def _require(value: float | None, name: str) -> float:
    if value is None:
        raise MissingCriticalDriver(f"Missing critical financial driver: {name}")
    return float(value)


def calculate_project_cashflow(
    facts: CaseFacts,
    context: TeamPackContext,
) -> ProjectCashflowResult:
    """Reconcile project schedules with the baseline cashflow without defaults."""
    opening_cash = _require(facts.opening_cash, "opening_cash")
    reserve_threshold = _require(facts.reserve_threshold, "reserve_threshold")
    _require(facts.contract_value, "contract_value")
    if not facts.payment_schedule:
        raise MissingCriticalDriver("Missing critical financial driver: payment_schedule")
    if not facts.delivery_cost_schedule:
        raise MissingCriticalDriver("Missing critical financial driver: delivery_cost_schedule")

    inflows: defaultdict[str, float] = defaultdict(float)
    outflows: defaultdict[str, float] = defaultdict(float)
    baseline: defaultdict[str, float] = defaultdict(float)
    for line in facts.payment_schedule:
        inflows[line.period] += line.amount
    for line in facts.delivery_cost_schedule:
        outflows[line.period] += line.amount
    for row in context.cashflow_series:
        period = str(row.get("month") or "")
        if period:
            baseline[period] += float(row.get("expected_cash_in") or 0) - float(row.get("expected_cash_out") or 0)

    scheduled_revenue = sum(inflows.values())
    schedule_coverage_ratio = min(scheduled_revenue / float(facts.contract_value), 1.0)
    unscheduled_contract_value = max(float(facts.contract_value) - scheduled_revenue, 0.0)

    baseline_rows = {
        str(row.get("month")): row
        for row in context.cashflow_series
        if row.get("month") and row.get("projected_closing_cash") is not None
    }
    if not baseline_rows:
        periods: list[ProjectCashflowPeriod] = []
        current_cash = opening_cash
        for period in sorted(set(inflows) | set(outflows) | set(baseline)):
            closing_cash = current_cash + inflows[period] - outflows[period] + baseline[period]
            reserve_gap = max(reserve_threshold - closing_cash, 0.0)
            periods.append(
                ProjectCashflowPeriod(
                    period=period,
                    opening_cash=current_cash,
                    expected_cash_in=None,
                    expected_cash_out=None,
                    contract_inflow=inflows[period],
                    project_outflow=outflows[period],
                    team_pack_net_cash=baseline[period],
                    closing_cash=closing_cash,
                    reserve_gap=reserve_gap,
                    closing_cash_basis="calculated_schedule",
                )
            )
            current_cash = closing_cash
        peak = max((period.reserve_gap for period in periods), default=0.0)
        lowest = min(periods, key=lambda item: item.closing_cash, default=None)
        scenario = ProjectCashflowScenario(
            scenario_id="scheduled_cashflow_only",
            title="Dòng tiền theo lịch thu–chi đã xác nhận",
            periods=periods,
            peak_funding_gap=peak,
            lowest_cash_period=lowest.period if lowest else None,
            explanation="Không có số dư cuối tháng từ Team Pack; kết quả dùng lịch thu–chi đã xác nhận.",
        )
        return ProjectCashflowResult(
            periods=periods,
            peak_funding_gap=peak,
            lowest_cash_period=lowest.period if lowest else None,
            scenarios=[scenario],
            calculation_status="complete" if schedule_coverage_ratio >= 1 else "provisional",
            schedule_coverage_ratio=schedule_coverage_ratio,
            unscheduled_contract_value=unscheduled_contract_value,
            baseline_scope=context.cashflow_baseline_scope,
            reconciled_scheduled_value=context.reconciled_scheduled_value,
            issues=([] if schedule_coverage_ratio >= 1 else [{
                "code": "PARTIAL_CONTRACT_SCHEDULE",
                "message": "Chưa có lịch thu–chi cho toàn bộ giá trị hợp đồng.",
            }]),
        )

    periods_as_reported: list[ProjectCashflowPeriod] = []
    periods_plus_orders: list[ProjectCashflowPeriod] = []
    previous_reported = opening_cash
    previous_plus_orders = opening_cash
    for period in sorted(baseline_rows):
        row = baseline_rows[period]
        reported_closing = float(row["projected_closing_cash"])
        team_pack_net_cash = float(row.get("expected_cash_in") or 0) - float(row.get("expected_cash_out") or 0)
        reported_gap = max(reserve_threshold - reported_closing, 0.0)
        periods_as_reported.append(ProjectCashflowPeriod(
            period=period,
            opening_cash=previous_reported,
            expected_cash_in=float(row.get("expected_cash_in") or 0),
            expected_cash_out=float(row.get("expected_cash_out") or 0),
            contract_inflow=0.0,
            project_outflow=0.0,
            team_pack_net_cash=team_pack_net_cash,
            closing_cash=reported_closing,
            reserve_gap=reported_gap,
            closing_cash_basis="team_pack_monthly_snapshot",
        ))
        previous_reported = reported_closing

        adjusted_closing = reported_closing + inflows[period] - outflows[period]
        adjusted_gap = max(reserve_threshold - adjusted_closing, 0.0)
        periods_plus_orders.append(ProjectCashflowPeriod(
            period=period,
            opening_cash=previous_plus_orders,
            expected_cash_in=float(row.get("expected_cash_in") or 0),
            expected_cash_out=float(row.get("expected_cash_out") or 0),
            contract_inflow=inflows[period],
            project_outflow=outflows[period],
            team_pack_net_cash=team_pack_net_cash,
            closing_cash=adjusted_closing,
            reserve_gap=adjusted_gap,
            closing_cash_basis="team_pack_snapshot_adjusted_for_unreconciled_orders",
        ))
        previous_plus_orders = adjusted_closing

    def scenario(
        scenario_id: str,
        title: str,
        periods: list[ProjectCashflowPeriod],
        explanation: str,
    ) -> ProjectCashflowScenario:
        peak = max((item.reserve_gap for item in periods), default=0.0)
        lowest = min(periods, key=lambda item: item.closing_cash, default=None)
        return ProjectCashflowScenario(
            scenario_id=scenario_id,
            title=title,
            periods=periods,
            peak_funding_gap=peak,
            lowest_cash_period=lowest.period if lowest else None,
            explanation=explanation,
        )

    reported_scenario = scenario(
        "baseline_as_reported",
        "Dòng tiền nền đã đối chiếu với đơn hàng",
        periods_as_reported,
        "Giữ nguyên số dư cuối tháng trong Team Pack vì các khoản thu đơn hàng đã có lịch đã được đối chiếu trong dòng tiền nền.",
    )
    scenarios = [reported_scenario]
    if context.cashflow_baseline_scope != "includes_reconciled_orders":
        scenarios.append(
            scenario(
                "baseline_plus_known_orders",
                "Dòng tiền nền chưa xác nhận phạm vi đơn hàng",
                periods_plus_orders,
                "Chỉ dùng để kiểm tra độ nhạy khi chưa thể xác nhận dòng tiền nền có bao gồm đơn hàng đã có lịch hay chưa.",
            )
        )
    conservative = max(
        scenarios,
        key=lambda item: (item.peak_funding_gap, item.scenario_id),
    )
    reserve_outcomes = {item.peak_funding_gap > 0 for item in scenarios}
    conclusion_stability: Literal["stable", "unstable"] = (
        "stable" if len(reserve_outcomes) == 1 else "unstable"
    )
    issues: list[dict[str, object]] = []
    if context.cashflow_baseline_scope != "includes_reconciled_orders":
        issues.append({
            "code": "BASELINE_SCOPE_NOT_SEPARATELY_TAGGED",
            "message": "Chưa xác nhận dòng tiền nền đã bao gồm hợp đồng này hay chưa.",
        })
    else:
        issues.append({
            "code": "MONTHLY_CLOSING_CASH_SNAPSHOTS",
            "message": (
                "Số dư cuối kỳ được dùng như snapshot do OPC cung cấp. "
                "Team Pack không cung cấp đủ driver để tái lập số dư này chỉ từ "
                "hai cột tiền vào và tiền ra hiển thị."
            ),
        })
    if schedule_coverage_ratio < 1:
        issues.append({
            "code": "PARTIAL_CONTRACT_SCHEDULE",
            "message": "Chưa có lịch thu–chi cho toàn bộ giá trị hợp đồng.",
            "scheduled_revenue": scheduled_revenue,
            "contract_value": float(facts.contract_value),
            "coverage_ratio": schedule_coverage_ratio,
            "unscheduled_contract_value": unscheduled_contract_value,
        })
    outside_periods = sorted((set(inflows) | set(outflows)) - set(baseline_rows))
    if outside_periods:
        issues.append({
            "code": "ORDER_OUTSIDE_BASELINE_HORIZON",
            "message": "Có lịch thu–chi nằm ngoài khoảng tháng của bảng dòng tiền nền.",
            "periods": outside_periods,
        })
    calculation_status: Literal["complete", "provisional"] = (
        "complete"
        if schedule_coverage_ratio >= 1 and conclusion_stability == "stable"
        else "provisional"
    )
    return ProjectCashflowResult(
        periods=conservative.periods,
        peak_funding_gap=conservative.peak_funding_gap,
        lowest_cash_period=conservative.lowest_cash_period,
        scenarios=scenarios,
        calculation_status=calculation_status,
        conclusion_stability=conclusion_stability,
        schedule_coverage_ratio=schedule_coverage_ratio,
        unscheduled_contract_value=unscheduled_contract_value,
        baseline_scope=context.cashflow_baseline_scope,
        reconciled_scheduled_value=context.reconciled_scheduled_value,
        issues=issues,
    )
