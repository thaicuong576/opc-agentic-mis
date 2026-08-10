"""Bounded Decision Agent conversation for Founder-requested case revisions."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from opc_mis.agents.public_stream import stream_public_turn
from opc_mis.case_revisions import FactChange, ImpactPlan, route_impact
from opc_mis.crisis_registry import SPECS_BY_FIELD
from opc_mis.fact_deltas import (
    facts_for_revision_input,
    normalize_fact_value,
    revision_field_rules,
)
from opc_mis.llm_provider import build_client, load_provider_config


class RevisionInterpretation(BaseModel):
    status: Literal["clarification_required", "ready"]
    agent_message: str = Field(min_length=1)
    public_narration: str = ""
    summary: str | None = None
    changes: list[FactChange] = Field(default_factory=list)
    impact_plan: ImpactPlan | None = None


_RULES = revision_field_rules()
_FIELDS = sorted(_RULES)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "ask_revision_clarification",
            "description": (
                "Ask one concise clarification when the requested field or new "
                "value cannot be established from the Founder message."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "minLength": 5},
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_revision_changes",
            "description": (
                "Return only explicit Founder-requested changes. Never infer a "
                "missing value and never repeat one field."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "minLength": 5},
                    "confirmation_question": {"type": "string", "minLength": 5},
                    "changes": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string", "enum": _FIELDS},
                                "after": {},
                            },
                            "required": ["field", "after"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": [
                    "summary",
                    "confirmation_question",
                    "changes",
                ],
                "additionalProperties": False,
            },
        },
    },
]

SYSTEM_PROMPT = """You are the bounded Decision & Partner Agent helping a Founder revise
an already evaluated case. Use exactly one supplied tool. Interpret only changes explicitly
stated by the Founder. If a field, direction, unit, or new value is ambiguous, ask one short
Vietnamese clarification question. Never invent a value. Never expose private chain-of-thought,
technical IDs, raw dossier text, or unrelated facts. Ordinary assistant content may contain
one short Vietnamese public work update; it is visible in the Agent Workflow terminal.

Every turn includes case_context. Treat it as the authoritative, read-only memory for this
conversation: it identifies the active business request, current revision, prior confirmed
changes, and the latest decision summary. Do not claim that you lack case context when a fact
is present there. Do not reinterpret, alter, or reveal identifiers from case_context; use it
only to resolve references such as “that payment”, “the previous change”, or “the current
recommendation".

Use case_context.case_scope to decide whether the requested crisis belongs to this
case. If it explicitly concerns another customer or contract, or has no stated
link to an authorized dependency, use ask_revision_clarification to explain why
the system must not rerun: a crisis card is not evidence by itself. If it concerns
any authorized dependency of this case (including linked cashflow, orders/invoices,
risk rules, or financing conditions), interpret the relevant executable change and
let the deterministic impact plan route the rerun. Do not reject a case merely
because the affected data is not in the customer/contract row itself.

