"""Founder-facing before/after comparison for versioned Decision Reports."""

from __future__ import annotations

from typing import Any, Iterable

from opc_mis.contracts import (
    DecisionCashflowComparisonPoint,
    DecisionComparison,
    DecisionImpactStep,
    DecisionMetricChange,
    DecisionReport,
    DecisionRuleVersionImpact,
)

_RECOMMENDATION_LABELS = {
    "accept": "chấp nhận",
    "accept_with_conditions": "chấp nhận kèm điều kiện",
    "reject": "từ chối",
    "need_more_data": "yêu cầu bổ sung dữ liệu",
    "request_revision": "yêu cầu điều chỉnh",
}

_FIELD_LABELS = {
    "deadline_change_days": "số ngày thay đổi tiến độ",
    "expected_start_date": "ngày bắt đầu dự kiến",
    "delivery_deadline": "hạn bàn giao",
    "deadline_days": "thời hạn thực hiện",
    "cost_change_vnd": "mức thay đổi chi phí",
    "cost_change_percent": "tỷ lệ thay đổi chi phí",
    "estimated_cost": "chi phí dự kiến",
    "direct_cost": "chi phí trực tiếp",
    "payment_delay_days": "thời gian chậm thanh toán",
    "payment_terms": "điều khoản thanh toán",
    "payment_due_date": "hạn thanh toán",
    "payment_percentage": "tỷ lệ thanh toán",
    "collateral_ratio_delta": "mức thay đổi tỷ lệ tài sản bảo đảm",
    "interest_rate": "lãi suất",
    "fee": "phí tài chính",
    "collateral": "tài sản bảo đảm",
    "financing_requirements": "điều kiện tài chính",
    "province_count": "số tỉnh triển khai",
    "location_scope": "phạm vi địa lý",
    "quantity": "quy mô triển khai",
    "provinces": "số tỉnh",
    "orders": "số đơn hàng",
    "opportunity_description": "phạm vi cơ hội",
}


def _recommendation_label(value: str) -> str:
    return _RECOMMENDATION_LABELS.get(value, "chuyển Founder xem xét")


def _field_label(value: str) -> str:
    return _FIELD_LABELS.get(value, "dữ kiện đã xác nhận")


def _direction(before: Any, after: Any) -> str:
    if before == after:
        return "unchanged"
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        return "increased" if after > before else "decreased"
    return "changed"


def _artifact_citation(report: DecisionReport, artifact_kind: str) -> str | None:
    marker = f":{artifact_kind}:"
    return next(
        (
            citation.citation_id
            for citation in report.citations
            if citation.source_type == "agent_artifact" and marker in citation.source_id
        ),
        None,
    )


def _cashflow_points(report: DecisionReport) -> dict[str, Any]:
    visual = report.dashboard_view.primary_visual if report.dashboard_view else None
    if visual is None or visual.type != "cashflow_timeline":
        return {}
    return {point.period: point for point in visual.points}


def _cashflow_comparison(
    previous: DecisionReport,
    current: DecisionReport,
) -> list[DecisionCashflowComparisonPoint]:
    before_points = _cashflow_points(previous)
    after_points = _cashflow_points(current)
    ordered_periods = list(dict.fromkeys([*before_points, *after_points]))
    comparisons: list[DecisionCashflowComparisonPoint] = []
    for period in ordered_periods:
        before = before_points.get(period)
        after = after_points.get(period)
        if before is None and after is None:
            continue
        values_before = (
            before.expected_cash_in if before else None,
            before.expected_cash_out if before else None,
            before.closing_cash if before else None,
            before.reserve_gap if before else None,
        )
        values_after = (
            after.expected_cash_in if after else None,
            after.expected_cash_out if after else None,
            after.closing_cash if after else None,
            after.reserve_gap if after else None,
        )
        comparisons.append(
            DecisionCashflowComparisonPoint(
                period=period,
                previous_expected_cash_in=values_before[0],
                current_expected_cash_in=values_after[0],
                previous_expected_cash_out=values_before[1],
                current_expected_cash_out=values_after[1],
                previous_closing_cash=values_before[2],
                current_closing_cash=values_after[2],
                previous_reserve_gap=values_before[3],
                current_reserve_gap=values_after[3],
            )
        )
    return comparisons


