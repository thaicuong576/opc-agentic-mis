from opc_mis.contracts import (
    ApprovalDecision,
    CasePackage,
    DecisionAgentOutput,
    FinanceAgentOutput,
    RiskAgentOutput,
)
from opc_mis.governance import (
    GovernanceConfigurationError,
    evaluate_governance_rules,
    normalize_rule,
)
from opc_mis.api_governance import evaluate_api_handling_rules

HIGH_RISK_LEVELS = {"high", "critical"}
PRE_EXECUTION_REQUEST_TYPES = {
    "opportunity_acceptance_review",
}
NORMALIZED_REASON_CODES = {
    "agent_escalation",
    "missing_critical_data",
    "high_or_critical_risk",
    "major_financial_decision",
    "external_submission",
    "irreversible_action",
}


def _append_reason(reasons: list[str], reason: str) -> None:
    if reason in NORMALIZED_REASON_CODES and reason not in reasons:
        reasons.append(reason)


def _funding_need(finance_output: FinanceAgentOutput) -> float:
    try:
        return float(finance_output.funding_need or 0)
    except (TypeError, ValueError):
        return 0


def _is_major_financial_case(
    case_package: CasePackage,
    finance_output: FinanceAgentOutput,
) -> bool:
    evaluations = case_package.governance_evaluations or evaluate_governance_rules(
        case_package.risk_rules,
        case_package,
        finance_output=finance_output,
    )
    rr005_hit = any(
        result.get("rule_id") == "RR-005" and result.get("status") == "hit"
        for result in evaluations
    )
    threshold = 300_000_000.0
    for source in case_package.risk_rules:
        if source.get("rule_id") != "RR-005" or not source.get("enabled", True):
            continue
        try:
            rule = source if source.get("left_operand") else normalize_rule(source)
            threshold = float(rule.get("right_operand"))
        except (GovernanceConfigurationError, TypeError, ValueError):
            pass
        break
    return rr005_hit or _funding_need(finance_output) > threshold


def _uses_execution_approval_gate(case_package: CasePackage) -> bool:
    return case_package.case_meta.get("request_type") not in PRE_EXECUTION_REQUEST_TYPES


def evaluate_approval(
    case_package: CasePackage,
    finance_output: FinanceAgentOutput,
    risk_output: RiskAgentOutput,
    decision_output: DecisionAgentOutput,
) -> dict[str, object]:
    reasons: list[str] = []

    if case_package.missing_evidence:
        return ApprovalDecision(
            requires_human_approval=False,
            approval_reason=[],
            approval_status="not_required",
            approval_reason_codes=[],
            approval_conditions=[],
            allowed_actions=[],
        ).model_dump()

    if any(
        output.status == "escalated"
        for output in (finance_output, risk_output, decision_output)
    ):
        _append_reason(reasons, "agent_escalation")

    policy = decision_output.policy_evaluation
    if policy is not None and policy.founder_approval_required:
        _append_reason(reasons, "agent_escalation")

    if _uses_execution_approval_gate(case_package):
        if (
            risk_output.requires_human_approval
            and str(risk_output.risk_level or "").lower() in HIGH_RISK_LEVELS
        ):
            _append_reason(reasons, "high_or_critical_risk")

        if _is_major_financial_case(case_package, finance_output):
            _append_reason(reasons, "major_financial_decision")

        if (
            decision_output.requires_human_approval
            and case_package.case_meta.get("request_type") == "partner_precheck_review"
        ):
            _append_reason(reasons, "external_submission")

        # Re-evaluate after Decision Agent so API-H-008 can see its final
        # confidence.  The snapshot is immutable; only the evidenced output is
        # newer than the Risk-stage evaluation.
        api_evaluations = evaluate_api_handling_rules(
            case_package.api_governance_snapshot.get("api_handling_rules", []),
            case_package,
            finance_output=finance_output,
            risk_output=risk_output,
            decision_output=decision_output,
        )
        case_package.api_governance_evaluations = api_evaluations
        if any(item.get("requires_human_approval") for item in api_evaluations):
            _append_reason(reasons, "external_submission")

    approval = ApprovalDecision(
        requires_human_approval=bool(reasons),
        approval_reason=reasons,
        approval_status="pending_founder_approval" if reasons else "not_required",
        approval_reason_codes=reasons,
        approval_conditions=list(decision_output.required_actions) if reasons else [],
        allowed_actions=[
            "approve_with_conditions",
            "reject",
            "request_revision",
        ] if reasons else [],
    )
    return approval.model_dump()
