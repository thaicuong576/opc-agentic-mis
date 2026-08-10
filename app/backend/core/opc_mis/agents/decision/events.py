from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

DecisionEventKind = Literal[
    "fact", "tool_call", "tool_result", "artifact", "blocked", "final",
    "narration", "narration_delta",
]


class DecisionAgentEvent(BaseModel):
    kind: DecisionEventKind
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    payload_ref: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    occurred_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