For a request that moves an already scheduled payment from one explicit month to a later explicit
month, use payment_delay_days and calculate the elapsed calendar days. Do not use
payment_due_date unless current_allowed_facts contains its existing due date. A missing
payment_due_date must be clarified rather than treated as an empty baseline. You may only
propose a field listed in executable_fields. A field absent from that list has no verified
baseline or no deterministic business transform, so ask a clarification instead of guessing."""


def _normalize_after(value: Any, unit: str) -> Any:
    try:
        return normalize_fact_value(value, unit)
    except ValueError:
        return value


_MONTH_TOKEN = re.compile(
    r"(?<!\d)(?:(?P<month>0?[1-9]|1[0-2])[/-](?P<year>20\d{2})|"
    r"(?P<iso_year>20\d{2})-(?P<iso_month>0?[1-9]|1[0-2]))(?!\d)"
)


def _explicit_months(message: str) -> list[date]:
    """Return month anchors explicitly stated by the Founder, in message order."""

    anchors: list[date] = []
    for match in _MONTH_TOKEN.finditer(message):
        year = int(match.group("year") or match.group("iso_year"))
        month = int(match.group("month") or match.group("iso_month"))
        anchor = date(year, month, 1)
        if not anchors or anchors[-1] != anchor:
            anchors.append(anchor)
    return anchors


def _payment_scope_from_message(message: str) -> str | None:
    """Return a confirmed monthly receipt scope, or explicit contract-wide scope."""

    normalized = message.casefold()
    if any(
        phrase in normalized
        for phrase in (
            "toàn bộ khoản thanh toán",
            "tất cả khoản thanh toán",
            "toàn bộ lịch thu",
            "toàn bộ lịch thanh toán",
        )
    ):
        return "all"
    anchors = _explicit_months(message)
    if len(anchors) >= 2:
        return anchors[0].strftime("%Y-%m")
    return None


def _derive_explicit_payment_delay(
    *,
    message: str,
    facts: dict[str, Any],
    source_refs: list[str],
) -> FactChange | None:
    """Translate an explicit month-to-month payment move into the stable delta.

    This is only a normalization of dates the Founder stated in the same
    message; it does not fabricate a missing payment due-date from the dossier.
    """

    anchors = _explicit_months(message)
    if len(anchors) < 2:
        return None
    before, after = anchors[0], anchors[-1]
    delay_days = (after - before).days
    if delay_days <= 0:
        return None
    scope = _payment_scope_from_message(message)
    if scope is None:
        return None
    return FactChange(
        change_type="payment_change",
        field="payment_delay_days",
        before=_normalize_after(facts.get("payment_delay_days", 0), "days"),
        after=delay_days,
        unit="days",
        source_refs=[*source_refs, f"FOUNDER-CONFIRMED:payment_scope:{scope}"],
    )


class DecisionRevisionInterpreter:
    """One bounded model turn that produces a validated change candidate."""

    def __init__(self, *, client=None, model: str | None = None) -> None:
        config = load_provider_config()
        self.client = client or build_client(config)
        self.model = model or config.model

    def interpret(
        self,
        *,
        message: str,
        current_facts: dict[str, Any],
        prior_messages: list[dict[str, Any]],
        current_decision_summary: dict[str, Any] | None = None,
        case_context: dict[str, Any] | None = None,
    ) -> RevisionInterpretation:
        facts = facts_for_revision_input(current_facts)
        safe_context = {
            field: facts.get(field)
            for field in _FIELDS
            if field in facts
        }
        executable_fields = {
            field: {
                "change_type": _RULES[field][0],
                "unit": _RULES[field][1],
                "baseline": safe_context.get(field),
            }
            for field in _FIELDS
            if (
                not SPECS_BY_FIELD[field].requires_baseline
                or safe_context.get(field) is not None
            )
        }
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *[
                {
                    "role": (
                        "assistant"
                        if item.get("role") == "decision_agent"
                        else "user"
                    ),
                    "content": str(item.get("content") or ""),
                }
                for item in prior_messages[-8:]
                if item.get("role") in {"founder", "decision_agent"}
            ],
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "founder_message": message,
                        "case_context": case_context or {},
                        "current_allowed_facts": safe_context,
                        "current_decision_summary": current_decision_summary or {},
                        "allowed_fields": {
                            field: {
                                "change_type": _RULES[field][0],
                                "unit": _RULES[field][1],
                            }
                            for field in _FIELDS
                        },
                        "executable_fields": executable_fields,
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        turn = stream_public_turn(
            self.client,
            {
                "model": self.model,
                "messages": messages,
                "tools": TOOLS,
                "tool_choice": "required",
                "parallel_tool_calls": False,
            },
        )
        calls = turn.tool_calls
        if len(calls) != 1:
            return RevisionInterpretation(
                status="clarification_required",
                agent_message=(
                    "Tôi chưa xác định được thay đổi đủ rõ. Founder vui lòng "
                    "nêu dữ kiện và giá trị mới cần áp dụng."
                ),
                public_narration=turn.content or "",
            )
        call = calls[0]
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            arguments = {}
        if call.function.name == "ask_revision_clarification":
            question = str(arguments.get("question") or "").strip()
            return RevisionInterpretation(
                status="clarification_required",
                agent_message=question
                or "Founder vui lòng làm rõ dữ kiện và giá trị mới.",
                public_narration=turn.content or "",
            )
        if call.function.name != "propose_revision_changes":
            return RevisionInterpretation(
                status="clarification_required",
                agent_message="Action của Decision Agent không hợp lệ; vui lòng mô tả lại yêu cầu.",
                public_narration=turn.content or "",
            )

        changes: list[FactChange] = []
        seen: set[str] = set()
        try:
            for raw in arguments.get("changes") or []:
                field = str(raw.get("field") or "")
                if field not in _RULES or field in seen:
                    raise ValueError("unknown or duplicate field")
                seen.add(field)
                change_type, unit = _RULES[field]
                before = facts.get(field)
                if field == "payment_due_date" and before is None:
                    derived = _derive_explicit_payment_delay(
                        message=message,
                        facts=facts,
                        source_refs=["FOUNDER-CONFIRMED:payment_delay_days"],
                    )
                    if derived is None:
                        return RevisionInterpretation(
                            status="clarification_required",
                            agent_message=(
                                "Tôi chưa có ngày thanh toán gốc để đối chiếu. "
                                "Founder vui lòng nêu rõ ngày cũ và ngày mới, hoặc "
                                "số ngày chậm thanh toán."
                            ),
                            public_narration=turn.content or "",
                        )
                    changes.append(derived)
                    continue
                if field not in executable_fields:
                    return RevisionInterpretation(
                        status="clarification_required",
                        agent_message=(
                            "Dữ kiện gốc của mục này chưa đủ để đánh giá lại an toàn. "
                            "Founder vui lòng bổ sung giá trị hiện tại hoặc chọn một dữ kiện đã có cơ sở."
                        ),
                        public_narration=turn.content or "",
                    )
                after = normalize_fact_value(raw.get("after"), unit)
                payment_scope = None
                if field in {"payment_delay_days", "payment_due_date", "payment_percentage"}:
                    payment_scope = _payment_scope_from_message(message)
                    if payment_scope is None:
                        return RevisionInterpretation(
                            status="clarification_required",
                            agent_message=(
                                "Founder vui lòng nêu rõ khoản thu hoặc mốc thanh toán bị ảnh hưởng "
                                "(ví dụ: tháng 09/2026 dời sang tháng 10/2026), hoặc xác nhận áp dụng "
                                "cho toàn bộ lịch thu."
                            ),
                            public_narration=turn.content or "",
                        )
                changes.append(
                    FactChange(
                        change_type=change_type,
                        field=field,
                        before=before,
                        after=after,
                        unit=unit,
                        source_refs=[
                            f"FOUNDER-CONFIRMED:{field}",
                            *(
                                [f"FOUNDER-CONFIRMED:payment_scope:{payment_scope}"]
                                if payment_scope
                                else ["FOUNDER-CONFIRMED:payment_scope:all"]
                                if field == "payment_terms"
                                else []
                            ),
                        ],
                    )
                )
        except (TypeError, ValueError):
            return RevisionInterpretation(
                status="clarification_required",
                agent_message=(
                    "Yêu cầu có dữ kiện không hợp lệ, bị lặp hoặc chưa có "
                    "giá trị mới rõ ràng. Founder vui lòng xác nhận lại."
                ),
                public_narration=turn.content or "",
            )
        if not changes:
            return RevisionInterpretation(
                status="clarification_required",
                agent_message="Founder vui lòng nêu ít nhất một dữ kiện cần thay đổi.",
                public_narration=turn.content or "",
            )
        return RevisionInterpretation(
            status="ready",
            agent_message=str(arguments.get("confirmation_question") or "Xác nhận các thay đổi này?"),
            public_narration=turn.content or "",
            summary=str(arguments.get("summary") or "").strip() or None,
            changes=changes,
            impact_plan=route_impact(changes),
        )
