from __future__ import annotations

from collections.abc import Iterable

from opc_mis.contracts import (
    ApprovalDecision,
    CasePackage,
    CommonAgentOutput,
    DashboardStatus,
    DecisionAgentOutput,
    MatchResult,
    TerminalState,
)

MORE_DATA_AGENT_STATUSES = {"need_more_data", "blocked"}


def output_requires_more_data(output: CommonAgentOutput | None) -> bool:
    if output is None:
        return False
    if output.status in MORE_DATA_AGENT_STATUSES or output.missing_evidence:
        return True
    return (
        isinstance(output, DecisionAgentOutput)
        and output.recommended_decision == "need_more_data"
    )


def outputs_require_more_data(
    outputs: Iterable[CommonAgentOutput | None],
) -> bool:
    return any(output_requires_more_data(output) for output in outputs)


def output_is_escalated(output: CommonAgentOutput | None) -> bool:
    return output is not None and output.status == "escalated"


def collect_missing_evidence(
    case_package: CasePackage | None,
    outputs: Iterable[CommonAgentOutput | None],
) -> list[str]:
    items = list(case_package.missing_evidence) if case_package else []
    for output in outputs:
        if output is not None:
            items.extend(output.missing_evidence)
    return list(dict.fromkeys(item for item in items if item))


def derive_dashboard_status(
    *,
    match_result: MatchResult | None,
    case_package: CasePackage | None,
    outputs: Iterable[CommonAgentOutput | None] = (),
    approval_decision: ApprovalDecision | None = None,
) -> DashboardStatus:
    agent_outputs = tuple(outputs)
    if match_result is None or match_result.match_status in {"not_matched", "candidate_review"}:
        return "not_matched"
    if match_result.match_status == "new_external_entity" and case_package is None:
        return "need_more_data"
    if case_package is None or case_package.readiness_status != "decision_ready":
        return "need_more_data"
    if outputs_require_more_data(agent_outputs):
        return "need_more_data"
    if any(output_is_escalated(output) for output in agent_outputs):
        return "approval_pending"
    if (
        approval_decision is not None
        and approval_decision.approval_status == "pending_founder_approval"
    ):
        return "approval_pending"
    return "decision_ready"


def derive_terminal_state(
    *,
    match_result: MatchResult | None,
    case_package: CasePackage | None,
    outputs: Iterable[CommonAgentOutput | None] = (),
    approval_decision: ApprovalDecision | None = None,
) -> TerminalState:
    """Resolve only the workflow stop state.

    This function intentionally has no access to a Decision Card's business
    recommendation.  The one permitted direction is that a Decision Agent
    explicitly reporting ``need_more_data`` is evidence that the workflow
    cannot continue.  Founder-gate reasons, including RR-005, only select
    ``approval_pending`` and must not rewrite ``accept`` as a conditional
    recommendation.
    """
    agent_outputs = tuple(outputs)
    if match_result is None or match_result.match_status in {"not_matched", "candidate_review"}:
        return "not_matched"
    if match_result.match_status == "new_external_entity" and case_package is None:
        return "need_more_data"
    if case_package is None or case_package.readiness_status != "decision_ready":
        return "need_more_data"
    if outputs_require_more_data(agent_outputs):
        return "need_more_data"
    if any(output_is_escalated(output) for output in agent_outputs):
        return "approval_pending"
    if approval_decision is not None and approval_decision.approval_status == "pending_founder_approval":
        return "approval_pending"
    return "decision_ready"
