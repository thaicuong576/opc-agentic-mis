"""A bounded MiniMax tool-calling loop for Finance rehearsal runs."""
from __future__ import annotations

import json
from typing import Any, Callable

from pydantic import BaseModel, Field

from opc_mis.agents.finance.contracts import FinanceReadyInput
from opc_mis.agents.finance.events import FinanceAgentEvent
from opc_mis.agents.evidence_documents import (
    document_inventory,
    read_document_evidence,
    representative_evidence_ids,
)
from opc_mis.agents.finance.validator import validate_finance_assessment
from opc_mis.agents.public_stream import stream_public_turn
from opc_mis.artifacts import FinanceAssessment
from opc_mis.decision_scoring import (
    evaluate_finance_rules,
    resolve_financial_decision_amount,
)
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.finance_tools import MissingCriticalDriver, calculate_project_cashflow
from opc_mis.llm_provider import (
    build_client,
    load_provider_config,
    model_failure_retryable,
    safe_model_failure_code,
    safe_model_failure_message,
)
from opc_mis.terminal_events import (
    PublicReasoningMessage,
    public_model_work_update,
    public_tool_observation,
)


class FinanceToolLoopResult(BaseModel):
    events: list[FinanceAgentEvent] = Field(default_factory=list)
    assessment: FinanceAssessment | None = None
    blocked_reason: str | None = None