def _rule_changes(previous: DecisionReport, current: DecisionReport) -> list[str]:
    before_rules = {
        item.rule_id: item
        for item in (previous.policy_evaluation.rule_evaluations if previous.policy_evaluation else [])
    }
    after_rules = {
        item.rule_id: item
        for item in (current.policy_evaluation.rule_evaluations if current.policy_evaluation else [])
    }
    return [
        rule_id
        for rule_id in sorted(set(before_rules) | set(after_rules))
        if (
            before_rules.get(rule_id) is None
            or after_rules.get(rule_id) is None
            or (
                before_rules[rule_id].score,
                before_rules[rule_id].status,
                before_rules[rule_id].hard_gate_triggered,
            )
            != (
                after_rules[rule_id].score,
                after_rules[rule_id].status,
                after_rules[rule_id].hard_gate_triggered,
            )
        )
    ]


def _rule_signature(rule: Any) -> tuple[Any, ...]:
    """Only these fields change a rule's conclusion; raw values may still move."""

    return (rule.status, rule.score, rule.hard_gate_triggered)


def _version_label(versions: list[int]) -> str:
    if not versions:
        return ""
    if len(versions) == 1:
        return f"V{versions[0]}"
    return f"V{versions[0]}–V{versions[-1]}"


def _rule_value(value: Any, rule_id: str) -> str:
    if value is None:
        return "chưa có dữ liệu"
    if rule_id in {"RR-002", "RR-005"} and isinstance(value, (int, float)):
        return f"{value:,.0f} VND"
    if rule_id in {"RR-003", "RR-006"} and isinstance(value, (int, float)):
        return f"{value:.0%}"
    if rule_id == "RR-007" and isinstance(value, (int, float)):
        return f"{value:.0f} ngày"
    return str(value)


def _rule_conclusion_text(rule: Any) -> str:
    if rule.status == "hit":
        return "vi phạm ngưỡng"
    if rule.status == "warning":
        return "cần lưu ý"
    if rule.status == "passed":
        return "đạt"
    if rule.status == "not_applicable":
        return "chưa đến giai đoạn áp dụng"
    return "chưa thể đánh giá"


def _rule_version_impacts(
    reports: Iterable[DecisionReport],
) -> list[DecisionRuleVersionImpact]:
    """Explain whether each rule's *conclusion* changed across V1/V2/V3.

    A revision can change a cash value without changing the policy conclusion.
    Keeping those facts separate prevents the UI from implying that a rerun was
    ignored just because the recommendation stayed the same.
    """

    ordered_reports = sorted(reports, key=lambda item: item.decision_version)
    if len(ordered_reports) < 2:
        return []
    rules_by_version = [
        (
            report.decision_version,
            {
                rule.rule_id: rule
                for rule in (report.policy_evaluation.rule_evaluations if report.policy_evaluation else [])
            },
        )
        for report in ordered_reports
    ]
    rule_ids = sorted({rule_id for _, rules in rules_by_version for rule_id in rules})
    impacts: list[DecisionRuleVersionImpact] = []
    for rule_id in rule_ids:
        entries = [(version, rules[rule_id]) for version, rules in rules_by_version if rule_id in rules]
        if len(entries) < 2:
            continue
        conclusion_changed_versions: list[int] = []
        value_changed_versions: list[int] = []
        value_change: tuple[Any, Any, int] | None = None
        for (previous_version, previous_rule), (version, rule) in zip(entries, entries[1:]):
            if _rule_signature(previous_rule) != _rule_signature(rule):
                conclusion_changed_versions.append(version)
            if previous_rule.raw_value != rule.raw_value:
                value_changed_versions.append(version)
                value_change = (previous_rule.raw_value, rule.raw_value, version)

        checked_versions = [version for version, _ in entries[1:]]
        current_rule = entries[-1][1]
        if conclusion_changed_versions:
            last_change = conclusion_changed_versions[-1]
            if last_change == entries[-1][0]:
                summary = f"Kết luận thay đổi ở V{last_change}: {_rule_conclusion_text(current_rule)}."
            else:
                summary = (
                    f"Kết luận thay đổi ở V{last_change}; "
                    f"{_version_label([version for version in checked_versions if version > last_change])} "
                    "không làm thay đổi kết luận."
                )
        elif value_change:
            before, after, changed_at = value_change
            later_checked = [version for version in checked_versions if version > changed_at]
            summary = (
                f"V{changed_at}: {_rule_value(before, rule_id)} → {_rule_value(after, rule_id)}; "
                "kết luận không đổi"
                + (
                    f"; {_version_label(later_checked)} không làm thay đổi kết luận."
                    if later_checked
                    else "."
                )
            )
        else:
            summary = (
                f"Đã đánh giá lại ở {_version_label(checked_versions)} · "
                "kết luận không đổi từ V1."
            )

        impacts.append(
            DecisionRuleVersionImpact(
                rule_id=rule_id,
                evaluated_versions=[version for version, _ in entries],
                conclusion_changed_versions=conclusion_changed_versions,
                value_changed_versions=value_changed_versions,
                summary=summary,
                citation_ids=list(current_rule.citation_ids),
            )
        )
    return impacts


