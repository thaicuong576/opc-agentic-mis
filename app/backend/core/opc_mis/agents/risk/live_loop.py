"""Bounded MiniMax tool-calling loop for Risk & Compliance."""
from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any, Callable

from pydantic import BaseModel, Field

from opc_mis.agents.risk.contracts import RiskReadyInput
from opc_mis.agents.risk.events import RiskAgentEvent
from opc_mis.agents.public_stream import stream_public_turn
from opc_mis.agents.evidence_documents import (
    document_inventory,
    read_document_evidence,
    representative_evidence_ids,
)
from opc_mis.artifacts import RiskAssessment
from opc_mis.diagnostics import capture_diagnostic
from opc_mis.finance_tools import ProjectCashflowResult
from opc_mis.decision_scoring import evaluate_risk_rules
from opc_mis.risk_tools import evaluate_contract_exposure, evaluate_delivery_capacity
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


class RiskToolLoopResult(BaseModel):
    events: list[RiskAgentEvent] = Field(default_factory=list)
    assessment: RiskAssessment | None = None
    blocked_reason: str | None = None


TOOLS = [
    {"type": "function", "function": {"name": "list_submission_documents", "description": "List authorised submitted document IDs and evidence IDs.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "read_submission_evidence", "description": "Read one authorised evidence preview by evidence_id.", "parameters": {"type": "object", "properties": {"evidence_id": {"type": "string"}}, "required": ["evidence_id"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "retrieve_risk_team_pack_context", "description": "Retrieve authorised risk rules, alerts and Finance Assessment references.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "run_risk_controls", "description": "Run deterministic exposure, capacity and governance controls after context retrieval.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
]
TOOLS_BY_NAME = {tool["function"]["name"]: tool for tool in TOOLS}

SYSTEM_PROMPT = """You are the bounded Risk & Compliance Agent. Use only the provided tools.
Read each authorised submitted evidence item, retrieve the approved risk context, then run
deterministic risk controls. Never invent rule outcomes, severity, alerts or financial facts.
Never reveal chain-of-thought. Write tool arguments in Vietnamese where applicable.
The harness deterministically scores only RR-001, RR-004 and RR-007; Finance-owned rule
scores remain read-only handoff context and must never be rewritten here.
Call exactly one tool offered in the current turn. Before the tool call, assistant content
may contain one short Vietnamese public work update describing what you are checking and
why. It is streamed to the Founder terminal, so never put private chain-of-thought, secrets,
raw document content, technical IDs, numeric conclusions, or unverified conclusions there."""


class MiniMaxRiskToolLoop:
    def __init__(self, *, client=None, model: str | None = None, max_iterations: int = 8) -> None:
        config = load_provider_config()
        self.client = client or build_client(config)
        self.model = model or config.model
        self.max_iterations = max_iterations

    @staticmethod
    def _history_message(message: Any) -> dict[str, Any]:
        history = {
            "role": getattr(message, "role", "assistant"),
            "content": getattr(message, "content", None),
        }
        tool_calls = [{"id": call.id, "type": "function", "function": {"name": call.function.name, "arguments": call.function.arguments}} for call in (getattr(message, "tool_calls", None) or [])]
        if tool_calls:
            history["tool_calls"] = tool_calls
        return history

    @staticmethod
    def _record(events: list[RiskAgentEvent], event: RiskAgentEvent, sink: Callable[[RiskAgentEvent], None] | None) -> None:
        events.append(event)
        if sink:
            sink(event)

    @classmethod
    def _record_narration(
        cls,
        events: list[RiskAgentEvent],
        sink: Callable[[RiskAgentEvent], None] | None,
        message: PublicReasoningMessage,
        *,
        terminal_category: str = "reasoning",
    ) -> None:
        cls._record(
            events,
            RiskAgentEvent(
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
        events: list[RiskAgentEvent],
        sink: Callable[[RiskAgentEvent], None] | None,
        *,
        message_id: str,
        delta: str,
    ) -> None:
        cls._record(
            events,
            RiskAgentEvent(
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
    def _alert_scope(ready_input: RiskReadyInput, alert: dict[str, Any]) -> str:
        package = ready_input.case_package
        customer_id = str((package.customer or {}).get("customer_id") or "")
        case_record_ids = {
            str(value)
            for value in (
                customer_id,
                (package.contract or {}).get("contract_id"),
                *[item.get("order_id") for item in package.orders],
                *[item.get("invoice_id") for item in package.invoices],
                *[item.get("credit_case_id") for item in package.credit_profiles],
                *[
                    item.get("txn_id")
                    for item in package.bank_txn
                    if customer_id and str(item.get("counterparty_id") or "") == customer_id
                ],
            )
            if value not in (None, "")
        }
        related = str(alert.get("related_record") or "")
        related_tokens = {
            token.upper()
            for token in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+", related)
        }
        if related_tokens.intersection({value.upper() for value in case_record_ids}):
            return "case_specific"
        cashflow_periods = {
            str(row.get("month"))
            for row in package.cashflow_series
            if row.get("month") not in (None, "")
        }
        if related in cashflow_periods:
            return "operating_context"
        return "company_wide"

    @staticmethod
    def _risk_controls(ready_input: RiskReadyInput) -> tuple[dict[str, Any], RiskAssessment]:
        calculation = ProjectCashflowResult.model_validate(
            ready_input.finance_assessment.calculation or ready_input.finance_assessment.payload["project_cashflow"]
        )
        exposure = evaluate_contract_exposure(ready_input.workspace.facts, calculation)
        capacity = evaluate_delivery_capacity(ready_input.workspace.facts, ready_input.workspace.team_pack_context)
        evidence_refs = list(dict.fromkeys([
            *ready_input.submission_evidence_ids,
            *ready_input.team_pack_evidence_refs,
            *ready_input.finance_assessment.evidence_refs,
        ]))
        rule_evaluations = evaluate_risk_rules(
            ready_input.case_package,
            workspace=ready_input.workspace,
            evidence_refs=evidence_refs,
        )
        governance = [item.model_dump(mode="json") for item in rule_evaluations]
        governance_hits = [
            item.rule_id for item in rule_evaluations if item.status == "hit"
        ]
        alert_scopes = [
            {
                "alert_id": str(alert.get("alert_id") or alert.get("id") or alert.get("record_id") or "alert"),
                "scope": MiniMaxRiskToolLoop._alert_scope(ready_input, alert),
                "severity": str(alert.get("severity") or "").lower() or None,
                "related_record": alert.get("related_record"),
            }
            for alert in ready_input.case_package.alerts
        ]
        alert_ids = [item["alert_id"] for item in alert_scopes]
        case_alerts = [item for item in alert_scopes if item["scope"] != "company_wide"]
        company_alerts = [item for item in alert_scopes if item["scope"] == "company_wide"]
        codes = list(dict.fromkeys([*exposure.rule_codes, *capacity.rule_codes, *governance_hits]))
        case_codes = list(dict.fromkeys([
            *exposure.rule_codes,
            *capacity.rule_codes,
            *governance_hits,
        ]))
        critical_case_alert = any(item["severity"] == "critical" for item in case_alerts)
        high_case_alert = any(item["severity"] in {"high", "critical"} for item in case_alerts)
        rr001_hit = any(item.rule_id == "RR-001" and item.status == "hit" for item in rule_evaluations)
        warning_rules = [item.rule_id for item in rule_evaluations if item.status == "warning"]
        risk_level = (
            "critical" if rr001_hit or critical_case_alert
            else "high" if case_codes or high_case_alert
            else "medium" if warning_rules
            else "low"
        )
        company_context_level = (
            "critical" if any(item["severity"] == "critical" for item in company_alerts)
            else "high" if any(item["severity"] == "high" for item in company_alerts)
            else None
        )
        flags = list(dict.fromkeys([
            *case_codes,
            *[f"ALERT:{item['alert_id']}" for item in case_alerts],
            *[f"COMPANY_ALERT:{item['alert_id']}" for item in company_alerts],
        ]))
        assessment = RiskAssessment(
            artifact_id=f"{ready_input.intake.case_id}:risk:v{ready_input.artifact_version}",
            produced_by="risk_harness",
            evidence_refs=evidence_refs,
            summary=(
                f"Đánh giá rủi ro xác định: mức {risk_level}; "
                f"{len(case_codes)} case rule hit; {len(case_alerts)} cảnh báo thuộc case/bối cảnh vận hành "
                f"và {len(company_alerts)} cảnh báo toàn công ty được giữ riêng."
            ),
            # Keep deterministic operational control codes for backward audit
            # compatibility; only RR-001/RR-004/RR-007 appear in the typed
            # weighted evaluations owned by this agent.
            rule_codes=codes,
            rule_evaluations=rule_evaluations,
            payload={
                "risk_level": risk_level,
                "case_risk_level": risk_level,
                "company_context_level": company_context_level,
                "risk_flags": flags,
                "human_checkpoints": ["Founder review required for high or critical risk."] if risk_level in {"high", "critical"} else [],
                "contract_exposure": exposure.model_dump(mode="json"),
                "delivery_capacity": capacity.model_dump(mode="json"),
                "governance_evaluations": governance,
                "alert_ids": alert_ids,
                "alert_scopes": alert_scopes,
                "case_rule_codes": case_codes,
                "company_wide_alert_ids": [item["alert_id"] for item in company_alerts],
                "control_groups": {
                    "project_scenario_controls": list(exposure.rule_codes),
                    "capacity_controls": list(capacity.rule_codes),
                    "team_pack_governance_rules": governance_hits,
                },
                "risk_level_basis": {
                    "case_rule_codes": case_codes,
                    "weighted_model_rule_hits": governance_hits,
                    "weighted_model_rule_warnings": warning_rules,
                    "case_and_operating_alert_ids": [item["alert_id"] for item in case_alerts],
                    "excluded_from_case_level": [item["alert_id"] for item in company_alerts],
                },
            },
        )
        return ({
            "risk_level": risk_level,
            "rule_codes": codes,
            "alert_count": len(alert_ids),
            "case_alert_count": len(case_alerts),
            "company_alert_count": len(company_alerts),
            "governance_evaluations": governance,
            "rule_scores": governance,
        }, assessment)

    def run(self, ready_input: RiskReadyInput, *, event_sink: Callable[[RiskAgentEvent], None] | None = None) -> RiskToolLoopResult:
        events: list[RiskAgentEvent] = []
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "Assess risk and compliance for the validated Finance Assessment."},
        ]
        listed = False
        read_ids: set[str] = set()
        context_loaded = False
        non_action_retries = 0
        required_ids = representative_evidence_ids(ready_input.submission_blocks)
        budget = max(self.max_iterations, len(required_ids) + 5)
        for _ in range(budget):
            if context_loaded:
                available = [TOOLS_BY_NAME["run_risk_controls"]]
            elif listed and set(required_ids).issubset(read_ids):
                available = [TOOLS_BY_NAME["retrieve_risk_team_pack_context"]]
            elif listed:
                available = [TOOLS_BY_NAME["read_submission_evidence"]]
            else:
                available = [TOOLS_BY_NAME["list_submission_documents"]]
            next_tool = available[0]["function"]["name"]
            self._record(events, RiskAgentEvent(kind="fact", summary="Risk Agent is waiting for the next bounded model turn.", payload_ref="awaiting_model_turn", metadata={"next_tool": next_tool}), event_sink)
            response = None
            last_request_error: Exception | None = None
            public_message_id = f"MSG-RISK-{len(events) + 1:04d}"

            for request_attempt in range(2):
                try:
                    response = stream_public_turn(
                        self.client,
                        {
                            "model": self.model,
                            "messages": messages,
                            "tools": available,
                            "tool_choice": "auto",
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
                            RiskAgentEvent(
                                kind="fact",
                                summary=(
                                    "Risk provider did not return the bounded turn; "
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
                safe_message = safe_model_failure_message("Risk", failure)
                diagnostic = capture_diagnostic(
                    failure,
                    error_code=failure_code,
                    stage="risk",
                    operation=next_tool,
                    safe_message=safe_message,
                    case_id=ready_input.intake.case_id,
                    retryable=model_failure_retryable(failure),
                    attempt=2 if model_failure_retryable(failure) else 1,
                )
                self._record(
                    events,
                    RiskAgentEvent(
                        kind="blocked",
                        summary=safe_message,
                        payload_ref=diagnostic.error_id,
                        metadata={
                            "diagnostic": diagnostic.model_dump(mode="json"),
                        },
                    ),
                    event_sink,
                )
                return RiskToolLoopResult(events=events, blocked_reason="risk_model_request_failed")
            message = response
            calls = getattr(message, "tool_calls", None) or []
            if getattr(message, "content", None):
                public_update = public_model_work_update(
                    stage="risk",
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
                if non_action_retries < 1:
                    non_action_retries += 1
                    messages.append({
                        "role": "user",
                        "content": f"Bạn phải gọi đúng tool duy nhất đang được cấp ở phase này: {next_tool}. Không trả lời bằng văn bản.",
                    })
                    self._record(events, RiskAgentEvent(
                        kind="fact", summary="Risk Agent returned no action; harness requested the required bounded tool again.",
                        payload_ref="required_tool_retry", metadata={"next_tool": next_tool},
                    ), event_sink)
                    continue
                recovery_arguments = (
                    {"evidence_id": next(item for item in required_ids if item not in read_ids)}
                    if next_tool == "read_submission_evidence"
                    else {}
                )
                self._record(events, RiskAgentEvent(kind="fact", summary=f"Risk harness recovered two no-action turns and executed {next_tool}.", payload_ref="phase_recovery", metadata={"executed_tool": next_tool}), event_sink)
                calls = [SimpleNamespace(
                    id=f"risk-recovery-{len(events)}",
                    function=SimpleNamespace(name=next_tool, arguments=json.dumps(recovery_arguments)),
                )]
                # Recovery is a real harness-executed tool action. Mirror that
                # action in chat history before its tool result, otherwise the
                # next OpenAI request contains an orphan role=tool message.
                messages.append(self._history_message(SimpleNamespace(
                    role="assistant",
                    content=None,
                    tool_calls=calls,
                )))
            if len(calls) > 1:
                # Some OpenAI-compatible providers emit a batch even when
                # parallel_tool_calls=False. The protocol requires a result for
                # every call id, while this harness deliberately executes only
                # the first bounded business action.
                self._record(
                    events,
                    RiskAgentEvent(
                        kind="fact",
                        summary="Risk harness discarded extra tool calls from one provider turn.",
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
                            "error": "Only one tool call is permitted per Risk Agent turn.",
                        }),
                    })
            call = calls[0]
            name = call.function.name
            try:
                arguments = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                arguments = {}
            allowed_names = {tool["function"]["name"] for tool in available}
            if name not in allowed_names:
                self._record(events, RiskAgentEvent(kind="fact", summary=f"Risk harness recovered a stale tool request and executed {next_tool}.", payload_ref="phase_recovery", metadata={"requested_tool": name, "executed_tool": next_tool}), event_sink)
                name, arguments = next_tool, {}
                payload = None
                assessment = None
            self._record(events, RiskAgentEvent(kind="tool_call", summary=f"Risk Agent requested {name}.", payload_ref=name, metadata={"tool_name": name, **({"evidence_id": str(arguments["evidence_id"])} if arguments.get("evidence_id") else {})}), event_sink)
            if name == "list_submission_documents":
                payload, assessment = {"documents": document_inventory(ready_input.submission_blocks)}, None
                listed = True
            elif name == "read_submission_evidence":
                evidence_id = str(arguments.get("evidence_id") or "")
                payload = read_document_evidence(ready_input.submission_blocks, evidence_id)
                canonical_id = str((payload or {}).get("evidence_id") or "")
                if payload is None or canonical_id in read_ids:
                    next_evidence_id = next(item for item in required_ids if item not in read_ids)
                    self._record(events, RiskAgentEvent(kind="fact", summary=f"Risk harness recovered an invalid evidence request and read {next_evidence_id}.", payload_ref="phase_recovery", metadata={"requested_evidence_id": evidence_id, "executed_evidence_id": next_evidence_id}), event_sink)
                    payload = read_document_evidence(ready_input.submission_blocks, next_evidence_id)
                    canonical_id = next_evidence_id
                assessment = None
                read_ids.add(canonical_id)
            elif name == "retrieve_risk_team_pack_context":
                payload, assessment = {"risk_rules": ready_input.case_package.risk_rules, "alerts": ready_input.case_package.alerts, "finance_assessment": ready_input.finance_assessment.artifact_id, "evidence_refs": ready_input.team_pack_evidence_refs}, None
                context_loaded = True
            else:
                payload, assessment = self._risk_controls(ready_input)
            metadata = {"tool_name": name}
            if name == "read_submission_evidence" and "error" not in payload:
                metadata.update({"evidence_id": payload["evidence_id"], "evidence_ids": payload.get("evidence_ids") or [payload["evidence_id"]], "document_id": payload["document_id"], "document_label": payload["document_label"], "source_type": "submitted_document"})
            elif name == "retrieve_risk_team_pack_context" and "error" not in payload:
                metadata["team_pack_refs"] = ready_input.team_pack_evidence_refs
            elif name == "run_risk_controls" and "error" not in payload:
                metadata.update({"rule_codes": payload["rule_codes"], "alert_count": payload["alert_count"], "risk_level": payload["risk_level"], "rule_scores": payload["rule_scores"]})
            self._record(events, RiskAgentEvent(kind="tool_result", summary=f"{name} completed." if "error" not in payload else str(payload["error"]), payload_ref=name, metadata=metadata), event_sink)
            observation_refs = (
                [str(item) for item in payload.get("evidence_ids") or [payload["evidence_id"]]]
                if name == "read_submission_evidence" and payload.get("evidence_id")
                else list(ready_input.team_pack_evidence_refs)
                if name in {"retrieve_risk_team_pack_context", "run_risk_controls"}
                else list(ready_input.submission_evidence_ids)
            )
            observation = public_tool_observation(
                stage="risk",
                message_id=f"MSG-RISK-{len(events) + 1:04d}",
                action=name,
                evidence_refs=observation_refs,
                text={
                    "list_submission_documents": "Đã xác định phạm vi hồ sơ Risk được cấp quyền.",
                    "read_submission_evidence": "Bằng chứng rủi ro đã được đọc và đưa vào phạm vi kiểm tra.",
                    "retrieve_risk_team_pack_context": "Rule, cảnh báo và Finance Assessment đã được nạp để đối chiếu.",
                    "run_risk_controls": "Các kiểm soát deterministic đã xác nhận mức rủi ro và rule hit.",
                }.get(name, f"{name} đã hoàn tất trong phạm vi được cấp quyền."),
            )
            self._record_narration(events, event_sink, observation, terminal_category="observation")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(payload, ensure_ascii=False)})
            if assessment:
                self._record(events, RiskAgentEvent(kind="artifact", summary="Validated deterministic Risk Assessment created.", evidence_refs=assessment.evidence_refs, payload_ref=assessment.artifact_id, metadata={"artifact_id": assessment.artifact_id, "artifact_type": "risk_assessment"}), event_sink)
                self._record(events, RiskAgentEvent(kind="final", summary="Risk Agent completed the bounded tool loop.", payload_ref=assessment.artifact_id), event_sink)
                return RiskToolLoopResult(events=events, assessment=assessment)
        self._record(events, RiskAgentEvent(kind="blocked", summary="Risk Agent exceeded the tool-loop limit."), event_sink)
        return RiskToolLoopResult(events=events, blocked_reason="max_iterations_exceeded")
