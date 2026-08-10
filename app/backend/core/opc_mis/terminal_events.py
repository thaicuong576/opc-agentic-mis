"""Safe operator-visible narration contracts for the Agent Workflow terminal."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from opc_mis.masking import sanitize_display_text


TerminalStage = Literal[
    "evidence_gate",
    "finance",
    "risk",
    "decision",
    "approval",
    "system",
]
ReasoningKind = Literal[
    "plan",
    "observation",
    "hypothesis",
    "conclusion",
    "limitation",
]
TerminalCategory = Literal[
    "system",
    "reasoning",
    "observation",
    "hypothesis",
    "tool",
    "result",
    "agent",
    "artifact",
    "handoff",
    "caution",
    "error",
]


class PublicReasoningMessage(BaseModel):
    """A bounded public narration message, never a provider scratchpad."""

    model_config = ConfigDict(extra="forbid")

    message_id: str = Field(min_length=1, max_length=120)
    stage: TerminalStage
    kind: ReasoningKind
    text: str = Field(min_length=1, max_length=900)
    why_it_matters: str | None = Field(default=None, max_length=500)
    evidence_refs: list[str] = Field(default_factory=list)
    next_action: str | None = Field(default=None, max_length=120)
    confidence: Literal["low", "medium", "high"] = "medium"
    visibility: Literal["operator"] = "operator"

    @field_validator("message_id", "text", "why_it_matters", "next_action")
    @classmethod
    def sanitize_public_text(cls, value: str | None) -> str | None:
        return sanitize_display_text(value) if value is not None else None

    @field_validator("evidence_refs")
    @classmethod
    def normalize_evidence_refs(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(sanitize_display_text(item) for item in value if item))

    @model_validator(mode="after")
    def require_grounded_interpretation(self) -> "PublicReasoningMessage":
        if self.kind in {"observation", "conclusion"} and not self.evidence_refs:
            raise ValueError(f"{self.kind} requires evidence_refs")
        return self


class TerminalEventPayload(BaseModel):
    """Whitelisted terminal projection embedded in a canonical RuntimeEvent."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    terminal_category: TerminalCategory
    terminal_kind: ReasoningKind | None = None
    terminal_delta: str | None = None
    terminal_text: str | None = None
    why_it_matters: str | None = None
    next_action: str | None = None
    confidence: Literal["low", "medium", "high"] | None = None
    transient: bool = False


def build_terminal_runtime_fields(
    message: PublicReasoningMessage,
    event_type: Literal[
        "terminal_message_started",
        "terminal_message_delta",
        "terminal_message_completed",
    ],
    *,
    delta: str | None = None,
) -> dict[str, object]:
    """Build only terminal fields allowed to cross the runtime boundary."""

    category_by_kind: dict[ReasoningKind, TerminalCategory] = {
        "plan": "reasoning",
        "observation": "observation",
        "hypothesis": "hypothesis",
        "conclusion": "reasoning",
        "limitation": "caution",
    }
    is_delta = event_type == "terminal_message_delta"
    return TerminalEventPayload(
        message_id=message.message_id,
        terminal_category=category_by_kind[message.kind],
        terminal_kind=message.kind,
        terminal_delta=sanitize_display_text(delta) if is_delta and delta else None,
        terminal_text=message.text if event_type == "terminal_message_completed" else None,
        why_it_matters=message.why_it_matters,
        next_action=message.next_action,
        confidence=message.confidence,
        transient=is_delta,
    ).model_dump(mode="json")


_ACTION_NARRATION = {
    "list_submission_documents": "Tôi sẽ kiểm kê hồ sơ được cấp quyền trước khi đọc và đối chiếu.",
    "read_submission_evidence": "Tôi cần đọc bằng chứng tiếp theo để không bỏ sót dữ kiện bắt buộc.",
    "retrieve_finance_team_pack_context": "Tôi sẽ đối chiếu hồ sơ với các driver tài chính được cấp quyền trong Team Pack.",
    "run_project_cashflow": "Dữ kiện đầu vào đã đủ để kiểm tra khoảng thiếu hụt vốn bằng calculator.",
    "produce_finance_assessment": "Kết quả tính toán đã sẵn sàng; tôi sẽ tạo Finance Assessment có trích dẫn.",
    "retrieve_risk_team_pack_context": "Tôi sẽ đối chiếu Finance Assessment với rule và cảnh báo được cấp quyền.",
    "run_risk_controls": "Ngữ cảnh rủi ro đã đủ để chạy các kiểm soát deterministic.",
    "retrieve_decision_context": "Tôi sẽ đọc các handoff và tiêu chí đối tác trước khi tổng hợp quyết định.",
    "run_decision_controls": "Finance và Risk handoff đã đủ để tạo Decision Draft deterministic.",
}


def public_action_plan(
    *,
    stage: TerminalStage,
    message_id: str,
    next_action: str,
) -> PublicReasoningMessage:
    """Narrate why the harness permits the next bounded action."""

    return PublicReasoningMessage(
        message_id=message_id,
        stage=stage,
        kind="plan",
        text=_ACTION_NARRATION.get(
            next_action,
            "Tôi sẽ thực hiện bước kiểm tra tiếp theo trong phạm vi được cấp quyền.",
        ),
        next_action=next_action,
        confidence="high",
    )


def public_tool_observation(
    *,
    stage: TerminalStage,
    message_id: str,
    action: str,
    evidence_refs: list[str],
    text: str,
) -> PublicReasoningMessage:
    """Create an evidence-bound observation after a successful tool result."""

    return PublicReasoningMessage(
        message_id=message_id,
        stage=stage,
        kind="observation",
        text=text,
        evidence_refs=evidence_refs,
        next_action=None,
        confidence="high",
    )


def public_model_work_update(
    *,
    stage: TerminalStage,
    message_id: str,
    text: str,
    next_action: str | None,
) -> PublicReasoningMessage | None:
    """Validate a model-authored, operator-safe work update for the terminal."""

    cleaned = sanitize_display_text(text).strip()
    if not cleaned:
        return None
    if len(cleaned) > 900:
        cleaned = f"{cleaned[:897].rstrip()}..."
    return PublicReasoningMessage(
        message_id=message_id,
        stage=stage,
        kind="plan",
        text=cleaned,
        next_action=next_action,
        confidence="medium",
    )