def _money_change(before: Any, after: Any) -> str | None:
    if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
        return None
    delta = after - before
    if delta > 0:
        return f"từ {before:,.0f} VND lên {after:,.0f} VND (tăng {delta:,.0f} VND)"
    if delta < 0:
        return f"từ {before:,.0f} VND xuống {after:,.0f} VND (giảm {abs(delta):,.0f} VND)"
    return f"giữ nguyên ở mức {after:,.0f} VND"


def _impact_steps(
    previous: DecisionReport,
    current: DecisionReport,
    confirmed_deltas: list[dict[str, Any]],
    metric_changes: list[DecisionMetricChange],
    recommendation_changed: bool,
    conditions_changed: bool,
) -> list[DecisionImpactStep]:
    finance_citation = _artifact_citation(current, "finance")
    risk_citation = _artifact_citation(current, "risk")
    confirmed_citations = [
        citation_id
        for item in current.change_summary
        for citation_id in item.citation_ids
    ]
    field_text = ", ".join(
        _field_label(str(item.get("field") or ""))
        for item in confirmed_deltas
    ) or "dữ kiện Founder xác nhận"
    steps = [
        DecisionImpactStep(
            stage="founder_change",
            title="Dữ kiện Founder đã xác nhận",
            outcome=f"Đã thay đổi {field_text}.",
            rationale="Dữ kiện này tạo phiên bản đánh giá mới; bản quyết định trước vẫn được lưu để đối chiếu.",
            citation_ids=list(dict.fromkeys(confirmed_citations)),
        )
    ]
    funding_change = next(
        (item for item in metric_changes if item.metric == "funding_need"),
        None,
    )
    funding_text = (
        _money_change(funding_change.before, funding_change.after)
        if funding_change else None
    )
    steps.append(
        DecisionImpactStep(
            stage="finance",
            title="Data & Finance Agent đã tính lại dòng tiền",
            outcome=(
                f"Nhu cầu vốn cực đại {funding_text}."
                if funding_text else "Các chỉ số dòng tiền đã được tính lại theo dữ kiện mới."
            ),
            rationale=(
                "Dòng tiền vào, dòng tiền ra, tiền cuối kỳ và khoảng vốn cần bù được đối chiếu theo từng kỳ; bảng bên dưới hiển thị V1 và V2."
            ),
            citation_ids=[finance_citation] if finance_citation else [],
        )
    )
    changed_rules = _rule_changes(previous, current)
    risk_rules = {"RR-001", "RR-004", "RR-007"}
    changed_risk_rules = [rule_id for rule_id in changed_rules if rule_id in risk_rules]
    steps.append(
        DecisionImpactStep(
            stage="risk",
            title="Risk & Compliance Agent đã đánh giá lại",
            outcome=(
                f"Điểm hoặc trạng thái {', '.join(changed_risk_rules)} đã thay đổi."
                if changed_risk_rules
                else "Không có điểm hoặc trạng thái tiêu chí Risk thay đổi giữa hai phiên bản."
            ),
            rationale=(
                "Risk chỉ thay đổi khi dữ kiện mới làm thay đổi điều kiện kích hoạt hoặc kết quả của tiêu chí do Risk sở hữu."
            ),
            citation_ids=[risk_citation] if risk_citation else [],
        )
    )
    steps.append(
        DecisionImpactStep(
            stage="decision",
            title="Decision & Partner Agent đã hợp nhất lại",
            outcome=(
                "Khuyến nghị cuối đã thay đổi."
                if recommendation_changed
                else "Khuyến nghị cuối được giữ nguyên sau khi đánh giá lại."
            ),
            rationale=(
                "Điều kiện bảo vệ đã được cập nhật theo kết quả mới."
                if conditions_changed
                else "Các ngưỡng quyết định và điều kiện bảo vệ còn lại chưa thay đổi."
            ),
            citation_ids=list(dict.fromkeys([
                citation_id
                for citation_id in (finance_citation, risk_citation)
                if citation_id
            ])),
        )
    )
    return steps