TOOLS = [
    {"type": "function", "function": {"name": "list_submission_documents", "description": "List available submitted document IDs and evidence IDs.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "read_submission_evidence", "description": "Read one safe submitted evidence preview by evidence_id.", "parameters": {"type": "object", "properties": {"evidence_id": {"type": "string"}}, "required": ["evidence_id"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "retrieve_finance_team_pack_context", "description": "Retrieve required, authorised Finance drivers and their Team Pack references.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "run_project_cashflow", "description": "Run the deterministic Project Cashflow Calculator after context retrieval.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "produce_finance_assessment", "description": "Create the final assessment only after calculator output. Never invent financial values.", "parameters": {"type": "object", "properties": {"summary": {"type": "string"}, "evidence_refs": {"type": "array", "items": {"type": "string"}}}, "required": ["summary", "evidence_refs"], "additionalProperties": False}}},
]
TOOLS_BY_NAME = {tool["function"]["name"]: tool for tool in TOOLS}


SYSTEM_PROMPT = """You are the bounded Finance Agent. Your goal is to assess cash exposure.
Use only the provided tools. You must inspect submitted evidence, retrieve Team Pack context,
run the calculator, and then call produce_finance_assessment. Never invent financial values,
never claim a tool result you did not receive, and never reveal chain-of-thought. Write tool
arguments and final summary in Vietnamese. If a tool returns a blocker, stop.
The harness deterministically scores RR-002, RR-003 and RR-005 after the calculator; do not
score, reinterpret, or override any other agent's rule.
Call exactly one tool offered in the current turn. Before the tool call, assistant content
may contain one short Vietnamese public work update describing what you are checking and
why. It is streamed to the Founder terminal, so never put private chain-of-thought, secrets,
raw document content, technical IDs, numeric conclusions, or unverified conclusions there.
Tool arguments remain tool calls."""


class MiniMaxFinanceToolLoop:
    def __init__(self, *, client=None, model: str | None = None, max_iterations: int = 8) -> None:
        config = load_provider_config()
        self.client = client or build_client(config)
        self.model = model or config.model
        self.max_iterations = max_iterations

    @staticmethod
    def _history_message(message: Any) -> dict[str, Any]:
        if hasattr(message, "model_dump"):
            return message.model_dump(exclude_none=True)
        history = {
            "role": getattr(message, "role", "assistant"),
            "content": getattr(message, "content", None),
        }
        tool_calls = [
                {"id": call.id, "type": "function", "function": {"name": call.function.name, "arguments": call.function.arguments}}
                for call in (getattr(message, "tool_calls", None) or [])
            ]
        if tool_calls:
            history["tool_calls"] = tool_calls
        return history

    @staticmethod
    def _calculation_payload(
        ready_input: FinanceReadyInput,
        calculation,
        evidence_refs: list[str],
    ) -> dict[str, Any]:
        payload = calculation.model_dump(mode="json")
        payload["financial_decision_amount"] = resolve_financial_decision_amount(
            ready_input.case_package,
            payload,
            fallback_refs=evidence_refs,
        )
        return payload

    def _execute_tool(self, name: str, arguments: dict[str, Any], ready_input: FinanceReadyInput, calculation) -> tuple[dict[str, Any], Any, FinanceAssessment | None]:
        if name == "list_submission_documents":
            return ({"documents": document_inventory(ready_input.submission_blocks)}, calculation, None)
        if name == "read_submission_evidence":
            evidence_id = str(arguments.get("evidence_id") or "")
            payload = read_document_evidence(ready_input.submission_blocks, evidence_id)
            if payload is None:
                return ({"error": "Evidence reference is outside this Finance run."}, calculation, None)
            return (payload, calculation, None)
        if name == "retrieve_finance_team_pack_context":
            return ({"facts": ready_input.workspace.facts.model_dump(mode="json"), "evidence_refs": ready_input.team_pack_evidence_refs, "source_workbook": ready_input.workspace.team_pack_context.source_workbook}, calculation, None)
        if name == "run_project_cashflow":
            result = calculate_project_cashflow(ready_input.workspace.facts, ready_input.workspace.team_pack_context)
            return (result.model_dump(mode="json"), result, None)
        if name == "produce_finance_assessment":
            if calculation is None:
                return ({"error": "Project Cashflow Calculator must run before an assessment."}, calculation, None)
            refs = [str(ref) for ref in arguments.get("evidence_refs", [])]
            available = set(ready_input.submission_evidence_ids + ready_input.team_pack_evidence_refs)
            if not refs or not set(refs).issubset(available):
                return ({"error": "Assessment evidence references are missing or outside allowed context."}, calculation, None)
            deterministic_refs = list(dict.fromkeys([
                *ready_input.submission_evidence_ids,
                *ready_input.team_pack_evidence_refs,
            ]))
            calculation_payload = self._calculation_payload(
                ready_input,
                calculation,
                deterministic_refs,
            )
            assessment = FinanceAssessment(
                artifact_id=f"{ready_input.intake.case_id}:finance:v{ready_input.artifact_version}",
                produced_by="finance_agent",
                evidence_refs=refs,
                summary=self._assessment_summary(calculation),
                calculation=calculation_payload,
                payload=self._assessment_context_payload(ready_input, calculation),
                rule_evaluations=evaluate_finance_rules(
                    ready_input.case_package,
                    calculation_payload,
                    workspace=ready_input.workspace,
                    evidence_refs=deterministic_refs,
                ),
            )
            validate_finance_assessment(assessment, ready_input, calculation)
            return ({
                "artifact_id": assessment.artifact_id,
                "status": "validated",
                "rule_scores": [
                    item.model_dump(mode="json")
                    for item in assessment.rule_evaluations
                ],
            }, calculation, assessment)
        return ({"error": "Tool is not allowed."}, calculation, None)

    @staticmethod
    def _assessment_context_payload(ready_input: FinanceReadyInput, calculation=None) -> dict[str, Any]:
        """Project audited inputs and modelling limits without asking the LLM to infer them."""
        metrics = ready_input.case_package.derived_metrics or {}
        contract_value = ready_input.workspace.facts.contract_value
        scheduled_revenue = sum(
            line.amount for line in ready_input.workspace.facts.payment_schedule
        )
        scheduled_cost = sum(
            line.amount for line in ready_input.workspace.facts.delivery_cost_schedule
        )
        scheduled_scope_margin = (
            (scheduled_revenue - scheduled_cost) / scheduled_revenue
            if scheduled_revenue > 0
            else None
        )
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
        baseline = sorted(
            ready_input.workspace.team_pack_context.cashflow_series,
            key=lambda row: str(row.get("month") or ""),
        )
        opening_basis: dict[str, Any] | None = None
        if baseline:
            earliest = baseline[0]
            uses_monthly_snapshots = bool(
                calculation is not None
                and getattr(calculation, "scenarios", None)
                and any(
                    item.scenario_id == "baseline_as_reported"
                    for item in calculation.scenarios
                )
            )
            if uses_monthly_snapshots:
                opening_basis = {
                    "method": "monthly_closing_cash_snapshots",
                    "first_period": earliest.get("month"),
                    "first_projected_closing_cash": earliest.get("projected_closing_cash"),
                    "role": "reference_only_not_rolled_forward",
                    "explanation": (
                        "Mỗi số dư cuối tháng trong Team Pack được đọc như một mốc độc lập; "
                        "Finance không cộng dồn lại từ số dư đầu kỳ."
                    ),
                }
            else:
                opening_basis = {
                    "method": "derived_from_first_team_pack_cashflow_period",
                    "period": earliest.get("month"),
                    "projected_closing_cash": earliest.get("projected_closing_cash"),
                    "expected_cash_in": earliest.get("expected_cash_in"),
                    "expected_cash_out": earliest.get("expected_cash_out"),
                    "derived_opening_cash": ready_input.workspace.facts.opening_cash,
                    "formula": "projected_closing_cash - expected_cash_in + expected_cash_out",
                    "evidence_ref": next(
                        (
                            link.evidence_ref
                            for link in ready_input.workspace.evidence_links
                            if link.field == "opening_cash"
                        ),
                        None,
                    ),
                }

        limitations: list[dict[str, Any]] = [
            dict(item)
            for item in (getattr(calculation, "issues", None) or [])
        ]
        coverage = (
            getattr(calculation, "schedule_coverage_ratio", None)
            if calculation is not None
            else schedule_coverage_ratio
        )
        unscheduled_value = (
            getattr(calculation, "unscheduled_contract_value", None)
            if calculation is not None
            else unscheduled_contract_value
        )
        if not limitations and isinstance(coverage, (int, float)) and coverage < 1:
            limitations.append({
                "code": "PARTIAL_CONTRACT_SCHEDULE",
                "message": "Chưa có lịch thu–chi cho toàn bộ giá trị hợp đồng.",
                "scheduled_revenue": scheduled_revenue,
                "contract_value": contract_value,
                "coverage_ratio": coverage,
                "unscheduled_contract_value": unscheduled_value,
            })
        if int(metrics.get("unissued_invoice_count") or 0) > 0:
            limitations.append({
                "code": "UNISSUED_INVOICE_MODELED_FROM_ORDER_DUE_DATE",
                "message": "An order due date is used as inflow timing although its matched invoice is not issued.",
                "invoice_count": metrics.get("unissued_invoice_count"),
                "invoice_amount": metrics.get("unissued_invoice_amount"),
            })

        official_cashflow: list[dict[str, Any]] = []
        for row in baseline:
            closing_cash = row.get("projected_closing_cash")
            reserve_minimum = row.get("cash_reserve_minimum")
            reserve_gap = (
                max(float(reserve_minimum) - float(closing_cash), 0.0)
                if isinstance(closing_cash, (int, float))
                and isinstance(reserve_minimum, (int, float))
                else None
            )
            official_cashflow.append({
                "month": row.get("month"),
                "expected_cash_in": row.get("expected_cash_in"),
                "expected_cash_out": row.get("expected_cash_out"),
                "projected_closing_cash": closing_cash,
                "cash_reserve_minimum": reserve_minimum,
                "reserve_gap": reserve_gap,
                "evidence_ref": (
                    f"09_CASHFLOW:{row.get('month')}"
                    if row.get("month")
                    else "09_CASHFLOW"
                ),
            })

        unknowns: list[dict[str, Any]] = []
        requested_evidence: list[dict[str, Any]] = []
        if isinstance(coverage, (int, float)) and coverage < 1:
            unknowns = [
                {
                    "code": "REMAINING_PAYMENT_TIMING_UNKNOWN",
                    "message": "Chưa biết thời điểm thu tiền của phần hợp đồng chưa có lịch.",
                },
                {
                    "code": "REMAINING_COST_TIMING_UNKNOWN",
                    "message": "Chưa biết thời điểm phát sinh chi phí của phần hợp đồng chưa có lịch.",
                },
            ]
            requested_evidence = [
                {
                    "code": "REMAINING_PAYMENT_MILESTONES",
                    "label": "Lịch thanh toán cho phần giá trị hợp đồng còn lại",
                },
                {
                    "code": "REMAINING_COST_TIMING",
                    "label": "Lịch phát sinh chi phí cho phần phạm vi còn lại",
                },
            ]
            if getattr(calculation, "baseline_scope", "unconfirmed") != "includes_reconciled_orders":
                unknowns.append({
                    "code": "CASHFLOW_SCOPE_UNCONFIRMED",
                    "message": "Chưa xác nhận 09_CASHFLOW đã bao gồm bao nhiêu phạm vi của hợp đồng.",
                })
                requested_evidence.append({
                    "code": "CASHFLOW_SCOPE_CONFIRMATION",
                    "label": "Xác nhận phạm vi hợp đồng đã được phản ánh trong 09_CASHFLOW",
                })
        return {
            "assessment_status": "completed",
            "cashflow_model_status": (
                getattr(calculation, "calculation_status", "complete")
                if calculation is not None
                else "complete"
            ),
            "scenario_summary": {
                "policy_version": getattr(calculation, "scenario_policy_version", None),
                "scenario_count": len(getattr(calculation, "scenarios", None) or []),
                "conclusion_stability": getattr(calculation, "conclusion_stability", None),
                "funding_gap_min": min(
                    (item.peak_funding_gap for item in (getattr(calculation, "scenarios", None) or [])),
                    default=getattr(calculation, "peak_funding_gap", None),
                ),
                "funding_gap_max": max(
                    (item.peak_funding_gap for item in (getattr(calculation, "scenarios", None) or [])),
                    default=getattr(calculation, "peak_funding_gap", None),
                ),
            },
            "modeling_basis": {
                "opening_cash": opening_basis,
                "inflow_timing": "matched_order_due_date",
                "baseline_treatment": (
                    "reconciled_team_pack_cashflow"
                    if getattr(calculation, "baseline_scope", "unconfirmed") == "includes_reconciled_orders"
                    else "team_pack_cashflow_with_sensitivity_scenarios"
                ),
                "reconciled_scheduled_value": getattr(calculation, "reconciled_scheduled_value", 0.0),
            },
            "finance_metrics": {
                key: metrics.get(key)
                for key in (
                    "unissued_invoice_count",
                    "unissued_invoice_amount",
                )
            } | {
                # Finance assessments use the current confirmed schedule.  In
                # a revision, this prevents a stale immutable contract margin
                # from contradicting the recalculated RR-003 result.
                "gross_margin": scheduled_scope_margin if scheduled_scope_margin is not None else metrics.get("gross_margin"),
                "gross_margin_basis": (
                    "scheduled_scope" if scheduled_scope_margin is not None else "contract"
                ),
                "contract_value": contract_value,
                "scheduled_order_revenue": scheduled_revenue,
                "scheduled_order_cost": scheduled_cost,
                "schedule_coverage_ratio": coverage,
                "unscheduled_contract_value": unscheduled_value,
            },
            "schedule_coverage": {
                "scheduled_revenue": scheduled_revenue,
                "contract_value": contract_value,
                "coverage_ratio": coverage,
                "unscheduled_contract_value": unscheduled_value,
            },
            "official_cashflow": official_cashflow,
            "unknowns": unknowns,
            "requested_evidence": requested_evidence,
            "limitations": limitations,
        }

    @staticmethod
    def _assessment_summary(calculation) -> str:
        scenarios = list(getattr(calculation, "scenarios", None) or [])
        minimum = min(
            (item.peak_funding_gap for item in scenarios),
            default=calculation.peak_funding_gap,
        )
        maximum = max(
            (item.peak_funding_gap for item in scenarios),
            default=calculation.peak_funding_gap,
        )
        uses_monthly_snapshots = any(
            getattr(item, "scenario_id", None) == "baseline_as_reported"
            for item in scenarios
        )
        if uses_monthly_snapshots:
            scope_note = (
                "Các số dư cuối kỳ là snapshot do OPC cung cấp; hệ thống đối chiếu "
                "chúng với mức dự trữ, không tự tái lập số dư từ hai cột thu–chi. "
            )
        else:
            scope_note = ""
        if getattr(calculation, "calculation_status", "complete") == "provisional":
            amount_text = (
                f"{minimum:,.0f}–{maximum:,.0f} VND"
                if minimum != maximum
                else f"{maximum:,.0f} VND"
            )
            return (
                "Đã hoàn tất đánh giá tài chính trong phạm vi dữ liệu đã xác nhận. "
                + scope_note
                + f"Khoản thiếu dự trữ lớn nhất theo dòng tiền đã đối chiếu là {amount_text}. "
                "Mô hình dòng tiền toàn hợp đồng còn tạm tính vì chưa có lịch thu–chi cho toàn bộ giá trị; "
                "phần chưa có lịch được giữ là chưa biết, không tự phân bổ."
            )
        return (
            "Đã hoàn tất đánh giá dòng tiền: "
            + scope_note
            + "Khoản thiếu vốn lớn nhất là "
            + f"{maximum:,.0f} VND tại {calculation.lowest_cash_period or 'kỳ chưa xác định'}."
        )

    @staticmethod
    def _result_metadata(
        name: str,
        payload: dict[str, Any],
        ready_input: FinanceReadyInput,
    ) -> dict[str, Any]:
        """Expose only fields that are safe and useful to activity observers."""
        if "error" in payload:
            return {"tool_name": name}
        if name == "read_submission_evidence":
            return {
                "tool_name": name,
                "evidence_id": str(payload["evidence_id"]),
                "evidence_ids": list(payload.get("evidence_ids") or [payload["evidence_id"]]),
                "document_id": str(payload["document_id"]),
                "document_label": str(payload["document_label"]),
                "source_type": "submitted_document",
            }
        if name == "retrieve_finance_team_pack_context":
            return {
                "tool_name": name,
                "team_pack_refs": list(ready_input.team_pack_evidence_refs),
            }
        if name == "run_project_cashflow":
            scenarios = list(payload.get("scenarios") or [])
            scenario_gaps = [
                float(item.get("peak_funding_gap") or 0)
                for item in scenarios
                if isinstance(item, dict)
            ]
            return {
                "tool_name": name,
                "peak_funding_gap": payload["peak_funding_gap"],
                "worst_month": payload.get("lowest_cash_period"),
                "calculation_status": payload.get("calculation_status"),
                "scenario_count": len(scenarios),
                "minimum_peak_funding_gap": min(scenario_gaps) if scenario_gaps else None,
                "maximum_peak_funding_gap": max(scenario_gaps) if scenario_gaps else None,
            }
        if name == "produce_finance_assessment":
            return {
                "tool_name": name,
                "artifact_id": str(payload["artifact_id"]),
                "rule_scores": list(payload.get("rule_scores") or []),
            }
        return {"tool_name": name}

    @staticmethod
    def _deterministic_assessment(
        ready_input: FinanceReadyInput,
        calculation,
    ) -> FinanceAssessment:
        evidence_refs = list(dict.fromkeys([
            *ready_input.submission_evidence_ids,
            *ready_input.team_pack_evidence_refs,
        ]))
        calculation_payload = MiniMaxFinanceToolLoop._calculation_payload(
            ready_input,
            calculation,
            evidence_refs,
        )
        assessment = FinanceAssessment(
            artifact_id=f"{ready_input.intake.case_id}:finance:v{ready_input.artifact_version}",
            produced_by="finance_harness",
            evidence_refs=evidence_refs,
            summary=MiniMaxFinanceToolLoop._assessment_summary(calculation),
            calculation=calculation_payload,
            payload=MiniMaxFinanceToolLoop._assessment_context_payload(ready_input, calculation),
            rule_evaluations=evaluate_finance_rules(
                ready_input.case_package,
                calculation_payload,
                workspace=ready_input.workspace,
                evidence_refs=evidence_refs,
            ),
        )
        validate_finance_assessment(assessment, ready_input, calculation)
        return assessment

    @staticmethod
    def _call_metadata(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "read_submission_evidence" and arguments.get("evidence_id"):
            return {"tool_name": name, "evidence_id": str(arguments["evidence_id"])}
        return {"tool_name": name}

    @staticmethod
    def _record(
        events: list[FinanceAgentEvent],
        event: FinanceAgentEvent,
        event_sink: Callable[[FinanceAgentEvent], None] | None,
    ) -> None:
        events.append(event)
        if event_sink is not None:
            event_sink(event)

    @classmethod
    def _record_narration(
        cls,
        events: list[FinanceAgentEvent],
        event_sink: Callable[[FinanceAgentEvent], None] | None,
        message: PublicReasoningMessage,
        *,
        terminal_category: str = "reasoning",
    ) -> None:
        cls._record(
            events,
            FinanceAgentEvent(
                kind="narration",
                summary=message.text,
                evidence_refs=message.evidence_refs,
                payload_ref=message.message_id,
                metadata={
                    "public_reasoning": message.model_dump(mode="json"),
                    "terminal_category": terminal_category,
                },
            ),
            event_sink,
        )

    @classmethod
    def _record_narration_delta(
        cls,
        events: list[FinanceAgentEvent],
        event_sink: Callable[[FinanceAgentEvent], None] | None,
        *,
        message_id: str,
        delta: str,
    ) -> None:
        cls._record(
            events,
            FinanceAgentEvent(
                kind="narration_delta",
                summary=delta,
                payload_ref=message_id,
                metadata={
                    "message_id": message_id,
                    "category": "reasoning",
                    "delta": delta,
                },
            ),
            event_sink,
        )

    @staticmethod
    def _observation_refs(
        name: str,
        payload: dict[str, Any],
        ready_input: FinanceReadyInput,
    ) -> list[str]:
        if name == "read_submission_evidence" and payload.get("evidence_id"):
            return [str(item) for item in payload.get("evidence_ids") or [payload["evidence_id"]]]
        if name in {"retrieve_finance_team_pack_context", "run_project_cashflow"}:
            return list(ready_input.team_pack_evidence_refs)
        return list(ready_input.submission_evidence_ids)

    def run(
        self,
        ready_input: FinanceReadyInput,
        *,
        event_sink: Callable[[FinanceAgentEvent], None] | None = None,
    ) -> FinanceToolLoopResult:
        events: list[FinanceAgentEvent] = []
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "Determine cash exposure and financing readiness for this submitted opportunity."}]
        calculation = None
        assessment = None
        listed_documents = False
        required_evidence_ids = representative_evidence_ids(ready_input.submission_blocks)
        read_evidence_ids: set[str] = set()
        retrieved_context = False
        non_action_retries = 0
        # One turn per submitted document plus list/context/calculation/
        # artifact/final turns, with recovery room for a provider correction.
        turn_budget = max(self.max_iterations, len(required_evidence_ids) + 8)
        for _ in range(turn_budget):
            if assessment is not None:
                available_tools: list[dict[str, Any]] = []
            elif calculation is not None:
                available_tools = [TOOLS_BY_NAME["produce_finance_assessment"]]
            elif retrieved_context:
                available_tools = [TOOLS_BY_NAME["run_project_cashflow"]]
            elif listed_documents and set(required_evidence_ids).issubset(read_evidence_ids):
                available_tools = [TOOLS_BY_NAME["retrieve_finance_team_pack_context"]]
            elif listed_documents:
                available_tools = [TOOLS_BY_NAME["read_submission_evidence"]]
            else:
                available_tools = [TOOLS_BY_NAME["list_submission_documents"]]
            request_kwargs: dict[str, Any] = {"model": self.model, "messages": messages}
            if available_tools:
                request_kwargs.update({
                    "tools": available_tools,
                    "tool_choice": "auto",
                    "parallel_tool_calls": False,
                })
            next_tool = available_tools[0]["function"]["name"] if available_tools else "finalize_assessment"
            self._record(
                events,
                FinanceAgentEvent(
                    kind="fact",
                    summary="Finance Agent is waiting for the next bounded model turn.",
                    payload_ref="awaiting_model_turn",
                    metadata={"next_tool": next_tool},
                ),
                event_sink,
            )
            response = None
            last_request_error: Exception | None = None
            public_message_id = f"MSG-FIN-{len(events) + 1:04d}"

            for request_attempt in range(2):
                try:
                    response = stream_public_turn(
                        self.client,
                        request_kwargs,
                        on_public_delta=lambda delta: self._record_narration_delta(
                            events,
                            event_sink,
                            message_id=public_message_id,
                            delta=delta,
                        ),
                    )
                    break
                except Exception as error:
                    last_request_error = error
                    if request_attempt == 0 and model_failure_retryable(error):
                        self._record(
                            events,
                            FinanceAgentEvent(
                                kind="fact",
                                summary=(
                                    "Finance provider did not return the bounded turn; "
                                    "the harness is retrying the same permitted action once."
                                ),
                                payload_ref="provider_retry",
                                metadata={"next_tool": next_tool, "attempt": 2},
                            ),
                            event_sink,
                        )
                        continue
                    break
            if response is None:
                failure = last_request_error or RuntimeError("provider request failed")
                failure_code = safe_model_failure_code(failure)
                safe_message = safe_model_failure_message("Finance", failure)
                diagnostic = capture_diagnostic(
                    failure,
                    error_code=failure_code,
                    stage="finance",
                    operation=next_tool,
                    safe_message=safe_message,
                    case_id=ready_input.intake.case_id,
                    retryable=model_failure_retryable(failure),
                    attempt=2 if model_failure_retryable(failure) else 1,
                )
                self._record(
                    events,
                    FinanceAgentEvent(
                        kind="blocked",
                        summary=safe_message,
                        payload_ref=diagnostic.error_id,
                        metadata={
                            "diagnostic": diagnostic.model_dump(mode="json"),
                        },
                    ),
                    event_sink,
                )
                return FinanceToolLoopResult(events=events, blocked_reason="finance_model_request_failed")
            message = response
            calls = getattr(message, "tool_calls", None) or []
            if getattr(message, "content", None):
                public_update = public_model_work_update(
                    stage="finance",
                    message_id=public_message_id,
                    text=str(message.content),
                    next_action=next_tool,
                )
                if public_update is not None:
                    self._record_narration(
                        events,
                        event_sink,
                        public_update,
                        terminal_category="reasoning",
                    )
            if calls or getattr(message, "content", None) is not None:
                messages.append(self._history_message(message))
            if not calls:
                if assessment is not None:
                    self._record(
                        events,
                        FinanceAgentEvent(kind="final", summary="Finance Agent completed the bounded tool loop.", payload_ref=assessment.artifact_id),
                        event_sink,
                    )
                    return FinanceToolLoopResult(events=events, assessment=assessment)
                if non_action_retries < 1:
                    non_action_retries += 1
                    messages.append({
                        "role": "user",
                        "content": f"Bạn phải gọi đúng tool duy nhất đang được cấp ở phase này: {next_tool}. Không trả lời bằng văn bản.",
                    })
                    self._record(
                        events,
                        FinanceAgentEvent(
                            kind="fact",
                            summary="Finance Agent returned no action; harness requested the required bounded tool again.",
                            payload_ref="required_tool_retry",
                            metadata={"next_tool": next_tool},
                        ),
                        event_sink,
                    )
                    continue
                recovery_arguments = (
                    {"evidence_id": next(item for item in required_evidence_ids if item not in read_evidence_ids)}
                    if next_tool == "read_submission_evidence"
                    else {}
                )
                try:
                    payload, calculation, created = self._execute_tool(
                        next_tool, recovery_arguments, ready_input, calculation
                    )
                except (MissingCriticalDriver, ValueError) as error:
                    self._record(events, FinanceAgentEvent(kind="blocked", summary=str(error), payload_ref=next_tool), event_sink)
                    return FinanceToolLoopResult(events=events, blocked_reason=str(error))
                self._record(
                    events,
                    FinanceAgentEvent(
                        kind="fact",
                        summary=f"Finance harness recovered two no-action turns and executed {next_tool}.",
                        payload_ref="phase_recovery",
                        metadata={"executed_tool": next_tool},
                    ),
                    event_sink,
                )
                self._record(
                    events,
                    FinanceAgentEvent(
                        kind="tool_result",
                        summary=f"{next_tool} completed.", payload_ref=next_tool,
                        metadata=self._result_metadata(next_tool, payload, ready_input),
                    ),
                    event_sink,
                )
                if next_tool == "list_submission_documents":
                    listed_documents = True
                elif next_tool == "read_submission_evidence":
                    read_evidence_ids.add(str(payload["evidence_id"]))
                elif next_tool == "retrieve_finance_team_pack_context":
                    retrieved_context = True
                elif next_tool == "run_project_cashflow" and calculation is not None:
                    assessment = self._deterministic_assessment(ready_input, calculation)
                    self._record(events, FinanceAgentEvent(kind="artifact", summary="Validated deterministic Finance Assessment created.", evidence_refs=list(assessment.evidence_refs), payload_ref=assessment.artifact_id, metadata={"artifact_id": assessment.artifact_id, "artifact_type": "finance_assessment", "rule_scores": [item.model_dump(mode="json") for item in assessment.rule_evaluations]}), event_sink)
                    return FinanceToolLoopResult(events=events, assessment=assessment)
                continue
                self._record(
                    events,
                    FinanceAgentEvent(kind="blocked", summary="Agent ended without a validated Finance Assessment."),
                    event_sink,
                )
                return FinanceToolLoopResult(events=events, blocked_reason="agent_ended_without_assessment")
            for call_index, call in enumerate(calls):
                name = call.function.name
                if call_index > 0:
                    # MiniMax may emit a batch despite parallel_tool_calls=False.
                    # Return a response for every provider call (required by the
                    # chat protocol), but never present discarded calls as work.
                    if call_index == 1:
                        self._record(
                            events,
                            FinanceAgentEvent(
                                kind="fact",
                                summary="Finance harness discarded extra tool calls from one provider turn.",
                                payload_ref="extra_tool_calls_discarded",
                                metadata={"discarded_count": len(calls) - 1},
                            ),
                            event_sink,
                        )
                    payload = {"error": "Only one tool call is permitted per Finance Agent turn."}
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(payload)})
                    continue
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                    allowed_names = {tool["function"]["name"] for tool in available_tools}
                    if name not in allowed_names:
                        self._record(
                            events,
                            FinanceAgentEvent(
                                kind="fact",
                                summary=f"Finance harness recovered stale tool {name} as {next_tool}.",
                                payload_ref="phase_recovery",
                                metadata={"requested_tool": name, "executed_tool": next_tool},
                            ),
                            event_sink,
                        )
                        name = next_tool
                        arguments = (
                            {"evidence_id": next(item for item in required_evidence_ids if item not in read_evidence_ids)}
                            if next_tool == "read_submission_evidence"
                            else {}
                        )
                    self._record(
                        events,
                        FinanceAgentEvent(
                            kind="tool_call",
                            summary=f"Finance Agent requested {name}.",
                            payload_ref=name,
                            metadata=self._call_metadata(name, arguments),
                        ),
                        event_sink,
                    )
                    requested_evidence_id = str(arguments.get("evidence_id") or "")
                    requested_payload = (
                        read_document_evidence(ready_input.submission_blocks, requested_evidence_id)
                        if name == "read_submission_evidence"
                        else None
                    )
                    canonical_evidence_id = str(
                        (requested_payload or {}).get("evidence_id") or requested_evidence_id
                    )
                    if name == "read_submission_evidence" and canonical_evidence_id in read_evidence_ids:
                        payload, created = (
                            {"error": "Submitted evidence has already been read in this Finance run."},
                            None,
                        )
                    else:
                        payload, calculation, created = self._execute_tool(name, arguments, ready_input, calculation)
                    self._record(
                        events,
                        FinanceAgentEvent(
                            kind="tool_result",
                            summary=f"{name} completed." if "error" not in payload else str(payload["error"]),
                            payload_ref=name,
                            metadata=self._result_metadata(name, payload, ready_input),
                        ),
                        event_sink,
                    )
                    if "error" not in payload:
                        observation_text = {
                            "list_submission_documents": "Đã xác định phạm vi hồ sơ Finance được cấp quyền.",
                            "read_submission_evidence": "Bằng chứng đã được đọc và đưa vào phạm vi đối chiếu.",
                            "retrieve_finance_team_pack_context": "Các dữ kiện tài chính trong Team Pack đã được nạp để đối chiếu.",
                            "run_project_cashflow": (
                                f"Đã kiểm tra {len(payload.get('scenarios') or [])} cách tính dòng tiền; "
                                "kết quả hiện là tạm tính."
                                if payload.get("calculation_status") == "provisional"
                                else "Đã hoàn tất tính toán khoản thiếu vốn và kỳ dòng tiền thấp nhất."
                            ),
                            "produce_finance_assessment": "Finance Assessment đã được kiểm chứng và có đủ nguồn trích dẫn.",
                        }.get(name, f"{name} đã hoàn tất trong phạm vi được cấp quyền.")
                        observation = public_tool_observation(
                            stage="finance",
                            message_id=f"MSG-FIN-{len(events) + 1:04d}",
                            action=name,
                            evidence_refs=self._observation_refs(name, payload, ready_input),
                            text=observation_text,
                        )
                        self._record_narration(events, event_sink, observation, terminal_category="observation")
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(payload, ensure_ascii=False)})
                    assessment = created or assessment
                    if name == "list_submission_documents" and "error" not in payload:
                        listed_documents = True
                    if name == "read_submission_evidence" and "error" not in payload:
                        read_evidence_ids.add(str(payload["evidence_id"]))
                    if name == "retrieve_finance_team_pack_context" and "error" not in payload:
                        retrieved_context = True
                    if name == "run_project_cashflow" and "error" not in payload and calculation is not None:
                        assessment = self._deterministic_assessment(ready_input, calculation)
                        self._record(
                            events,
                            FinanceAgentEvent(
                                kind="artifact",
                                summary="Validated deterministic Finance Assessment created.",
                                evidence_refs=list(assessment.evidence_refs),
                                payload_ref=assessment.artifact_id,
                                metadata={
                                    "artifact_id": assessment.artifact_id,
                                    "artifact_type": "finance_assessment",
                                    "rule_scores": [
                                        item.model_dump(mode="json")
                                        for item in assessment.rule_evaluations
                                    ],
                                },
                            ),
                            event_sink,
                        )
                        self._record(
                            events,
                            FinanceAgentEvent(
                                kind="final",
                                summary="Finance Agent completed the bounded tool loop.",
                                payload_ref=assessment.artifact_id,
                            ),
                            event_sink,
                        )
                        return FinanceToolLoopResult(events=events, assessment=assessment)
                except (json.JSONDecodeError, MissingCriticalDriver, ValueError) as error:
                    self._record(
                        events,
                        FinanceAgentEvent(kind="blocked", summary=str(error), payload_ref=name),
                        event_sink,
                    )
                    return FinanceToolLoopResult(events=events, blocked_reason=str(error))
        self._record(
            events,
            FinanceAgentEvent(kind="blocked", summary="Finance Agent exceeded the tool-loop limit."),
            event_sink,
        )
        return FinanceToolLoopResult(events=events, blocked_reason="max_iterations_exceeded")
