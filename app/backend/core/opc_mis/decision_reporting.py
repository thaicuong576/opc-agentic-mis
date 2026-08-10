"""Structured, provenance-safe Decision Reports for the Founder dashboard."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.decision_confidence import evaluate_artifact_decision_confidence
from opc_mis.contracts import (
    CitationLineageStep,
    CitationRef,
    DecisionBrief,
    DecisionCashflowPoint,
    DecisionChangeSummary,
    DecisionClaim,
    DecisionDashboardMetric,
    DecisionDashboardView,
    DecisionDriver,
    DecisionNarrative,
    DecisionPrimaryVisual,
    DecisionPolicyEvaluation,
    DecisionReport,
    DecisionScheduleCoverage,
    DecisionSection,
)

_DIRECT_DECISION_SHEETS = {
    "10_CREDIT_PROFILE",
    "11_BANK_PRODUCTS",
    "12_API_CATALOG",
}
_RISK_LABELS = {
    "low": "thấp",
    "medium": "trung bình",
    "high": "cao",
    "critical": "nghiêm trọng",
}
_RECOMMENDATION_LABELS = {
    "accept": "chấp nhận",
    "accept_with_conditions": "chấp nhận kèm điều kiện",
    "reject": "từ chối",
    "need_more_data": "yêu cầu bổ sung dữ liệu",
    "request_revision": "yêu cầu điều chỉnh",
}
_FIELD_LABELS = {
    "deadline_change_days": "số ngày thay đổi tiến độ",
    "cost_change_vnd": "mức thay đổi chi phí",
    "cost_change_percent": "tỷ lệ thay đổi chi phí",
    "payment_delay_days": "thời gian chậm thanh toán",
    "payment_terms": "điều khoản thanh toán",
    "collateral_ratio_delta": "mức thay đổi tỷ lệ tài sản bảo đảm",
    "interest_rate": "lãi suất",
    "fee": "phí tài chính",
    "province_count": "số tỉnh triển khai",
    "location_scope": "phạm vi địa lý",
    "quantity": "quy mô triển khai",
    "opportunity_description": "phạm vi cơ hội",
}
_SECTION_TITLES = {
    "financial_viability": "Khả năng tài chính",
    "risk_and_execution": "Rủi ro và khả năng thực thi",
    "partner_fit": "Phương án tài chính và đối tác",
    "conditions_and_uncertainty": "Điều kiện và bất định còn lại",
}
_NUMBER_CLAIM = re.compile(
    r"(?<![\w-])(?P<number>\d+(?:[.,]\d+)*)(?:\s*(?P<scale>tỷ|triệu|nghìn|%))?",
    re.I,
)
_TECHNICAL_REFERENCE = re.compile(r"\b(?:EVD|INTAKE|TRACE|SPAN|RUN)-[A-Z0-9:-]+\b", re.I)


def _artifact_version(artifact_id: str) -> str:
    tail = artifact_id.rsplit(":", 1)[-1]
    return tail[1:] if tail.startswith("v") else tail


def _team_pack_lineage(refs: list[str]) -> list[CitationLineageStep]:
    lineage = [
        CitationLineageStep(
            source_type="calculation",
            source_id="project_cashflow",
            display_label="Project Cashflow Calculator",
        )
    ]
    for ref in refs:
        source_type = "team_pack" if ref[:2].isdigit() else "submitted_evidence"
        lineage.append(
            CitationLineageStep(
                source_type=source_type,
                source_id=ref,
                display_label=(
                    f"Team Pack · {ref.split(':', 1)[0]}"
                    if source_type == "team_pack"
                    else "Hồ sơ doanh nghiệp đã xác nhận"
                ),
            )
        )
    return lineage


def _format_billions(value: float) -> str:
    return f"{value / 1_000_000_000:.3f}".replace(".", ",")


def _funding_summary(calculation: dict[str, Any]) -> tuple[bool, float, float, str]:
    """Return a Founder-readable amount without overstating provisional results."""

    peak_gap = float(calculation.get("peak_funding_gap") or 0)
    provisional = calculation.get("calculation_status") == "provisional"
    scenario_gaps = sorted({
        float(item.get("peak_funding_gap") or 0)
        for item in calculation.get("scenarios") or []
        if isinstance(item, dict)
    })
    low = scenario_gaps[0] if scenario_gaps else peak_gap
    high = scenario_gaps[-1] if scenario_gaps else peak_gap
    if provisional and low != high:
        text = (
            f"khoảng {_format_billions(low)}–{_format_billions(high)} tỷ đồng "
            "theo hai cách tính"
        )
    elif provisional:
        text = f"khoảng {_format_billions(high)} tỷ đồng theo các cách tính đã kiểm tra"
    else:
        text = f"{_format_billions(peak_gap)} tỷ đồng"
    return provisional, low, high, text


def _hero_rule_ids(policy: DecisionPolicyEvaluation | None) -> list[str]:
    """Select at most three verified rules for the default Founder view."""

    if policy is None:
        return []
    evaluations = {item.rule_id: item for item in policy.rule_evaluations}
    selected: list[str] = []

    def add(rule_id: str) -> None:
        if rule_id in evaluations and rule_id not in selected and len(selected) < 3:
            selected.append(rule_id)

    ranked = sorted(
        (item for item in policy.rule_evaluations if item.status in {"hit", "warning"}),
        key=lambda item: (
            not item.hard_gate_triggered,
            item.weighted_points if item.weighted_points is not None else 101,
            item.score if item.score is not None else 6,
            -item.weight,
            item.rule_id not in policy.decisive_rule_ids,
            item.rule_id,
        ),
    )
    for item in ranked:
        add(item.rule_id)
    return selected


def _dashboard_view(
    *,
    calculation: dict[str, Any],
    finance_payload: dict[str, Any] | None = None,
    risk_level: str,
    selected_partner: dict[str, Any],
    partner_product: str | None,
    partner_name: str | None,
    required_conditions: list[str],
    finance_citation_id: str,
    risk_citation_id: str,
    partner_citation_id: str,
    partner_citation_ids: dict[str, str],
    policy_evaluation: DecisionPolicyEvaluation | None,
    partner_products: list[dict[str, Any]],
) -> DecisionDashboardView:
    """Choose a bounded dashboard module from verified artifact data shapes."""

    finance_payload = finance_payload or {}
    official_rows = [
        row
        for row in (finance_payload.get("official_cashflow") or [])
        if isinstance(row, dict) and row.get("month")
    ]
    official_peak_gap = max(
        (float(row.get("reserve_gap") or 0) for row in official_rows),
        default=0.0,
    )
    official_lowest_period = next(
        (
            str(row.get("month"))
            for row in official_rows
            if float(row.get("reserve_gap") or 0) == official_peak_gap
        ),
        None,
    )
    peak_gap = (
        official_peak_gap
        if official_rows
        else float(calculation.get("peak_funding_gap") or 0)
    )
    provisional, _funding_low, funding_high, funding_text = _funding_summary(calculation)
    lowest_period = official_lowest_period or (
        calculation.get("lowest_cash_period")
        or calculation.get("peak_gap_month")
    )
    evidence_coverage = calculation.get("evidence_coverage")
    risk_tone = (
        "critical" if risk_level == "critical"
        else "caution" if risk_level in {"high", "medium"}
        else "positive" if risk_level == "low"
        else "neutral"
    )
    funding_tone = "caution" if provisional else "critical" if peak_gap > 0 else "positive"
    metrics = []
    if policy_evaluation is not None:
        score = policy_evaluation.weighted_score
        metrics.append(
            DecisionDashboardMetric(
                code="weighted_score",
                label="Điểm đánh giá tổng hợp",
                value=score,
                unit="score_100",
                tone=(
                    "positive" if score is not None and score >= 85
                    else "neutral" if score is not None and score >= 70
                    else "caution" if score is not None and score >= 50
                    else "critical"
                ),
                citation_ids=[finance_citation_id, risk_citation_id],
            )
        )
    metrics.extend([
        DecisionDashboardMetric(
            code="funding_need",
            label=(
                "Khoảng thiếu dự trữ lớn nhất"
                if official_rows
                else "Khoản thiếu vốn tạm tính" if provisional
                else "Nhu cầu vốn cực đại"
            ),
            value=(peak_gap if official_rows else funding_high if provisional else peak_gap),
            unit="VND",
            tone=funding_tone,
            citation_ids=[finance_citation_id],
        ),
        DecisionDashboardMetric(
            code="risk_level",
            label="Mức rủi ro",
            value=risk_level,
            tone=risk_tone,
            citation_ids=[risk_citation_id],
        ),
    ])
    if lowest_period:
        metrics.insert(
            1,
            DecisionDashboardMetric(
                code="lowest_cash_period",
                label="Kỳ áp lực nhất",
                value=str(lowest_period),
                tone="caution" if peak_gap > 0 else "neutral",
                citation_ids=[finance_citation_id],
            ),
        )

    margin_rule = next(
        (
            item
            for item in (policy_evaluation.rule_evaluations if policy_evaluation else [])
            if item.rule_id == "RR-003" and item.raw_value is not None
        ),
        None,
    )
    if margin_rule is not None:
        margin = float(margin_rule.raw_value)
        threshold = float(margin_rule.threshold or 0)
        metrics.insert(
            2 if lowest_period else 1,
            DecisionDashboardMetric(
                code="gross_margin",
                label="Biên lợi nhuận gộp",
                value=margin,
                unit="ratio",
                tone=(
                    "positive" if threshold and margin >= threshold
                    else "caution" if threshold and margin >= threshold * 0.8
                    else "critical"
                ),
                citation_ids=margin_rule.citation_ids or [finance_citation_id],
            ),
        )

    if evidence_coverage is not None:
        metrics.append(
            DecisionDashboardMetric(
                code="evidence_coverage",
                label="Bao phủ bằng chứng",
                value=evidence_coverage,
                unit="ratio",
                tone="positive" if float(evidence_coverage) >= 0.9 else "caution",
                citation_ids=[finance_citation_id],
            )
        )

    points: list[DecisionCashflowPoint] = []
    point_rows = official_rows or (calculation.get("periods") or [])
    for row in point_rows:
        if not isinstance(row, dict):
            continue
        period = row.get("month") if official_rows else row.get("period")
        if not period:
            continue
        try:
            points.append(
                DecisionCashflowPoint(
                    period=str(period),
                    closing_cash=float(
                        row.get("projected_closing_cash")
                        if official_rows
                        else row.get("closing_cash") or 0
                    ),
                    reserve_gap=float(row.get("reserve_gap") or 0),
                    expected_cash_in=(
                        float(row["expected_cash_in"])
                        if official_rows and row.get("expected_cash_in") is not None
                        else None
                    ),
                    expected_cash_out=(
                        float(row["expected_cash_out"])
                        if official_rows and row.get("expected_cash_out") is not None
                        else None
                    ),
                    reserve_minimum=(
                        float(row["cash_reserve_minimum"])
                        if official_rows and row.get("cash_reserve_minimum") is not None
                        else None
                    ),
                )
            )
        except (TypeError, ValueError):
            continue

    if len(points) >= 3:
        primary_visual = DecisionPrimaryVisual(
            type="cashflow_timeline",
            title=(
                "Dòng tiền tạm tính theo dữ liệu hiện có"
                if provisional
                else "Áp lực vốn tập trung tại kỳ dòng tiền thấp nhất"
            ),
            takeaway=(
                (
                    f"Hai cách tính cho thấy khoản thiếu vốn tạm tính là {funding_text}"
                    if provisional
                    else f"Khoảng thiếu hụt vốn cực đại là {_format_billions(peak_gap)} tỷ đồng"
                )
                + (f" tại {lowest_period}." if lowest_period else ".")
            ),
            points=points,
            citation_ids=[finance_citation_id],
        )
    else:
        primary_visual = DecisionPrimaryVisual(
            type="decision_drivers",
            title="Các yếu tố dẫn tới khuyến nghị",
            takeaway=(
                "Hồ sơ không có đủ chuỗi thời gian để vẽ biểu đồ; hệ thống chỉ "
                "trình bày các driver đã được kiểm chứng."
            ),
            citation_ids=[finance_citation_id, risk_citation_id],
        )

    risk_label = _RISK_LABELS.get(risk_level, "chưa xác định")
    drivers = [
        DecisionDriver(
            code="finance",
            label="Thanh khoản",
            finding=(
                (
                    f"Khoản thiếu vốn tạm tính là {funding_text}."
                    if provisional
                    else f"Thiếu hụt vốn cực đại {_format_billions(peak_gap)} tỷ đồng."
                )
                if peak_gap > 0
                else "Chưa ghi nhận khoảng thiếu hụt vốn trong mô hình."
            ),
            impact=(
                required_conditions[0]
                if required_conditions
                else "Không kích hoạt điều kiện tài chính bổ sung."
            ),
            tone=funding_tone,
            citation_ids=[finance_citation_id],
        ),
        DecisionDriver(
            code="risk",
            label="Rủi ro thực thi",
            finding=f"Mức rủi ro tổng hợp: {risk_label}.",
            impact=(
                "Không nên phê duyệt vô điều kiện trước khi xử lý các kiểm soát được nêu."
                if risk_level in {"high", "critical"}
                else "Không có cảnh báo rủi ro cấp cao buộc phải dừng quyết định."
            ),
            tone=risk_tone,
            citation_ids=[risk_citation_id],
        ),
    ]
    if selected_partner and partner_product:
        drivers.append(
            DecisionDriver(
                code="partner",
                label="Phương án vốn",
                finding=(
                    f"{partner_product}"
                    + (f" của {partner_name}." if partner_name else ".")
                ),
                impact="Có phương án đối tác để tiếp tục xem xét thay vì loại bỏ cơ hội ngay.",
                tone="positive",
                citation_ids=[partner_citation_id],
            )
        )
    drivers.append(
        DecisionDriver(
            code="evidence",
            label="Chất lượng bằng chứng",
            finding=(
                f"Đã đo được mức bao phủ {float(evidence_coverage):.0%}."
                if evidence_coverage is not None
                else "Chưa đo được mức bao phủ bằng chứng trọng yếu."
            ),
            impact=(
                "Các driver trọng yếu có mức bao phủ cao."
                if evidence_coverage is not None and float(evidence_coverage) >= 0.9
                else "Giữ điều kiện xác minh trước khi Founder ra quyết định cuối."
            ),
            tone=(
                "positive" if evidence_coverage is not None and float(evidence_coverage) >= 0.9
                else "caution"
            ),
            citation_ids=[finance_citation_id],
        )
    )
    reference_amount = peak_gap
    partner_candidates = [
        {
            "product_id": str(
                product.get("bank_product_id")
                or product.get("product_id")
                or product.get("id")
                or ""
            ),
            "bank": product.get("bank") or product.get("bank_name"),
            "product_name": product.get("product_name") or product.get("name"),
            "minimum_amount": product.get("minimum_amount"),
            "annual_rate_or_fee": product.get("annual_rate_or_fee"),
            "processing_fee_rate": product.get("processing_fee_rate"),
            "collateral_ratio": product.get("collateral_ratio"),
            "collateral_cash_required": (
                reference_amount * float(product.get("collateral_ratio") or 0)
                if reference_amount > 0
                else None
            ),
            "automation_level": product.get("automation_level"),
            "fit_note": product.get("fit_note"),
            "meets_minimum_amount": (
                reference_amount >= float(product.get("minimum_amount") or 0)
                if reference_amount > 0
                else None
            ),
            "selected_for_review": product is selected_partner,
            "citation_ids": [
                partner_citation_ids.get(
                    str(
                        product.get("bank_product_id")
                        or product.get("product_id")
                        or product.get("id")
                        or ""
                    ),
                    partner_citation_id,
                )
            ],
        }
        for product in partner_products
    ]
    coverage_payload = finance_payload.get("schedule_coverage") or {}
    schedule_coverage = None
    try:
        if coverage_payload:
            schedule_coverage = DecisionScheduleCoverage(
                **coverage_payload,
                citation_ids=[finance_citation_id],
            )
    except (TypeError, ValueError):
        schedule_coverage = None

    return DecisionDashboardView(
        metrics=metrics,
        primary_visual=primary_visual,
        schedule_coverage=schedule_coverage,
        drivers=drivers,
        hero_rule_ids=_hero_rule_ids(policy_evaluation),
        policy_evaluation=policy_evaluation,
        partner_candidates=partner_candidates,
    )


def _canonical_decimal(value: Decimal) -> str:
    normalized = value.normalize()
    if normalized == normalized.to_integral():
        return str(normalized.quantize(Decimal("1")))
    return format(normalized, "f").rstrip("0").rstrip(".")


def _parse_display_number(raw: str, scale: str | None) -> Decimal | None:
    separators = [char for char in raw if char in ".,"]
    normalized = raw
    if separators:
        if len(separators) > 1:
            normalized = raw.replace(".", "").replace(",", "")
        else:
            separator = separators[0]
            left, right = raw.split(separator, 1)
            if scale and scale != "%":
                normalized = f"{left}.{right}"
            elif len(right) == 3 and left != "0":
                normalized = f"{left}{right}"
            else:
                normalized = f"{left}.{right}"
    try:
        number = Decimal(normalized)
    except InvalidOperation:
        return None
    multiplier = {
        "tỷ": Decimal("1000000000"),
        "triệu": Decimal("1000000"),
        "nghìn": Decimal("1000"),
        "%": Decimal("0.01"),
    }.get((scale or "").lower(), Decimal("1"))
    return number * multiplier


def _numeric_fingerprints(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set().union(*(_numeric_fingerprints(item) for item in value.values()), set())
    if isinstance(value, (list, tuple, set)):
        return set().union(*(_numeric_fingerprints(item) for item in value), set())
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float, Decimal)):
        return {_canonical_decimal(Decimal(str(value)))}
    fingerprints: set[str] = set()
    for match in _NUMBER_CLAIM.finditer(str(value)):
        parsed = _parse_display_number(
            match.group("number"),
            match.group("scale"),
        )
        if parsed is not None:
            fingerprints.add(_canonical_decimal(parsed))
    return fingerprints


def _validated_authored_narrative(
    raw: dict[str, Any] | DecisionNarrative,
    *,
    finance_assessment: FinanceAssessment,
    risk_assessment: RiskAssessment,
    policy_evaluation: DecisionPolicyEvaluation | None,
    partner_products: list[dict[str, Any]],
    confirmed_changes: list[dict[str, Any]],
) -> DecisionNarrative:
    try:
        narrative = DecisionNarrative.model_validate(raw)
    except ValidationError as error:
        raise ValueError(f"Invalid authored narrative or citation source: {error}") from error
    text = " ".join([
        narrative.executive_rationale,
        *[f"{block.lead} {block.body}" for block in narrative.blocks],
    ])
    if _TECHNICAL_REFERENCE.search(text):
        raise ValueError("Decision narrative cannot expose raw technical references.")
    allowed_numbers = set().union(
        _numeric_fingerprints(finance_assessment.calculation),
        _numeric_fingerprints(finance_assessment.payload),
        _numeric_fingerprints(risk_assessment.payload),
        _numeric_fingerprints(
            policy_evaluation.model_dump(mode="json")
            if policy_evaluation is not None
            else {}
        ),
        _numeric_fingerprints(partner_products),
        _numeric_fingerprints(confirmed_changes),
    )
    claimed_numbers = _numeric_fingerprints(text)
    unsupported = sorted(claimed_numbers - allowed_numbers)
    if unsupported:
        raise ValueError(
            f"Decision narrative contains unsupported numeric claim(s): {unsupported}"
        )
    return narrative


def compose_decision_report(
    *,
    case_id: str,
    revision_id: str,
    decision_version: int,
    decision_draft: DecisionDraft,
    finance_assessment: FinanceAssessment,
    risk_assessment: RiskAssessment,
    partner_products: list[dict[str, Any]],
    confirmed_changes: list[dict[str, Any]],
    authored_narrative: dict[str, Any] | DecisionNarrative | None = None,
) -> DecisionReport:
    evaluated_candidates = (
        decision_draft.payload.get("partner_option_evaluation", {}).get("candidates")
        or []
    )
    if evaluated_candidates:
        # Prefer the deterministic, revision-aware projection. The original
        # Team Pack rows remain untouched and continue to be the citation root.
        partner_products = [dict(candidate) for candidate in evaluated_candidates]
    calculation = finance_assessment.calculation or {}
    peak_gap = float(calculation.get("peak_funding_gap") or 0)
    provisional, _funding_low, _funding_high, funding_amount_text = _funding_summary(
        calculation
    )
    evidence_coverage = calculation.get("evidence_coverage")
    risk_level = str(risk_assessment.payload.get("risk_level") or "unknown").lower()
    required_conditions = list(
        decision_draft.payload.get("required_actions") or []
    )
    partner_product = decision_draft.payload.get("partner_recommendation")
    selected_partner = (
        next(
            (
                product
                for product in partner_products
                if (product.get("product_name") or product.get("name")) == partner_product
            ),
            {},
        )
        if partner_product
        else {}
    )
    partner_id = str(
        selected_partner.get("product_id")
        or selected_partner.get("bank_product_id")
        or selected_partner.get("id")
        or "approved-product"
    )
    partner_name = (
        selected_partner.get("bank_name")
        or selected_partner.get("bank")
        or selected_partner.get("partner_name")
    )

    finance_citation_id = f"CIT-FINANCE-V{decision_version}"
    risk_citation_id = f"CIT-RISK-V{decision_version}"
    partner_citation_id = f"CIT-PARTNER-V{decision_version}"
    partner_citation_ids: dict[str, str] = {}
    citations = [
        CitationRef(
            citation_id=finance_citation_id,
            source_type="agent_artifact",
            source_id=finance_assessment.artifact_id,
            display_label=(
                f"Finance Assessment v{_artifact_version(finance_assessment.artifact_id)}"
            ),
            lineage=_team_pack_lineage(finance_assessment.evidence_refs),
        ),
        CitationRef(
            citation_id=risk_citation_id,
            source_type="agent_artifact",
            source_id=risk_assessment.artifact_id,
            display_label=f"Risk Assessment v{_artifact_version(risk_assessment.artifact_id)}",
            lineage=[
                *[
                    CitationLineageStep(
                        source_type="risk_rule",
                        source_id=code,
                        display_label=f"Quy tắc rủi ro {code}",
                    )
                    for code in risk_assessment.rule_codes
                ],
                *[
                    CitationLineageStep(
                        source_type="team_pack",
                        source_id=ref,
                        display_label=f"Team Pack · {ref.split(':', 1)[0]}",
                    )
                    for ref in risk_assessment.evidence_refs
                    if ref[:2].isdigit()
                ],
            ],
        ),
    ]
    for index, product in enumerate(partner_products, start=1):
        product_id = str(
            product.get("product_id")
            or product.get("bank_product_id")
            or product.get("id")
            or f"approved-product-{index}"
        )
        citation_id = (
            f"CIT-PARTNER-V{decision_version}"
            if product is selected_partner
            else f"CIT-PARTNER-V{decision_version}-{index}"
        )
        partner_citation_ids[product_id] = citation_id
        citations.append(
            CitationRef(
                citation_id=citation_id,
                source_type="team_pack",
                source_id=f"11_BANK_PRODUCTS:{product_id}",
                display_label=(
                    "Tiêu chí sản phẩm tài chính · "
                    f"{product.get('product_name') or product.get('name') or product_id}"
                ),
                lineage=[],
            )
        )
    if selected_partner:
        partner_citation_id = partner_citation_ids.get(partner_id, partner_citation_id)
    else:
        partner_citation_id = finance_citation_id

    change_summary = []
    for index, raw_change in enumerate(confirmed_changes, start=1):
        change_id = f"CIT-CHANGE-{decision_version}-{index}"
        citations.append(
            CitationRef(
                citation_id=change_id,
                source_type="confirmed_change",
                source_id=f"{revision_id}:{raw_change['field']}",
                display_label=(
                    "Thay đổi đã xác nhận · "
                    f"{_FIELD_LABELS.get(raw_change['field'], 'dữ kiện nghiệp vụ')}"
                ),
                lineage=[
                    CitationLineageStep(
                        source_type="submitted_evidence",
                        source_id=ref,
                        display_label="Nguồn thay đổi đã được Founder xác nhận",
                    )
                    for ref in raw_change.get("source_refs", [])
                ],
            )
        )
        change_summary.append(
            DecisionChangeSummary(
                change_type=raw_change["change_type"],
                field=raw_change["field"],
                before=raw_change.get("before"),
                after=raw_change.get("after"),
                unit=raw_change["unit"],
                citation_ids=[change_id],
            )
        )

    recommendation = decision_draft.recommendation or "need_more_data"
    recommendation_label = _RECOMMENDATION_LABELS.get(
        recommendation,
        "chuyển Founder xem xét",
    )
    risk_label = _RISK_LABELS.get(risk_level, "chưa xác định")
    funding_text = (
        (
            f"Trong phần dữ liệu đã có lịch, khoản thiếu vốn lớn nhất tạm tính là {funding_amount_text}. "
            "Phần chưa có lịch được giữ là chưa biết và cần bổ sung để hoàn thiện mô hình dòng tiền toàn hợp đồng."
            if provisional
            else f"Nhu cầu vốn cực đại dự kiến là {_format_billions(peak_gap)} tỷ đồng."
        )
        if peak_gap > 0
        else "Mô hình dòng tiền chưa ghi nhận khoảng thiếu hụt vốn."
    )
    partner_text = (
        f"Phương án đang được đưa vào vòng xem xét là {partner_product} của {partner_name}."
        if partner_product and partner_name
        else "Chưa có phương án đối tác đủ căn cứ để khuyến nghị."
    )
    condition_text = (
        required_conditions[0]
        if required_conditions
        else "Không có điều kiện bảo vệ bổ sung được kích hoạt."
    )
    confidence_assessment = evaluate_artifact_decision_confidence(
        finance_assessment,
        risk_assessment,
    )
    factor_citations = {
        "evidence_coverage": [finance_citation_id],
        "finance_lineage": [finance_citation_id],
        "risk_lineage": [risk_citation_id],
        "cross_agent_consistency": [finance_citation_id, risk_citation_id],
        "critical_evidence_penalty": [finance_citation_id, risk_citation_id],
        "policy_safety_cap": [finance_citation_id, risk_citation_id],
    }
    confidence_factors = [
        factor.model_copy(update={
            "citation_ids": factor_citations.get(factor.code, []),
        })
        for factor in confidence_assessment.factors
    ]
    narrative = (
        _validated_authored_narrative(
            authored_narrative,
            finance_assessment=finance_assessment,
            risk_assessment=risk_assessment,
            policy_evaluation=decision_draft.policy_evaluation,
            partner_products=partner_products,
            confirmed_changes=confirmed_changes,
        )
        if authored_narrative is not None
        else None
    )
    citation_ids_by_source = {
        "finance": [finance_citation_id],
        "risk": [risk_citation_id],
        "partner": [partner_citation_id],
    }
    authored_sections = (
        [
            DecisionSection(
                section_id=block.section_id,
                title=_SECTION_TITLES[block.section_id],
                claims=[
                    DecisionClaim(
                        claim_id=f"authored-{block.section_id}",
                        lead=block.lead,
                        text=block.body,
                        citation_ids=list(dict.fromkeys(
                            citation_id
                            for source in block.citation_sources
                            for citation_id in citation_ids_by_source[source]
                        )),
                    )
                ],
            )
            for block in narrative.blocks
        ]
        if narrative
        else None
    )
    policy_evaluation = decision_draft.policy_evaluation
    if policy_evaluation is not None:
        owner_citations = {
            "Data & Finance Agent": [finance_citation_id],
            "Risk & Compliance Agent": [risk_citation_id],
            "Decision & Partner Agent": [finance_citation_id, risk_citation_id],
        }
        policy_evaluation = policy_evaluation.model_copy(update={
            "rule_evaluations": [
                item.model_copy(update={
                    "citation_ids": owner_citations[item.owner_agent],
                })
                for item in policy_evaluation.rule_evaluations
            ],
        })
    report = DecisionReport(
        report_id=f"{case_id}:decision-report:v{decision_version}",
        case_id=case_id,
        revision_id=revision_id,
        decision_version=decision_version,
        recommendation=recommendation,
        executive_rationale=narrative.executive_rationale if narrative else (
            f"Hồ sơ được khuyến nghị {recommendation_label}. Khả năng tài chính, mức "
            f"rủi ro {risk_label} và điều kiện thực thi đã được đối chiếu từ "
            "các đánh giá chuyên trách."
        ),
        sections=authored_sections or [
            DecisionSection(
                section_id="financial_viability",
                title="Khả năng tài chính",
                claims=[
                    DecisionClaim(
                        claim_id="financial-gap",
                        text=funding_text,
                        citation_ids=[finance_citation_id],
                    )
                ],
            ),
            DecisionSection(
                section_id="risk_and_execution",
                title="Rủi ro và khả năng thực thi",
                claims=[
                    DecisionClaim(
                        claim_id="risk-level",
                        text=f"Mức rủi ro tổng hợp được đánh giá là {risk_label}.",
                        citation_ids=[risk_citation_id],
                    )
                ],
            ),
            DecisionSection(
                section_id="partner_fit",
                title="Phương án tài chính và đối tác",
                claims=[
                    DecisionClaim(
                        claim_id="partner-option",
                        text=partner_text,
                        citation_ids=[partner_citation_id],
                    )
                ],
            ),
            DecisionSection(
                section_id="conditions_and_uncertainty",
                title="Điều kiện và bất định còn lại",
                claims=[
                    DecisionClaim(
                        claim_id="protective-condition",
                        text=condition_text,
                        citation_ids=[finance_citation_id, risk_citation_id],
                    )
                ],
            ),
        ],
        decisive_reasons=(
            [block.body for block in narrative.blocks]
            if narrative
            else [
            funding_text,
            f"Mức rủi ro tổng hợp là {risk_label}.",
            partner_text,
            ]
        ),
        required_conditions=required_conditions,
        confidence=confidence_assessment.level,
        confidence_score=confidence_assessment.score,
        confidence_basis=confidence_assessment.basis,
        confidence_factors=confidence_factors,
        citations=citations,
        decision_brief=DecisionBrief(
            funding_need=peak_gap,
            risk_level=risk_level,
            evidence_coverage=evidence_coverage,
            partner_product=partner_product,
            partner_name=partner_name,
            protective_condition=required_conditions[0] if required_conditions else None,
        ),
        change_summary=change_summary,
        policy_evaluation=policy_evaluation,
        dashboard_view=_dashboard_view(
            calculation=calculation,
            finance_payload=finance_assessment.payload,
            risk_level=risk_level,
            selected_partner=selected_partner,
            partner_product=partner_product,
            partner_name=partner_name,
            required_conditions=required_conditions,
            finance_citation_id=finance_citation_id,
            risk_citation_id=risk_citation_id,
            partner_citation_id=partner_citation_id,
            partner_citation_ids=partner_citation_ids,
            policy_evaluation=policy_evaluation,
            partner_products=partner_products,
        ),
    )
    validate_decision_report_sources(
        report,
        finance_artifact_id=finance_assessment.artifact_id,
        risk_artifact_id=risk_assessment.artifact_id,
    )
    return report


def validate_decision_report_sources(
    report: DecisionReport,
    *,
    finance_artifact_id: str,
    risk_artifact_id: str,
) -> None:
    allowed_artifacts = {finance_artifact_id, risk_artifact_id}
    for citation in report.citations:
        if (
            citation.source_type == "agent_artifact"
            and citation.source_id not in allowed_artifacts
        ):
            raise ValueError(
                f"Agent artifact {citation.source_id} is not allowed in this report."
            )
        if citation.source_type == "team_pack":
            sheet = citation.source_id.split(":", 1)[0]
            if sheet not in _DIRECT_DECISION_SHEETS:
                raise ValueError(
                    f"Team Pack source {citation.source_id} is not allowed for Decision."
                )
