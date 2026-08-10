"""Bounded MiniMax tool-calling loop for Decision & Partner."""
from copy import deepcopy
import json
from typing import Any, Callable

from pydantic import BaseModel, Field

from opc_mis.agents.decision.contracts import DecisionReadyInput
from opc_mis.agents.decision.events import DecisionAgentEvent
from opc_mis.agents.public_stream import stream_public_turn
from opc_mis.agents.evidence_documents import (
    document_inventory,
    read_document_evidence,
    representative_evidence_ids,
)
from opc_mis.artifacts import DecisionDraft
from opc_mis.decision_confidence import evaluate_artifact_decision_confidence
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.decision_reporting import compose_decision_report
from opc_mis.partner_options import evaluate_partner_options
from opc_mis.decision_scoring import (
    build_decision_policy,
    evaluate_decision_rule,
    evaluate_finance_rules,
    evaluate_risk_rules,
)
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


class DecisionToolLoopResult(BaseModel):
    events: list[DecisionAgentEvent] = Field(default_factory=list)
    draft: DecisionDraft | None = None
    blocked_reason: str | None = None


TOOLS = [
    {"type": "function", "function": {"name": "list_submission_documents", "description": "List authorised submitted document IDs and evidence IDs.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "read_submission_evidence", "description": "Read one authorised evidence preview by evidence_id.", "parameters": {"type": "object", "properties": {"evidence_id": {"type": "string"}}, "required": ["evidence_id"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "retrieve_decision_context", "description": "Retrieve read-only Finance/Risk handoffs, governance policy and partner catalog references.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {
        "type": "function",
        "function": {
            "name": "run_decision_controls",
            "description": (
                "Submit the concise Founder-facing report you authored from the "
                "validated Finance/Risk handoffs. The harness verifies every citation "
                "and numeric claim before creating the Decision Draft."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "narrative": {
                        "type": "object",
                        "properties": {
                            "executive_rationale": {"type": "string", "minLength": 12},
                            "blocks": {
                                "type": "array",
                                "minItems": 4,
                                "maxItems": 4,
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "section_id": {
                                            "type": "string",
                                            "enum": [
                                                "financial_viability",
                                                "risk_and_execution",
                                                "partner_fit",
                                                "conditions_and_uncertainty",
                                            ],
                                        },
                                        "lead": {"type": "string", "minLength": 3},
                                        "body": {"type": "string", "minLength": 3},
                                        "citation_sources": {
                                            "type": "array",
                                            "minItems": 1,
                                            "items": {
                                                "type": "string",
                                                "enum": ["finance", "risk", "partner"],
                                            },
                                        },
                                    },
                                    "required": [
                                        "section_id",
                                        "lead",
                                        "body",
                                        "citation_sources",
                                    ],
                                    "additionalProperties": False,
                                },
                            },
                        },
                        "required": ["executive_rationale", "blocks"],
                        "additionalProperties": False,
                    }
                },
                "required": ["narrative"],
                "additionalProperties": False,
            },
        },
    },
]
TOOLS_BY_NAME = {tool["function"]["name"]: tool for tool in TOOLS}
SYSTEM_PROMPT = """You are the bounded Decision & Partner Agent. Use only the provided tools. Synthesize from validated Finance/Risk handoffs and the approved Decision-specific credit, partner, and API context. Do not request or infer raw Finance-only, Risk-only, or submitted-document facts unless the harness explicitly offers an evidence tool. Never invent a partner, policy result, risk fact or financial fact. Never reveal private chain-of-thought.
Call exactly one tool offered in the current turn. Ordinary assistant content may contain a
short public work update suitable for the Founder terminal, but it must not contain hidden
reasoning, secrets, raw document content, or unverified conclusions. In the final
run_decision_controls call, author a concise Vietnamese Decision Report: one executive
rationale and exactly four short blocks. Each block needs a bold-style lead, a readable body,
and only the semantic citation sources finance, risk, or partner. The harness validates the
schema, allowed source lineage, and every numeric claim; invalid reports are blocked.
The harness scores RR-006, combines all seven locked rule evaluations, and owns the final
recommendation/disposition. Explain that policy result; never change upstream scores or
author a different recommendation. If Finance marks its calculation provisional, describe
the funding figure as a temporary range based on the data currently scheduled, state what
schedule is missing, and do not present any partner product as the final recommendation."""


