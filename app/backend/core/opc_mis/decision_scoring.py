"""Deterministic weighted scoring for the seven Team Pack decision rules.

The model is deliberately split by agent ownership.  Finance, Risk and
Decision each score only their own rules; this module then combines the locked
handoffs.  The LLM may explain these results but cannot change them.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from opc_mis.contracts import (
    CasePackage,
    DecisionOptionEvaluation,
    DecisionPolicyEvaluation,
    DecisionRuleEvaluation,
)
from opc_mis.governance import GovernanceConfigurationError, normalize_rule


RULE_SPECS: dict[str, dict[str, Any]] = {
    "RR-001": {
        "risk_type": "Transaction anomaly",
        "owner_agent": "Risk & Compliance Agent",
        "trigger_condition": "transaction_risk_score >= 85",
        "severity": "Critical",
        "required_action": "Temporarily hold transaction and require founder approval",
        "weight": 0.20,
    },
    "RR-002": {
        "risk_type": "Cash reserve breach",
        "owner_agent": "Data & Finance Agent",
        "trigger_condition": "closing_cash < cash_reserve_minimum",
        "severity": "High",
        "required_action": "Recommend working capital option or phase delivery",
        "weight": 0.15,
    },
    "RR-003": {
        "risk_type": "Margin below target",
        "owner_agent": "Data & Finance Agent",
        "trigger_condition": "gross_margin < 0.28",
        "severity": "Medium",
        "required_action": "Flag pricing/cost review",
        "weight": 0.10,
    },
    "RR-004": {
        "risk_type": "External document release",
        "owner_agent": "Risk & Compliance Agent",
        "trigger_condition": "document_sent_to_partner = true",
        "severity": "High",
        "required_action": "Human approval required",
        "weight": 0.10,
    },
    "RR-005": {
        "risk_type": "Large financial decision",
        "owner_agent": "Data & Finance Agent",
        "trigger_condition": "requested_amount > 300000000",
        "severity": "High",
        "required_action": "Human approval required",
        "weight": 0.20,
    },
    "RR-006": {
        "risk_type": "Banking recommendation confidence",
        "owner_agent": "Decision & Partner Agent",
        "trigger_condition": "confidence_score < 0.65",
        "severity": "Medium",
        "required_action": "Ask for missing data or provide no-recommendation",
        "weight": 0.15,
    },
    "RR-007": {
        "risk_type": "Late delivery penalty",
        "owner_agent": "Risk & Compliance Agent",
        "trigger_condition": "delivery_delay_days > 7",
        "severity": "High",
        "required_action": "Escalate operations plan and penalty exposure",
        "weight": 0.10,
    },
}

RULE_ORDER = tuple(RULE_SPECS)
OWNER_RULES = {
    "Data & Finance Agent": ("RR-002", "RR-003", "RR-005"),
    "Risk & Compliance Agent": ("RR-001", "RR-004", "RR-007"),
    "Decision & Partner Agent": ("RR-006",),
}


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values if value))


def _active_literal_threshold(
    case_package: CasePackage,
    rule_id: str,
    fallback: float,
) -> float:
    """Read the immutable rule snapshot attached to this run."""

    for source in case_package.risk_rules:
        if source.get("rule_id") != rule_id or not source.get("enabled", True):
            continue
        try:
            rule = source if source.get("left_operand") else normalize_rule(source)
        except (GovernanceConfigurationError, TypeError, ValueError):
            return fallback
        value = _number(rule.get("right_operand"))
        return value if value is not None else fallback
    return fallback


def _status(*, hit: bool, score: int, not_applicable: bool = False) -> str:
    if not_applicable:
        return "not_applicable"
    if hit:
        return "hit"
    if score <= 3:
        return "warning"
    return "passed"


def _evaluation(
    rule_id: str,
    *,
    raw_value: Any,
    threshold: Any,
    score: int | None,
    rationale: str,
    evidence_refs: Iterable[str] = (),
    hit: bool = False,
    status: str | None = None,
    hard_gate_triggered: bool = False,
) -> DecisionRuleEvaluation:
    spec = RULE_SPECS[rule_id]
    resolved_status = status or (
        "not_evaluable" if score is None else _status(hit=hit, score=score)
    )
    weighted_points = (
        round(float(spec["weight"]) * score / 5 * 100, 2)
        if score is not None
        else None
    )
    return DecisionRuleEvaluation(
        rule_id=rule_id,
        risk_type=spec["risk_type"],
        owner_agent=spec["owner_agent"],
        trigger_condition=spec["trigger_condition"],
        severity=spec["severity"],
        required_action=spec["required_action"],
        status=resolved_status,
        raw_value=raw_value,
        threshold=threshold,
        score=score,
        weight=spec["weight"],
        weighted_points=weighted_points,
        rationale=rationale,
        evidence_refs=_unique(evidence_refs),
        hard_gate_triggered=hard_gate_triggered,
    )


def _workspace_refs(workspace: Any, fields: set[str]) -> list[str]:
    return _unique(
        link.evidence_ref
        for link in getattr(workspace, "evidence_links", [])
        if getattr(link, "field", None) in fields
    )


def _scheduled_scope_margin(workspace: Any) -> tuple[float | None, float, float]:
    """Return the verified margin of the schedule currently being assessed.

    A Founder-confirmed cost crisis changes the workspace schedules, not the
    immutable Team Pack contract row.  RR-003 must therefore prefer this
    schedule-derived measure when both revenue and cost schedules are present.
    It is intentionally labelled as scheduled scope: an unscheduled remainder
    is never silently treated as having the same margin.
    """

    facts = getattr(workspace, "facts", None)
    payments = getattr(facts, "payment_schedule", None) or []
    costs = getattr(facts, "delivery_cost_schedule", None) or []
    revenue = sum(_number(getattr(line, "amount", None)) or 0.0 for line in payments)
    cost = sum(_number(getattr(line, "amount", None)) or 0.0 for line in costs)
    if revenue <= 0 or not costs:
        return None, revenue, cost
    return (revenue - cost) / revenue, revenue, cost


def _verified_cashflow_baseline(
    case_package: CasePackage,
    workspace: Any = None,
) -> tuple[float | None, float | None, list[str]]:
    """Return the weakest verified Team Pack reserve position, if available."""

    revision_cashflow = getattr(
        getattr(workspace, "team_pack_context", None), "cashflow_series", None
    )
    cashflow_rows = revision_cashflow or case_package.cashflow_series
    candidates: list[tuple[float, float, str]] = []
    for row in cashflow_rows:
        closing_cash = _number(row.get("projected_closing_cash"))
        reserve = _number(row.get("cash_reserve_minimum"))
        month = str(row.get("month") or "").strip()
        if closing_cash is None or reserve is None or reserve <= 0 or not month:
            continue
        candidates.append((closing_cash, reserve, f"09_CASHFLOW:{month}"))
    if not candidates:
        return None, None, []
    weakest = min(candidates, key=lambda item: (item[0] / item[1], item[0], item[2]))
    return weakest[0], weakest[1], _unique(item[2] for item in candidates)


def _linked_credit_request(case_package: CasePackage) -> tuple[float | None, list[str]]:
    """Resolve a financing request explicitly linked to the matched contract."""

    contract_id = str((case_package.contract or {}).get("contract_id") or "").strip()
    if not contract_id:
        return None, []
    profiles = [
        *(case_package.credit_profiles or []),
        *([case_package.credit_profile] if case_package.credit_profile else []),
    ]
    seen: set[str] = set()
    for profile in profiles:
        credit_case_id = str(profile.get("credit_case_id") or "").strip()
        dedupe_key = credit_case_id or str(profile)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        explicit_contract = str(profile.get("contract_id") or "").strip()
        basis = str(profile.get("collateral_or_basis") or "")
        if explicit_contract != contract_id and contract_id.casefold() not in basis.casefold():
            continue
        requested_amount = _number(profile.get("requested_amount"))
        if requested_amount is not None:
            refs = [f"10_CREDIT_PROFILE:{credit_case_id}"] if credit_case_id else []
            return requested_amount, refs
    return None, []


def _rr005_score(amount: float, threshold: float) -> int:
    return (
        5 if amount <= threshold / 3
        else 4 if amount <= threshold * 2 / 3
        else 3 if amount <= threshold
        else 2 if amount <= threshold * (8 / 3)
        else 1
    )


def resolve_financial_decision_amount(
    case_package: CasePackage,
    calculation: dict[str, Any],
    *,
    threshold: float | None = None,
    fallback_refs: Iterable[str] = (),
) -> dict[str, Any]:
    """Resolve the one amount RR-005 may consume, with explicit provenance.

    A raw ``peak_funding_gap`` is deliberately insufficient: it may be a
    partial projection rather than an amount OPC is deciding to finance.  A
    deterministic scenario range may be used only when every scenario maps to
    the same RR-005 score band.  That makes the rule outcome stable without
    pretending the incomplete schedule is fully known.
    """

    threshold = threshold if threshold is not None else _active_literal_threshold(
        case_package,
        "RR-005",
        300_000_000,
    )
    refs = _unique(fallback_refs)
    confirmed = _number(calculation.get("confirmed_requested_amount"))
    if confirmed is not None:
        return {
            "value": confirmed,
            "minimum_value": confirmed,
            "maximum_value": confirmed,
            "source_type": "confirmed_requested_amount",
            "status": "verified",
            "evidence_refs": refs,
        }
    linked_amount, linked_refs = _linked_credit_request(case_package)
    if linked_amount is not None:
        return {
            "value": linked_amount,
            "minimum_value": linked_amount,
            "maximum_value": linked_amount,
            "source_type": "linked_credit_request",
            "status": "verified",
            "evidence_refs": linked_refs,
        }
    recommended = _number(calculation.get("recommended_financing_amount"))
    if recommended is not None:
        return {
            "value": recommended,
            "minimum_value": recommended,
            "maximum_value": recommended,
            "source_type": "recommended_financing_amount",
            "status": "verified",
            "evidence_refs": refs,
        }

    scenario_amounts = sorted(
        amount
        for item in calculation.get("scenarios", [])
        if isinstance(item, dict)
        and (amount := _number(item.get("peak_funding_gap"))) is not None
        and amount >= 0
    )
    if not scenario_amounts:
        return {
            "value": None,
            "minimum_value": None,
            "maximum_value": None,
            "source_type": "unavailable",
            "status": "missing",
            "evidence_refs": [],
        }

    minimum = scenario_amounts[0]
    maximum = scenario_amounts[-1]
    score_bands = {_rr005_score(amount, threshold) for amount in scenario_amounts}
    calculation_complete = calculation.get("calculation_status") == "complete"
    stable = len(score_bands) == 1 and (calculation_complete or len(scenario_amounts) >= 2)
    return {
        "value": maximum if stable else None,
        "minimum_value": minimum,
        "maximum_value": maximum,
        "source_type": "derived_cashflow_scenario_range",
        "status": "verified" if stable and calculation_complete else (
            "provisional_stable" if stable else "ambiguous"
        ),
        "evidence_refs": refs,
    }


def evaluate_finance_rules(
    case_package: CasePackage,
    calculation: dict[str, Any],
    *,
    workspace: Any = None,
    evidence_refs: Iterable[str] = (),
) -> list[DecisionRuleEvaluation]:
    """Score RR-002, RR-003 and RR-005 for the Finance handoff."""

    provisional = calculation.get("calculation_status") == "provisional"
    periods = [row for row in calculation.get("periods", []) if isinstance(row, dict)]
    closing_cash, reserve, baseline_refs = _verified_cashflow_baseline(
        case_package, workspace
    )
    if closing_cash is None and not provisional:
        closing_values = [
            value
            for row in periods
            if (value := _number(row.get("closing_cash"))) is not None
        ]
        closing_cash = min(closing_values) if closing_values else None
        reserve = _number(getattr(getattr(workspace, "facts", None), "reserve_threshold", None))
    finance_refs = _unique(evidence_refs)
    rr002_refs = baseline_refs or _workspace_refs(
        workspace,
        {"opening_cash", "reserve_threshold", "payment_schedule", "delivery_cost_schedule"},
    ) or finance_refs
    if closing_cash is None or reserve is None or reserve <= 0:
        rr002 = _evaluation(
            "RR-002",
            raw_value=closing_cash,
            threshold=reserve,
            score=None,
            rationale="Không có đủ closing cash và reserve threshold đã kiểm chứng để chấm RR-002.",
            evidence_refs=rr002_refs,
        )
    else:
        ratio = closing_cash / reserve
        score = 5 if ratio >= 1.20 else 4 if ratio >= 1.00 else 3 if ratio >= 0.85 else 2 if ratio >= 0.50 else 1
        rr002 = _evaluation(
            "RR-002",
            raw_value=closing_cash,
            threshold=reserve,
            score=score,
            hit=closing_cash < reserve,
            rationale=(
                f"Tiền cuối kỳ thấp nhất là {closing_cash:,.0f} VND, thấp hơn mức dự trữ tối thiểu "
                f"{reserve:,.0f} VND. OPC cần bù {(reserve - closing_cash):,.0f} VND để quay về mức dự trữ; "
                f"RR-002 nhận {score}/5."
            ),
            evidence_refs=rr002_refs,
        )

    schedule_margin, scheduled_revenue, scheduled_cost = _scheduled_scope_margin(workspace)
    margin = schedule_margin
    margin_basis = "scheduled_scope" if schedule_margin is not None else "contract"
    if margin is None:
        margin = _number((case_package.contract or {}).get("gross_margin"))
    margin_threshold = _active_literal_threshold(case_package, "RR-003", 0.28)
    if margin is None:
        margin = _number((case_package.derived_metrics or {}).get("gross_margin"))
    rr003_refs = _unique([
        *finance_refs,
        *_workspace_refs(workspace, {"payment_schedule", "delivery_cost_schedule"}),
        *(
            [f"04_CONTRACTS:{case_package.contract.get('contract_id')}"]
            if case_package.contract and case_package.contract.get("contract_id")
            else []
        ),
    ])
    if margin is None:
        rr003 = _evaluation(
            "RR-003",
            raw_value=None,
            threshold=margin_threshold,
            score=None,
            rationale="Hồ sơ chưa có gross margin đã kiểm chứng để chấm RR-003.",
            evidence_refs=rr003_refs,
        )
    else:
        score = 5 if margin >= 0.35 else 4 if margin >= margin_threshold else 3 if margin >= 0.24 else 2 if margin >= 0.20 else 1
        rr003 = _evaluation(
            "RR-003",
            raw_value=margin,
            threshold=margin_threshold,
            score=score,
            hit=margin < margin_threshold,
            rationale=(
                (
                    f"Biên lợi nhuận gộp trên phạm vi đã có lịch là {margin:.1%} "
                    f"(doanh thu {scheduled_revenue:,.0f} VND, chi phí {scheduled_cost:,.0f} VND), "
                    if margin_basis == "scheduled_scope"
                    else f"Biên lợi nhuận gộp {margin:.1%} "
                )
                + f"được so với ngưỡng mục tiêu {margin_threshold:.1%}; RR-003 nhận {score}/5."
            ),
            evidence_refs=rr003_refs,
        )

    rr005_threshold = _active_literal_threshold(case_package, "RR-005", 300_000_000)
    financial_amount = resolve_financial_decision_amount(
        case_package,
        calculation,
        threshold=rr005_threshold,
        fallback_refs=rr002_refs,
    )
    requested_amount = _number(financial_amount.get("value"))
    rr005_refs = _unique(financial_amount.get("evidence_refs") or [])
    if requested_amount is None:
        minimum = _number(financial_amount.get("minimum_value"))
        maximum = _number(financial_amount.get("maximum_value"))
        if financial_amount.get("status") == "ambiguous" and minimum is not None and maximum is not None:
            rationale = (
                f"Khoảng nhu cầu vốn tạm tính {minimum:,.0f}–{maximum:,.0f} VND "
                "không cùng một mức điểm RR-005; cần bổ sung dữ liệu trước khi chốt điểm."
            )
        else:
            rationale = "Không có nhu cầu vốn hoặc số tiền đề nghị đã kiểm chứng để chấm RR-005."
        rr005 = _evaluation(
            "RR-005",
            raw_value=None,
            threshold=rr005_threshold,
            score=None,
            rationale=rationale,
            evidence_refs=rr005_refs,
        )
    else:
        score = _rr005_score(requested_amount, rr005_threshold)
        hit = requested_amount > rr005_threshold
        minimum = _number(financial_amount.get("minimum_value"))
        maximum = _number(financial_amount.get("maximum_value"))
        if financial_amount.get("status") == "provisional_stable" and minimum is not None and maximum is not None:
            rationale = (
                f"Nhu cầu vốn suy ra từ các kịch bản calculator nằm trong khoảng "
                f"{minimum:,.0f}–{maximum:,.0f} VND; tất cả cùng mức {score}/5, "
                "nên được dùng như giá trị tạm tính nhưng ổn định cho RR-005."
            )
        else:
            rationale = (
                f"Khoản tài chính cần Founder xem xét là {requested_amount:,.0f} VND, "
                f"cao hơn ngưỡng phê duyệt {rr005_threshold:,.0f} VND. Đây là quy mô quyết định tài chính, "
                f"không phải giá trị toàn bộ hợp đồng; RR-005 nhận {score}/5 và cần Founder phê duyệt."
            )
        rr005 = _evaluation(
            "RR-005",
            raw_value=requested_amount,
            threshold=rr005_threshold,
            score=score,
            hit=hit,
            hard_gate_triggered=hit,
            rationale=rationale,
            evidence_refs=rr005_refs,
        )
    return [rr002, rr003, rr005]


def evaluate_risk_rules(
    case_package: CasePackage,
    *,
    workspace: Any = None,
    evidence_refs: Iterable[str] = (),
) -> list[DecisionRuleEvaluation]:
    """Score RR-001, RR-004 and RR-007 for the Risk handoff."""

    risk_refs = _unique(evidence_refs)
    customer_id = str((case_package.customer or {}).get("customer_id") or "")
    request_intent = " ".join(
        str(case_package.case_meta.get(field) or "").casefold()
        for field in ("request_type", "requested_action")
    )
    explicit_company_transaction_review = any(
        marker in request_intent
        for marker in ("transaction", "risk_hold", "risk hold")
    )
    direct_scores = [
        value
        for item in case_package.bank_txn
        if (
            (
                not customer_id
                or str(item.get("counterparty_id") or "") == customer_id
                or (
                    explicit_company_transaction_review
                    and (
                        str(item.get("txn_status") or "").casefold() == "suspicious"
                        or _number(item.get("transaction_risk_score", item.get("risk_score"))) is not None
                        and float(item.get("transaction_risk_score", item.get("risk_score"))) >= 85
                    )
                )
            )
            and (value := _number(item.get("transaction_risk_score", item.get("risk_score")))) is not None
        )
    ]
    if direct_scores:
        transaction_score = max(direct_scores)
        score = 5 if transaction_score < 50 else 4 if transaction_score < 65 else 3 if transaction_score < 80 else 2 if transaction_score < 85 else 1
        rr001 = _evaluation(
            "RR-001",
            raw_value=transaction_score,
            threshold=85,
            score=score,
            hit=transaction_score >= 85,
            hard_gate_triggered=transaction_score >= 85,
            rationale=(
                f"Transaction risk score cao nhất trong đúng phạm vi case là {transaction_score:.0f}; "
                f"ngưỡng hold là 85 và điểm quy đổi là {score}/5."
            ),
            evidence_refs=risk_refs,
        )
    else:
        rr001 = _evaluation(
            "RR-001",
            raw_value=0,
            threshold=85,
            score=5,
            status="not_applicable",
            rationale=(
                "Không có giao dịch bất thường thuộc đúng customer/case scope trong dữ liệu Team Pack; "
                "cảnh báo toàn công ty không bị gán sang hồ sơ này. RR-001 không phát sinh và giữ 5/5."
            ),
            evidence_refs=risk_refs,
        )

    sent = case_package.case_meta.get("document_sent_to_partner", False)
    if bool(sent):
        approved = case_package.case_meta.get("document_release_approved")
        fully_masked = case_package.case_meta.get("document_release_masked")
        if approved is None or fully_masked is None:
            rr004 = _evaluation(
                "RR-004",
                raw_value=True,
                threshold=False,
                score=None,
                hit=True,
                rationale="Đã ghi nhận external release nhưng thiếu trạng thái Founder approval hoặc masking để chấm mức vi phạm RR-004.",
                evidence_refs=risk_refs,
            )
        else:
            score = (
                4 if approved and fully_masked
                else 3 if fully_masked
                else 2 if approved
                else 1
            )
            rr004 = _evaluation(
                "RR-004",
                raw_value=True,
                threshold=False,
                score=score,
                hit=True,
                rationale=(
                    "Có external release; trạng thái approval="
                    f"{bool(approved)} và masking={bool(fully_masked)} nên điểm RR-004 là {score}/5."
                ),
                evidence_refs=risk_refs,
            )
    else:
        rr004 = _evaluation(
            "RR-004",
            raw_value=False,
            threshold=False,
            score=5,
            rationale=(
                "Phiên đánh giá chưa phát hành tài liệu ra bên ngoài (`document_sent_to_partner=false`); "
                "RR-004 nhận 5/5. Điểm này sẽ được đánh giá lại ngay khi có thao tác gửi hồ sơ."
            ),
            evidence_refs=risk_refs,
        )

    delay_candidates = [
        value
        for order in case_package.orders
        if (value := _number(order.get("delivery_delay_days", order.get("delay_days")))) is not None
    ]
    workspace_delay = _number(
        getattr(getattr(workspace, "facts", None), "penalty_terms", {}).get("planned_delay_days")
        if workspace is not None
        else None
    )
    if workspace_delay is not None:
        delay_candidates.append(workspace_delay)
    delivery_baseline_refs = _unique([
        *risk_refs,
        *[
            f"06_ORDERS:{order.get('order_id')}"
            for order in case_package.orders
            if order.get("order_id")
        ],
        *(
            [f"04_CONTRACTS:{case_package.contract.get('contract_id')}"]
            if case_package.contract and case_package.contract.get("contract_id")
            else []
        ),
    ])
    if not delay_candidates:
        rr007 = _evaluation(
            "RR-007",
            raw_value=0,
            threshold=7,
            score=5,
            status="not_applicable",
            rationale=(
                "Tại thời điểm đánh giá, baseline hợp đồng/đơn hàng của case chưa ghi nhận sự kiện chậm giao; "
                "RR-007 không phát sinh và giữ 5/5. Nếu Crisis Card xác nhận thay đổi deadline, Risk Agent sẽ "
                "thay thế baseline này và tính lại RR-007 từ dữ kiện mới."
            ),
            evidence_refs=delivery_baseline_refs,
        )
    else:
        delay_days = max(delay_candidates)
        score = 5 if delay_days <= 0 else 4 if delay_days <= 3 else 3 if delay_days <= 7 else 2 if delay_days <= 14 else 1
        rr007 = _evaluation(
            "RR-007",
            raw_value=delay_days,
            threshold=7,
            score=score,
            hit=delay_days > 7,
            rationale=f"Delivery delay {delay_days:.0f} ngày so với ngưỡng 7 ngày; điểm RR-007 là {score}/5.",
            evidence_refs=delivery_baseline_refs,
        )
    return [rr001, rr004, rr007]


def evaluate_decision_rule(
    confidence_score: float | int | None,
    *,
    evidence_refs: Iterable[str] = (),
) -> DecisionRuleEvaluation:
    """Score RR-006 from exact recommendation confidence, not a label."""

    confidence = _number(confidence_score)
    if confidence is not None and confidence > 1:
        confidence /= 100
    if confidence is None:
        return _evaluation(
            "RR-006",
            raw_value=None,
            threshold=0.65,
            score=None,
            rationale="Decision Agent chưa có confidence score chính xác để chấm RR-006.",
            evidence_refs=evidence_refs,
        )
    score = 5 if confidence >= 0.90 else 4 if confidence >= 0.80 else 3 if confidence >= 0.65 else 2 if confidence >= 0.50 else 1
    return _evaluation(
        "RR-006",
        raw_value=confidence,
        threshold=0.65,
        score=score,
        hit=confidence < 0.65,
        hard_gate_triggered=confidence < 0.65,
        rationale=(
            f"Độ chắc chắn của khuyến nghị là {confidence:.0%}, dựa trên mức bao phủ bằng chứng, "
            f"truy vết Finance/Risk và tính nhất quán giữa các assessment; RR-006 nhận {score}/5."
        ),
        evidence_refs=evidence_refs,
    )


def _option_evaluations(
    *,
    recommendation: str,
    score: float | None,
    missing: list[str],
    hard_rules: list[str],
    confidence_blocked: bool,
    low_rules: list[str],
) -> list[DecisionOptionEvaluation]:
    # RR-001 and RR-005 are execution overlays, not automatic rewrites of the
    # weighted business option.  RR-001 holds the suspicious transaction;
    # RR-005 waits for the Founder on a large financial decision. RR-006 remains
    # the evidence-quality blocker that suppresses a recommendation.
    blocking_hard_rules = [rule_id for rule_id in hard_rules if rule_id != "RR-005"]
    can_accept = (
        score is not None
        and score >= 85
        and not blocking_hard_rules
        and not confidence_blocked
        and not missing
    )
    can_condition = score is not None and score >= 50 and not confidence_blocked
    needs_data = bool(missing) or confidence_blocked
    can_reject = score is not None and score < 50 or "RR-001" in hard_rules
    rows = [
        DecisionOptionEvaluation(
            option="accept",
            eligible=can_accept,
            selected=recommendation == "accept",
            supporting_rule_ids=[rule for rule in RULE_ORDER if rule not in low_rules] if can_accept else [],
            blocker_rule_ids=_unique([*hard_rules, *low_rules, *missing]),
            trade_off="Chỉ phù hợp khi tổng điểm từ 85, đủ bảy rule và không có hard gate.",
        ),
        DecisionOptionEvaluation(
            option="accept_with_conditions",
            eligible=can_condition,
            selected=recommendation == "accept_with_conditions",
            supporting_rule_ids=[rule for rule in RULE_ORDER if rule not in low_rules],
            blocker_rule_ids=_unique(missing),
            trade_off="Giữ cơ hội nhưng bắt buộc xử lý các rule điểm thấp và điều kiện Founder/HITL.",
        ),
        DecisionOptionEvaluation(
            option="need_more_data",
            eligible=needs_data,
            selected=recommendation == "need_more_data",
            supporting_rule_ids=[],
            blocker_rule_ids=_unique([*missing, *( ["RR-006"] if confidence_blocked else [])]),
            trade_off="Trì hoãn khuyến nghị để tránh quyết định trên dữ liệu chưa đủ hoặc confidence dưới 65%.",
        ),
        DecisionOptionEvaluation(
            option="reject_or_no_recommendation",
            eligible=can_reject,
            selected=recommendation == "reject_or_no_recommendation",
            supporting_rule_ids=_unique([*low_rules, *hard_rules]),
            blocker_rule_ids=[],
            trade_off="Loại bỏ hoặc không khuyến nghị khi rủi ro nặng không còn được bù bởi điều kiện khả thi.",
        ),
    ]
    return rows


def build_decision_policy(
    evaluations: Iterable[DecisionRuleEvaluation],
) -> DecisionPolicyEvaluation:
    """Combine the seven locked agent scores and apply gates before thresholds."""

    by_id = {evaluation.rule_id: evaluation for evaluation in evaluations}
    ordered = [by_id[rule_id] for rule_id in RULE_ORDER if rule_id in by_id]
    missing = [
        rule_id
        for rule_id in RULE_ORDER
        if rule_id not in by_id
        or (
            by_id[rule_id].score is None
            and by_id[rule_id].status not in {"not_applicable", "not_triggered"}
        )
    ]
    # A case-scoped rule can validly be not applicable (for example, no release
    # event or no confirmed delivery delay). Such rules carry their explicit
    # neutral score. Only a genuinely missing rule score blocks a final policy.
    applicable = [item for item in ordered if item.score is not None]
    assessed_weight = round(sum(item.weight for item in applicable if item.score is not None), 4)
    complete = not missing
    weighted_score = (
        round(
            sum(float(item.weighted_points or 0) for item in applicable)
            / assessed_weight,
            2,
        )
        if complete and assessed_weight > 0
        else None
    )
    hard_rules = [
        item.rule_id for item in ordered if item.hard_gate_triggered
    ]
    confidence = by_id.get("RR-006")
    confidence_blocked = bool(confidence and confidence.score is not None and confidence.score <= 2)
    low_rules = [
        item.rule_id for item in ordered if item.score is not None and item.score <= 2
    ]

    if missing:
        recommendation = "need_more_data"
        disposition = "blocked"
        rationale = "Chưa thể chốt tổng điểm vì còn rule chưa đánh giá: " + ", ".join(missing) + "."
    elif confidence_blocked:
        recommendation = "need_more_data"
        disposition = "blocked"
        rationale = "RR-006 dưới 65%; hệ thống yêu cầu thêm evidence trước khi phát hành recommendation."
    elif weighted_score is not None and weighted_score >= 85:
        recommendation = "accept"
        disposition = "proceed"
        rationale = f"Weighted Score {weighted_score:.1f}/100 đạt vùng Accept."
    elif weighted_score is not None and weighted_score >= 70:
        recommendation = "accept_with_conditions"
        disposition = "pending_founder_approval"
        rationale = f"Weighted Score {weighted_score:.1f}/100 thuộc vùng Accept with conditions."
    elif weighted_score is not None and weighted_score >= 50:
        recommendation = "accept_with_conditions"
        disposition = "pending_founder_approval"
        rationale = f"Weighted Score {weighted_score:.1f}/100 cần Founder xem xét và khóa điều kiện bảo vệ."
    else:
        recommendation = "reject_or_no_recommendation"
        disposition = "proceed"
        rationale = f"Weighted Score {float(weighted_score or 0):.1f}/100 nằm dưới ngưỡng khả thi 50."

    if "RR-001" in hard_rules and disposition != "blocked":
        disposition = "hold"
        rationale += (
            " RR-001 kích hoạt hold giao dịch và Founder approval; "
            "hard gate này không tự ghi đè khuyến nghị kinh doanh từ Weighted Score."
        )

    if "RR-005" in hard_rules and disposition not in {"hold", "blocked"}:
        disposition = "pending_founder_approval"
        rr005_threshold = by_id["RR-005"].threshold
        rationale += (
            f" RR-005 vượt {float(rr005_threshold):,.0f} VND nên bắt buộc Founder approval."
            if rr005_threshold is not None
            else " RR-005 đã hit nên bắt buộc Founder approval."
        )

    founder_required = disposition in {"hold", "pending_founder_approval"}
    decisive = _unique([*hard_rules, *low_rules])
    return DecisionPolicyEvaluation(
        weighted_score=weighted_score,
        assessed_weight=assessed_weight,
        score_status="complete" if complete else "provisional",
        missing_rule_ids=missing,
        recommendation=recommendation,
        disposition=disposition,
        founder_approval_required=founder_required,
        hard_gate_rule_ids=hard_rules,
        decisive_rule_ids=decisive,
        rationale=rationale,
        rule_evaluations=ordered,
        option_evaluations=_option_evaluations(
            recommendation=recommendation,
            score=weighted_score,
            missing=missing,
            hard_rules=hard_rules,
            confidence_blocked=confidence_blocked,
            low_rules=low_rules,
        ),
    )


def owned_evaluations(
    evaluations: Iterable[DecisionRuleEvaluation],
    owner_agent: str,
) -> list[DecisionRuleEvaluation]:
    allowed = set(OWNER_RULES[owner_agent])
    return [item for item in evaluations if item.rule_id in allowed]
