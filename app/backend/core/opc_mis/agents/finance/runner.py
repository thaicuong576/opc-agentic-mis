"""Bounded Finance Agent runner with deterministic calculation and gates."""
from __future__ import annotations

from pydantic import BaseModel, Field

from opc_mis.agents.finance.contracts import FinanceReadyInput
from opc_mis.agents.finance.events import FinanceAgentEvent
from opc_mis.agents.finance.validator import validate_finance_assessment
from opc_mis.artifacts import FinanceAssessment
from opc_mis.decision_scoring import resolve_financial_decision_amount
from opc_mis.finance_tools import MissingCriticalDriver, calculate_project_cashflow
from opc_mis.workspace import WorkspaceBlocked


class FinanceRunResult(BaseModel):
    events: list[FinanceAgentEvent] = Field(default_factory=list)
    assessment: FinanceAssessment | None = None
    blocked_reason: str | None = None


class FinanceAgentRunner:
    """Execute the fixed Finance procedure; it has no generic tool access."""

    def run(self, ready_input: FinanceReadyInput) -> FinanceRunResult:
        events = [
            FinanceAgentEvent(
                kind="read",
                summary=f"Read {len(ready_input.submission_evidence_ids)} submitted evidence references.",
                evidence_refs=ready_input.submission_evidence_ids,
                payload_ref="submission-evidence",
            ),
            FinanceAgentEvent(
                kind="fact",
                summary="Loaded required Finance context from the authorised Team Pack.",
                evidence_refs=ready_input.team_pack_evidence_refs,
                payload_ref="finance-required-context",
            ),
        ]
        try:
            calculation = calculate_project_cashflow(
                ready_input.workspace.facts,
                ready_input.workspace.team_pack_context,
            )
        except (MissingCriticalDriver, WorkspaceBlocked) as error:
            events.append(
                FinanceAgentEvent(
                    kind="blocked",
                    summary=str(error),
                    evidence_refs=ready_input.team_pack_evidence_refs,
                    payload_ref="finance-input-blocked",
                )
            )
            return FinanceRunResult(events=events, blocked_reason=str(error))

        events.append(
            FinanceAgentEvent(
                kind="tool",
                summary="Project Cashflow Calculator completed.",
                evidence_refs=ready_input.team_pack_evidence_refs,
                payload_ref="project-cashflow-calculator",
            )
        )
        events.append(
            FinanceAgentEvent(
                kind="finding",
                summary=(
                    f"Peak funding gap is {calculation.peak_funding_gap:,.0f} "
                    f"in {calculation.lowest_cash_period or 'the evaluated period'}."
                ),
                evidence_refs=[
                    *ready_input.submission_evidence_ids,
                    *ready_input.team_pack_evidence_refs,
                ],
                payload_ref="project-cashflow-result",
            )
        )
        evidence_refs = list(dict.fromkeys([
            *ready_input.submission_evidence_ids,
            *ready_input.team_pack_evidence_refs,
        ]))
        calculation_payload = calculation.model_dump(mode="json")
        calculation_payload["financial_decision_amount"] = resolve_financial_decision_amount(
            ready_input.case_package,
            calculation_payload,
            fallback_refs=evidence_refs,
        )
        assessment = FinanceAssessment(
            artifact_id=f"{ready_input.intake.case_id}:finance:v{ready_input.artifact_version}",
            produced_by="finance_agent",
            evidence_refs=evidence_refs,
            summary=(
                f"Finance assessment found a peak funding gap of "
                f"{calculation.peak_funding_gap:,.0f}."
            ),
            payload={"cash_exposure_status": "calculated"},
            calculation=calculation_payload,
        )
        try:
            validate_finance_assessment(assessment, ready_input, calculation)
        except ValueError as error:
            events.append(FinanceAgentEvent(kind="blocked", summary=str(error)))
            return FinanceRunResult(events=events, blocked_reason=str(error))
        events.extend([
            FinanceAgentEvent(
                kind="artifact",
                summary="Created Finance Assessment with cited evidence and calculator output.",
                evidence_refs=assessment.evidence_refs,
                payload_ref=assessment.artifact_id,
            ),
            FinanceAgentEvent(
                kind="handoff",
                summary="Finance Assessment is eligible for downstream review.",
                evidence_refs=assessment.evidence_refs,
                payload_ref=assessment.artifact_id,
            ),
        ])
        return FinanceRunResult(events=events, assessment=assessment)