class MiniMaxDecisionToolLoop:
    def __init__(self, *, client=None, model: str | None = None, max_iterations: int = 8):
        config = load_provider_config()
        self.client = client or build_client(config)
        self.model = model or config.model
        self.max_iterations = max_iterations

    @staticmethod
    def _history_message(message: Any):
        history = {
            "role": getattr(message, "role", "assistant"),
            "content": getattr(message, "content", None),
        }
        tool_calls = [{"id": call.id, "type": "function", "function": {"name": call.function.name, "arguments": call.function.arguments}} for call in (getattr(message, "tool_calls", None) or [])]
        if tool_calls:
            history["tool_calls"] = tool_calls
        return history

    @staticmethod
    def _record(events, event, sink):
        events.append(event)
        if sink: sink(event)

    @classmethod
    def _record_narration(
        cls,
        events: list[DecisionAgentEvent],
        sink: Callable[[DecisionAgentEvent], None] | None,
        message: PublicReasoningMessage,
        *,
        terminal_category: str = "reasoning",
    ) -> None:
        cls._record(
            events,
            DecisionAgentEvent(
                kind="narration",
                summary=message.text,
                evidence_refs=message.evidence_refs,
                payload_ref=message.message_id,
                metadata={
                    "public_reasoning": message.model_dump(mode="json"),
                    "terminal_category": terminal_category,
                },
            ),
            sink,
        )

    @classmethod
    def _record_narration_delta(
        cls,
        events: list[DecisionAgentEvent],
        sink: Callable[[DecisionAgentEvent], None] | None,
        *,
        message_id: str,
        delta: str,
    ) -> None:
        cls._record(
            events,
            DecisionAgentEvent(
                kind="narration_delta",
                summary=delta,
                payload_ref=message_id,
                metadata={
                    "message_id": message_id,
                    "category": "reasoning",
                    "delta": delta,
                },
            ),
            sink,
        )

    @staticmethod
    def _partner_label(products):
        if not products: return None
        product = products[0]
        return str(product.get("product_name") or product.get("name") or product.get("product_id") or "Approved partner product")

    @staticmethod
    def _report_validation_category(error: ValueError) -> str:
        message = str(error).lower()
        if "unsupported numeric claim" in message:
            return "unsupported_numeric_claim"
        if "technical reference" in message:
            return "technical_reference"
        if "invalid authored narrative" in message:
            return "schema_or_citation"
        return "report_validation"

    @staticmethod
    def _report_repair_instruction(category: str) -> str:
        common = (
            "Author the report again with exactly four sections and only the "
            "allowed citation aliases finance, risk, or partner. Do not expose "
            "technical IDs."
        )
        if category == "unsupported_numeric_claim":
            return (
                f"{common} Remove every numeric expression from the authored "
                "narrative, including digits, written amounts, rates, counts, "
                "dates, and percentages. Describe magnitude qualitatively; the "
                "verified metrics are rendered separately by the backend."
            )
        if category == "technical_reference":
            return (
                f"{common} Replace every run, evidence, intake, trace, span, or "
                "artifact identifier with a human business phrase."
            )
        if category == "schema_or_citation":
            return (
                f"{common} Return exactly one block for each section_id in this "
                "order: financial_viability, risk_and_execution, partner_fit, "
                "conditions_and_uncertainty. Every block must have lead, body, "
                "and citation_sources. citation_sources may contain only these "
                "exact aliases: finance, risk, partner. Do not repeat or omit a section."
            )
        return (
            f"{common} Ensure the executive rationale and all four blocks satisfy "
            "the required schema before calling the tool again."
        )

    @staticmethod
    def _report_tool(*, numeric_free: bool = False) -> dict[str, Any]:
        tool = deepcopy(TOOLS_BY_NAME["run_decision_controls"])
        if not numeric_free:
            return tool
        narrative = tool["function"]["parameters"]["properties"]["narrative"]
        narrative["properties"]["executive_rationale"]["pattern"] = "^[^0-9]*$"
        block = narrative["properties"]["blocks"]["items"]
        block["properties"]["lead"]["pattern"] = "^[^0-9]*$"
        block["properties"]["body"]["pattern"] = "^[^0-9]*$"
        tool["function"]["description"] += (
            " This repair call must contain no digit characters in any "
            "narrative string."
        )
        return tool

    @staticmethod
    def _decision_context_payload(ready_input: DecisionReadyInput) -> dict[str, Any]:
        finance = ready_input.finance_assessment
        risk = ready_input.risk_assessment
        return {
            "finance_assessment": {
                "summary": finance.summary,
                "calculation": finance.calculation or {},
                "facts": finance.payload,
                "rule_evaluations": [
                    item.model_dump(mode="json")
                    for item in finance.rule_evaluations
                ],
            },
            "risk_assessment": {
                "summary": risk.summary,
                "risk_level": risk.payload.get("risk_level"),
                "rule_codes": list(risk.rule_codes),
                "facts": risk.payload,
                "rule_evaluations": [
                    item.model_dump(mode="json")
                    for item in risk.rule_evaluations
                ],
            },
            "credit_profile": ready_input.case_package.credit_profile,
            "approved_partner_products": ready_input.case_package.bank_products,
            "api_governance": {
                "snapshot": ready_input.case_package.api_governance_snapshot,
                "evaluations": ready_input.case_package.api_governance_evaluations,
            },
        }

    @classmethod
    def _decision_controls(cls, ready_input, authored_narrative=None):
        risk = ready_input.risk_assessment
        finance = ready_input.finance_assessment
        finance_calculation = finance.calculation or finance.payload.get("project_cashflow") or {}
        finance_is_provisional = finance_calculation.get("calculation_status") == "provisional"
        risk_level = str(risk.payload.get("risk_level") or "medium").lower()
        peak_gap = float(finance_calculation.get("peak_funding_gap") or 0)
        confidence = evaluate_artifact_decision_confidence(finance, risk)
        finance_rules = list(finance.rule_evaluations) or evaluate_finance_rules(
            ready_input.case_package,
            finance.calculation or finance.payload.get("project_cashflow") or {},
            evidence_refs=finance.evidence_refs,
        )
        risk_rules = list(risk.rule_evaluations) or evaluate_risk_rules(
            ready_input.case_package,
            evidence_refs=risk.evidence_refs,
        )
        decision_rule = evaluate_decision_rule(
            confidence.score,
            evidence_refs=[finance.artifact_id, risk.artifact_id],
        )
        policy = build_decision_policy([*finance_rules, *risk_rules, decision_rule])
        recommendation = policy.recommendation
        required_actions = list(dict.fromkeys(
            item.required_action
            for item in policy.rule_evaluations
            if item.status == "hit" or item.hard_gate_triggered
        ))
        if policy.disposition == "pending_founder_approval":
            required_actions.append(
                "Founder xác nhận các điều kiện bảo vệ trước khi thực hiện."
            )
        if finance_is_provisional:
            required_actions.append(
                "Bổ sung lịch thu–chi cho phần giá trị hợp đồng còn thiếu để hoàn thiện mô hình dòng tiền toàn hợp đồng."
            )
        confirmed_change_types = list(
            dict.fromkeys(
                str(change.get("change_type"))
                for change in ready_input.confirmed_changes
                if change.get("change_type")
            )
        )
        if "finance_condition_change" in confirmed_change_types:
            required_actions.append(
                "Đánh giá lại điều kiện phù hợp của đối tác theo tỷ lệ tài sản "
                "bảo đảm, lãi suất và phí đã điều chỉnh."
            )
        partner_option_evaluation = evaluate_partner_options(
            ready_input.case_package.bank_products,
            reference_amount=peak_gap,
            confirmed_changes=ready_input.confirmed_changes,
        )
        partner = (
            partner_option_evaluation["selected_product_name"]
            if peak_gap > 0 and not finance_is_provisional
            else None
        )
        evidence_refs = list(dict.fromkeys([
            finance.artifact_id,
            risk.artifact_id,
            *ready_input.decision_context_refs,
        ]))
        draft = DecisionDraft(
            artifact_id=f"{ready_input.intake.case_id}:decision:v{ready_input.decision_version}",
            produced_by="decision_harness",
            evidence_refs=evidence_refs,
            summary=(
                f"Deterministic weighted decision: {recommendation}; "
                f"score {policy.weighted_score if policy.weighted_score is not None else 'provisional'}; "
                f"disposition {policy.disposition}."
            ),
            recommendation=recommendation,
            rule_evaluations=[decision_rule],
            policy_evaluation=policy,
            payload={
                "required_actions": list(dict.fromkeys(required_actions)),
                "partner_recommendation": partner,
                "partner_option_evaluation": partner_option_evaluation,
                "risk_notes": list(risk.rule_codes),
                "risk_level": risk_level,
                "finance_assessment": finance.artifact_id,
                "risk_assessment": risk.artifact_id,
                "confirmed_change_types": confirmed_change_types,
                "decision_policy": policy.model_dump(mode="json"),
                "recommendation_confidence": confidence.model_dump(mode="json"),
            },
        )
        report = compose_decision_report(
            case_id=ready_input.intake.case_id,
            revision_id=ready_input.revision_id,
            decision_version=ready_input.decision_version,
            decision_draft=draft,
            finance_assessment=finance,
            risk_assessment=risk,
            partner_products=ready_input.case_package.bank_products,
            confirmed_changes=ready_input.confirmed_changes,
            authored_narrative=authored_narrative,
        )
        draft.payload["decision_report"] = report.model_dump(mode="json")
        return {
            "recommendation": recommendation,
            "required_action_count": len(required_actions),
            "partner_recommendation": partner,
            "risk_level": risk_level,
            "weighted_score": policy.weighted_score,
            "disposition": policy.disposition,
        }, draft

    def run(self, ready_input: DecisionReadyInput, *, event_sink: Callable[[DecisionAgentEvent], None] | None = None):
        events, messages = [], [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "Create a decision draft from the validated Finance and Risk handoffs."}]
        required_ids = representative_evidence_ids(ready_input.submission_blocks)
        listed, context_loaded, retries, report_retries, read_ids = (
            not required_ids,
            False,
            0,
            0,
            set(),
        )
        report_repair_category: str | None = None
        # Baseline work is list + every evidence item + context + report.
        # The bounded extra allowance covers no-action recovery in more than
        # one phase and at most two report validation repairs.
        turn_budget = max(self.max_iterations, len(required_ids) + 9)
        for _ in range(turn_budget):
            if context_loaded:
                available = [self._report_tool(
                    numeric_free=(
                        report_repair_category == "unsupported_numeric_claim"
                    )
                )]
            elif listed and set(required_ids).issubset(read_ids): available = [TOOLS_BY_NAME["retrieve_decision_context"]]
            elif listed: available = [TOOLS_BY_NAME["read_submission_evidence"]]
            else: available = [TOOLS_BY_NAME["list_submission_documents"]]
            next_tool = available[0]["function"]["name"]
            response = None
            last_request_error: Exception | None = None
            public_message_id = f"MSG-DEC-{len(events) + 1:04d}"

            for request_attempt in range(2):
                try:
                    response = stream_public_turn(
                        self.client,
                        {
                            "model": self.model,
                            "messages": messages,
                            "tools": available,
                            "tool_choice": (
                                {
                                    "type": "function",
                                    "function": {"name": next_tool},
                                }
                                if next_tool == "run_decision_controls"
                                else "auto"
                            ),
                            "parallel_tool_calls": False,
                        },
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
                            DecisionAgentEvent(
                                kind="fact",
                                summary=(
                                    "Decision provider did not return the bounded turn; "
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
                safe_message = safe_model_failure_message("Decision", failure)
                diagnostic = capture_diagnostic(
                    failure,
                    error_code=failure_code,
                    stage="decision",
                    operation=next_tool,
                    safe_message=safe_message,
                    case_id=ready_input.intake.case_id,
                    revision_id=ready_input.revision_id,
                    retryable=model_failure_retryable(failure),
                    attempt=2 if model_failure_retryable(failure) else 1,
                )
                self._record(
                    events,
                    DecisionAgentEvent(
                        kind="blocked",
                        summary=safe_message,
                        payload_ref=diagnostic.error_id,
                        metadata={
                            "diagnostic": diagnostic.model_dump(mode="json"),
                        },
                    ),
                    event_sink,
                )
                return DecisionToolLoopResult(events=events, blocked_reason="decision_model_request_failed")
            message = response
            calls = getattr(message, "tool_calls", None) or []
            if getattr(message, "content", None):
                public_update = public_model_work_update(
                    stage="decision",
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
                if retries < 1:
                    retries += 1; messages.append({"role": "user", "content": f"You must call the only permitted tool for this phase: {next_tool}. Do not answer with text."}); continue
                recovery_arguments = {"evidence_id": next(item for item in required_ids if item not in read_ids)} if next_tool == "read_submission_evidence" else {}
                self._record(events, DecisionAgentEvent(kind="fact", summary=f"Decision harness recovered two no-action turns and executed {next_tool}.", payload_ref="phase_recovery", metadata={"executed_tool": next_tool}), event_sink)
                if next_tool == "list_submission_documents":
                    payload = {"documents": document_inventory(ready_input.submission_blocks)}; listed = True
                elif next_tool == "read_submission_evidence":
                    payload = read_document_evidence(ready_input.submission_blocks, recovery_arguments["evidence_id"])
                    read_ids.add(str(payload["evidence_id"]))
                elif next_tool == "retrieve_decision_context":
                    payload = self._decision_context_payload(ready_input)
                    context_loaded = True
                else:
                    self._record(
                        events,
                        DecisionAgentEvent(
                            kind="blocked",
                            summary=(
                                "Decision Agent did not author the required report "
                                "inside the validated final tool call."
                            ),
                            payload_ref="decision_report_missing",
                        ),
                        event_sink,
                    )
                    return DecisionToolLoopResult(
                        events=events,
                        blocked_reason="decision_report_not_authored",
                    )
                recovery_metadata = {"tool_name": next_tool}
                if next_tool == "read_submission_evidence":
                    recovery_metadata.update({
                        "evidence_id": payload["evidence_id"],
                        "evidence_ids": payload.get("evidence_ids") or [payload["evidence_id"]],
                        "document_id": payload["document_id"],
                        "document_label": payload["document_label"],
                    })
                self._record(events, DecisionAgentEvent(kind="tool_result", summary=f"{next_tool} completed.", payload_ref=next_tool, metadata=recovery_metadata), event_sink)
                if next_tool == "run_decision_controls":
                    self._record(events, DecisionAgentEvent(kind="artifact", summary="Validated deterministic Decision Draft created.", evidence_refs=assessment.evidence_refs, payload_ref=assessment.artifact_id), event_sink)
                    return DecisionToolLoopResult(events=events, draft=assessment)
                continue
                self._record(events, DecisionAgentEvent(kind="blocked", summary="Agent ended before deterministic decision controls completed."), event_sink); return DecisionToolLoopResult(events=events, blocked_reason="agent_ended_without_decision_draft")
            if len(calls) > 1:
                # Some OpenAI-compatible providers emit a batch even when
                # parallel_tool_calls=False. Acknowledge every call id to keep
                # the chat protocol valid, but execute only the first bounded
                # business action and never present discarded calls as work.
                self._record(
                    events,
                    DecisionAgentEvent(
                        kind="fact",
                        summary="Decision harness discarded extra tool calls from one provider turn.",
                        payload_ref="extra_tool_calls_discarded",
                        metadata={"discarded_count": len(calls) - 1},
                    ),
                    event_sink,
                )
                for discarded_call in calls[1:]:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": discarded_call.id,
                        "content": json.dumps({
                            "error": "Only one tool call is permitted per Decision Agent turn.",
                        }),
                    })
            # A no-action retry belongs only to the current bounded phase.
            # Once the provider returns a tool call, a later phase gets its
            # own retry allowance instead of inheriting the earlier miss.
            retries = 0
            call = calls[0]; name = call.function.name
            try: arguments = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError: arguments = {}
            allowed_names = {item["function"]["name"] for item in available}
            if name not in allowed_names:
                self._record(
                    events,
                    DecisionAgentEvent(
                        kind="fact",
                        summary=f"Decision harness recovered stale tool {name} as {next_tool}.",
                        payload_ref="phase_recovery",
                        metadata={"requested_tool": name, "executed_tool": next_tool},
                    ),
                    event_sink,
                )
                name = next_tool
                arguments = (
                    {"evidence_id": next(item for item in required_ids if item not in read_ids)}
                    if next_tool == "read_submission_evidence"
                    else {}
                )
            self._record(events, DecisionAgentEvent(kind="tool_call", summary=f"Decision Agent requested {name}.", payload_ref=name), event_sink)
            assessment = None
            if name == "list_submission_documents": payload = {"documents": document_inventory(ready_input.submission_blocks)}; listed = True
            elif name == "read_submission_evidence":
                evidence_id = str(arguments.get("evidence_id") or "")
                payload = read_document_evidence(ready_input.submission_blocks, evidence_id)
                canonical_id = str((payload or {}).get("evidence_id") or "")
                if payload is None or canonical_id in read_ids:
                    next_evidence_id = next(item for item in required_ids if item not in read_ids)
                    self._record(events, DecisionAgentEvent(kind="fact", summary=f"Decision harness recovered an invalid evidence request and read {next_evidence_id}.", payload_ref="phase_recovery", metadata={"requested_evidence_id": evidence_id, "executed_evidence_id": next_evidence_id}), event_sink)
                    payload = read_document_evidence(ready_input.submission_blocks, next_evidence_id)
                    canonical_id = next_evidence_id
                read_ids.add(canonical_id)
            elif name == "retrieve_decision_context":
                payload = self._decision_context_payload(ready_input)
                context_loaded = True
            else:
                try:
                    if not isinstance(arguments.get("narrative"), dict):
                        raise ValueError("The final tool call is missing authored narrative.")
                    payload, assessment = self._decision_controls(
                        ready_input,
                        arguments["narrative"],
                    )
                except ValueError as error:
                    validation_category = self._report_validation_category(error)
                    if report_retries < 2:
                        report_retries += 1
                        report_repair_category = validation_category
                        self._record(
                            events,
                            DecisionAgentEvent(
                                kind="fact",
                                summary=(
                                    "Decision Report chưa qua kiểm định; harness "
                                    "đang yêu cầu Agent sửa đúng một lần."
                                ),
                                payload_ref="report_validation_retry",
                                metadata={
                                    "validation_category": validation_category,
                                },
                            ),
                            event_sink,
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": json.dumps(
                                    {
                                        "status": "validation_failed",
                                        "validation_category": validation_category,
                                        "instruction": self._report_repair_instruction(
                                            validation_category
                                        ),
                                    },
                                    ensure_ascii=False,
                                ),
                            }
                        )
                        continue
                    diagnostic = capture_diagnostic(
                        error,
                        error_code="DECISION_REPORT_VALIDATION_FAILED",
                        stage="decision",
                        operation="validate_decision_report",
                        safe_message=(
                            "Decision Report failed citation or numeric validation."
                        ),
                        case_id=ready_input.intake.case_id,
                        revision_id=ready_input.revision_id,
                        retryable=False,
                        attempt=report_retries + 1,
                    )
                    self._record(
                        events,
                        DecisionAgentEvent(
                            kind="blocked",
                            summary="Decision Report failed citation or numeric validation.",
                            payload_ref=diagnostic.error_id,
                            metadata={
                                "diagnostic": diagnostic.model_dump(mode="json"),
                                "validation_category": validation_category,
                            },
                        ),
                        event_sink,
                    )
                    return DecisionToolLoopResult(
                        events=events,
                        blocked_reason="decision_report_validation_failed",
                    )
            metadata = {"tool_name": name}
            if name == "read_submission_evidence" and "error" not in payload: metadata.update({"evidence_id": payload["evidence_id"], "evidence_ids": payload.get("evidence_ids") or [payload["evidence_id"]], "document_id": payload["document_id"], "document_label": payload["document_label"]})
            if name == "retrieve_decision_context" and "error" not in payload: metadata["decision_context_refs"] = ready_input.decision_context_refs
            if name == "run_decision_controls" and "error" not in payload: metadata.update(payload)
            self._record(events, DecisionAgentEvent(kind="tool_result", summary=f"{name} completed." if "error" not in payload else str(payload["error"]), payload_ref=name, metadata=metadata), event_sink)
            if "error" not in payload:
                observation_refs = (
                    [str(item) for item in payload.get("evidence_ids") or [payload["evidence_id"]]]
                    if name == "read_submission_evidence" and payload.get("evidence_id")
                    else list(ready_input.decision_context_refs)
                    if name in {"retrieve_decision_context", "run_decision_controls"}
                    else list(ready_input.submission_evidence_ids)
                )
                observation = public_tool_observation(
                    stage="decision",
                    message_id=f"MSG-DEC-{len(events) + 1:04d}",
                    action=name,
                    evidence_refs=observation_refs,
                    text={
                        "list_submission_documents": "Đã xác định phạm vi hồ sơ Decision được cấp quyền.",
                        "read_submission_evidence": "Bằng chứng đã được đọc để kiểm tra tính nhất quán của handoff.",
                        "retrieve_decision_context": "Finance, Risk, governance và danh mục đối tác đã được nạp trong phạm vi read-only.",
                        "run_decision_controls": "Decision controls đã tạo khuyến nghị và điều kiện bảo vệ có căn cứ.",
                    }.get(name, f"{name} đã hoàn tất trong phạm vi được cấp quyền."),
                )
                self._record_narration(events, event_sink, observation, terminal_category="observation")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(payload, ensure_ascii=False)})
            if assessment:
                self._record(events, DecisionAgentEvent(kind="artifact", summary="Validated deterministic Decision Draft created.", evidence_refs=assessment.evidence_refs, payload_ref=assessment.artifact_id, metadata={"artifact_type": "decision_draft"}), event_sink)
                self._record(events, DecisionAgentEvent(kind="final", summary="Decision Agent completed the bounded tool loop.", payload_ref=assessment.artifact_id), event_sink)
                return DecisionToolLoopResult(events=events, draft=assessment)
        self._record(events, DecisionAgentEvent(kind="blocked", summary="Decision Agent exceeded the tool-loop limit."), event_sink)
        return DecisionToolLoopResult(events=events, blocked_reason="max_iterations_exceeded")
