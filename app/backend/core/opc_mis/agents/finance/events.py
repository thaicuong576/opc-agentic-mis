"""Observable business events emitted by the bounded Finance run."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


FinanceEventKind = Literal[
    "read", "fact", "tool", "finding", "artifact", "handoff", "blocked",
    "tool_call", "tool_result", "final",
    "narration", "narration_delta",
]


class FinanceAgentEvent(BaseModel):
    kind: FinanceEventKind
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    payload_ref: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    occurred_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