def compare_decision_reports(
    previous: DecisionReport,
    current: DecisionReport,
    confirmed_deltas: list[dict[str, Any]],
    *,
    history: Iterable[DecisionReport] | None = None,
) -> DecisionComparison:
    previous_brief = previous.decision_brief
    current_brief = current.decision_brief
    metric_pairs = {
        "weighted_score": (
            previous.policy_evaluation.weighted_score
            if previous.policy_evaluation else None,
            current.policy_evaluation.weighted_score
            if current.policy_evaluation else None,
        ),
        "funding_need": (
            previous_brief.funding_need if previous_brief else None,
            current_brief.funding_need if current_brief else None,
        ),
        "evidence_coverage": (
            previous_brief.evidence_coverage if previous_brief else None,
            current_brief.evidence_coverage if current_brief else None,
        ),
    }
    previous_rules = {
        item.rule_id: item.score
        for item in (
            previous.policy_evaluation.rule_evaluations
            if previous.policy_evaluation else []
        )
    }
    current_rules = {
        item.rule_id: item.score
        for item in (
            current.policy_evaluation.rule_evaluations
            if current.policy_evaluation else []
        )
    }
    metric_pairs.update({
        rule_id: (previous_rules.get(rule_id), current_rules.get(rule_id))
        for rule_id in sorted(set(previous_rules) | set(current_rules))
    })
    metric_changes = [
        DecisionMetricChange(
            metric=metric,
            before=before,
            after=after,
            direction=_direction(before, after),
        )
        for metric, (before, after) in metric_pairs.items()
        if before != after
    ]
    changed_fields = [_field_label(str(delta["field"])) for delta in confirmed_deltas]
    field_text = ", ".join(changed_fields) or "trạng thái hồ sơ"
    recommendation_changed = previous.recommendation != current.recommendation
    if recommendation_changed:
        explanation = (
            f"Quyết định thay đổi từ {_recommendation_label(previous.recommendation)} "
            f"thành {_recommendation_label(current.recommendation)} sau khi đánh giá "
            f"lại {field_text}."
        )
        stability_reason = None
    else:
        explanation = (
            f"Quyết định giữ nguyên ở mức {_recommendation_label(current.recommendation)} sau khi "
            f"đánh giá lại {field_text}."
        )
        stability_reason = (
            f"Thay đổi ở {field_text} làm cập nhật các chỉ số liên quan nhưng "
            "không vượt qua ngưỡng kiểm soát để đổi khuyến nghị cuối."
        )
    return DecisionComparison(
        case_id=current.case_id,
        previous_version=previous.decision_version,
        current_version=current.decision_version,
        previous_recommendation=previous.recommendation,
        current_recommendation=current.recommendation,
        recommendation_changed=recommendation_changed,
        metric_changes=metric_changes,
        risk_changed=(
            (previous_brief.risk_level if previous_brief else None)
            != (current_brief.risk_level if current_brief else None)
        ),
        partner_changed=(
            (
                previous_brief.partner_name,
                previous_brief.partner_product,
            )
            if previous_brief
            else (None, None)
        )
        != (
            (
                current_brief.partner_name,
                current_brief.partner_product,
            )
            if current_brief
            else (None, None)
        ),
        conditions_changed=previous.required_conditions != current.required_conditions,
        explanation=explanation,
        stability_reason=stability_reason,
        impact_steps=_impact_steps(
            previous,
            current,
            confirmed_deltas,
            metric_changes,
            recommendation_changed,
            previous.required_conditions != current.required_conditions,
        ),
        cashflow_comparison=_cashflow_comparison(previous, current),
        rule_version_impacts=_rule_version_impacts(
            history if history is not None else (previous, current)
        ),
    )
