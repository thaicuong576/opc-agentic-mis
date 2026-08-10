from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Iterator

from pydantic import BaseModel, Field


def timestamp_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def new_trace_id() -> str:
    return f"TRACE-{uuid.uuid4().hex.upper()}"


def new_span_id() -> str:
    return f"SPAN-{uuid.uuid4().hex[:16].upper()}"


class APICallRecord(BaseModel):
    call_id: str
    trace_id: str
    provider: str
    tool_or_endpoint: str
    purpose: str
    input_reference: str
    output_reference: str
    status: str
    timestamp: str
    model: str | None = None
    model_route: str | None = None
    reasoning_tier: str | None = None
    estimated_complexity: str | None = None
    estimated_risk_level: str | None = None
    duration_ms: int | None = None
    token_usage: dict[str, int] = Field(default_factory=dict)
    masked_fields: list[str] = Field(default_factory=list)


class TraceRecorder:
    def __init__(self, trace_id: str | None = None) -> None:
        self.trace_id = trace_id or new_trace_id()
        self.api_calls: list[APICallRecord] = []

    def record_api_call(
        self,
        *,
        provider: str,
        tool_or_endpoint: str,
        purpose: str,
        input_reference: str,
        output_reference: str,
        status: str,
        model: str | None = None,
        model_route: str | None = None,
        reasoning_tier: str | None = None,
        estimated_complexity: str | None = None,
        estimated_risk_level: str | None = None,
        duration_ms: int | None = None,
        token_usage: dict[str, int] | None = None,
        masked_fields: list[str] | None = None,
        timestamp: str | None = None,
    ) -> APICallRecord:
        record = APICallRecord(
            call_id=f"CALL-{uuid.uuid4().hex[:16].upper()}",
            trace_id=self.trace_id,
            provider=provider,
            tool_or_endpoint=tool_or_endpoint,
            purpose=purpose,
            input_reference=input_reference,
            output_reference=output_reference,
            status=status,
            timestamp=timestamp or timestamp_now(),
            model=model,
            model_route=model_route,
            reasoning_tier=reasoning_tier,
            estimated_complexity=estimated_complexity,
            estimated_risk_level=estimated_risk_level,
            duration_ms=duration_ms,
            token_usage=token_usage or {},
            masked_fields=masked_fields or [],
        )
        self.api_calls.append(record)
        return record

    def route_metadata(self) -> dict[str, Any]:
        routes = [
            {
                "provider": call.provider,
                "model": call.model,
                "model_route": call.model_route,
                "reasoning_tier": call.reasoning_tier,
                "estimated_complexity": call.estimated_complexity,
                "estimated_risk_level": call.estimated_risk_level,
                "purpose": call.purpose,
            }
            for call in self.api_calls
        ]
        return {"routes": routes}


_ACTIVE_TRACE: ContextVar[TraceRecorder | None] = ContextVar(
    "opc_mis_active_trace",
    default=None,
)


def current_trace() -> TraceRecorder | None:
    return _ACTIVE_TRACE.get()


@contextmanager
def trace_context(recorder: TraceRecorder) -> Iterator[TraceRecorder]:
    token = _ACTIVE_TRACE.set(recorder)
    try:
        yield recorder
    finally:
        _ACTIVE_TRACE.reset(token)


class RuntimeLogExport(BaseModel):
    run_meta: dict[str, Any]
    trace: list[dict[str, Any]] = Field(default_factory=list)
    api_calls: list[dict[str, Any]] = Field(default_factory=list)
    # Submission exports describe redactions by safe metadata only.  Values,
    # safe document content and the internal token mapping never belong here.
    masked_fields: list[dict[str, str]] = Field(default_factory=list)
    masking_summary: dict[str, Any]
