from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from threading import RLock
from typing import Any, Callable, Iterator

from pydantic import BaseModel, Field

from opc_mis.runtime_trace import new_span_id, timestamp_now
from opc_mis.masking import sanitize_display_text


class RuntimeEvent(BaseModel):
    run_id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    sequence_no: int
    timestamp: str
    event_type: str
    stage: str
    node_name: str
    label: str
    status: str
    summary: str
    input_reference: str | None = None
    output_reference: str | None = None
    provider: str | None = None
    model: str | None = None
    model_route: str | None = None
    openai_used: bool = False
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    masked_fields: list[str] = Field(default_factory=list)
    # Present only for an actual persisted Founder action; never synthesized at
    # run start or for an approval gate that is merely pending.
    human_approval_id: str | None = None
    # A stable Decision Card reference is emitted only once a Founder has
    # actually acted.  It is a version identifier, never a card payload.
    decision_card_version: str | None = None
    semantic_activity: dict[str, Any] | None = None
    message_id: str | None = None
    terminal_category: str | None = None
    terminal_kind: str | None = None
    terminal_delta: str | None = None
    terminal_text: str | None = None
    why_it_matters: str | None = None
    next_action: str | None = None
    confidence: str | None = None
    error_id: str | None = None
    error_code: str | None = None
    diagnostic_ref: str | None = None
    retryable: bool | None = None
    attempt: int | None = None
    transient: bool = False


_SEMANTIC_ACTIVITY_FIELDS = {
    "version",
    "activity_id",
    "parent_activity_id",
    "phase",
    "status",
    "title",
    "summary",
    "progress",
    "evidence_refs",
    "result",
}


class RuntimeEventEmitter:
    def __init__(
        self,
        *,
        run_id: str,
        trace_id: str,
        store: Any | None = None,
        sink: Callable[[RuntimeEvent], None] | None = None,
    ) -> None:
        self.run_id = run_id
        self.trace_id = trace_id
        self.store = store
        self.sink = sink
        self.events: list[RuntimeEvent] = []
        existing = store.events_for_run(run_id) if store is not None and hasattr(store, "events_for_run") else []
        self._sequence = max((item.get("sequence_no", 0) for item in existing), default=0)
        self._parent_span_id: str | None = existing[-1].get("span_id") if existing else None
        self._lock = RLock()

    def emit(
        self,
        event_type: str,
        *,
        stage: str,
        node_name: str | None = None,
        status: str,
        summary: str,
        label: str | None = None,
        input_reference: str | None = None,
        output_reference: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        model_route: str | None = None,
        openai_used: bool = False,
        tool_calls: list[dict[str, Any]] | None = None,
        evidence_refs: list[str] | None = None,
        masked_fields: list[str] | None = None,
        human_approval_id: str | None = None,
        decision_card_version: str | None = None,
        semantic_activity: dict[str, Any] | None = None,
        message_id: str | None = None,
        terminal_category: str | None = None,
        terminal_kind: str | None = None,
        terminal_delta: str | None = None,
        terminal_text: str | None = None,
        why_it_matters: str | None = None,
        next_action: str | None = None,
        confidence: str | None = None,
        error_id: str | None = None,
        error_code: str | None = None,
        diagnostic_ref: str | None = None,
        retryable: bool | None = None,
        attempt: int | None = None,
        transient: bool = False,
    ) -> RuntimeEvent:
        with self._lock:
            self._sequence += 1
            runtime_event = RuntimeEvent(
                run_id=self.run_id,
                trace_id=self.trace_id,
                span_id=new_span_id(),
                parent_span_id=self._parent_span_id,
                sequence_no=self._sequence,
                timestamp=timestamp_now(),
                event_type=event_type,
                stage=stage,
                node_name=node_name or stage,
                label=label or event_type.replace("_", " ").title(),
                status=status,
                summary=sanitize_display_text(summary),
                input_reference=input_reference,
                output_reference=output_reference,
                provider=provider,
                model=model,
                model_route=model_route,
                openai_used=openai_used,
                tool_calls=tool_calls or [],
                evidence_refs=list(dict.fromkeys(evidence_refs or [])),
                masked_fields=list(dict.fromkeys(masked_fields or [])),
                human_approval_id=human_approval_id,
                decision_card_version=decision_card_version,
                semantic_activity={
                    key: value
                    for key, value in (semantic_activity or {}).items()
                    if key in _SEMANTIC_ACTIVITY_FIELDS
                } or None,
                message_id=sanitize_display_text(message_id) if message_id else None,
                terminal_category=sanitize_display_text(terminal_category) if terminal_category else None,
                terminal_kind=sanitize_display_text(terminal_kind) if terminal_kind else None,
                terminal_delta=sanitize_display_text(terminal_delta) if terminal_delta else None,
                terminal_text=sanitize_display_text(terminal_text) if terminal_text else None,
                why_it_matters=sanitize_display_text(why_it_matters) if why_it_matters else None,
                next_action=sanitize_display_text(next_action) if next_action else None,
                confidence=sanitize_display_text(confidence) if confidence else None,
                error_id=sanitize_display_text(error_id) if error_id else None,
                error_code=sanitize_display_text(error_code) if error_code else None,
                diagnostic_ref=(
                    sanitize_display_text(diagnostic_ref)
                    if diagnostic_ref
                    else None
                ),
                retryable=retryable,
                attempt=attempt,
                transient=transient,
            )
            self._parent_span_id = runtime_event.span_id
            self.events.append(runtime_event)
            if (
                self.store is not None
                and hasattr(self.store, "append_event")
                and not runtime_event.transient
            ):
                try:
                    self.store.append_event(
                        self.run_id,
                        runtime_event.model_dump(mode="json"),
                    )
                except Exception as error:
                    from opc_mis.diagnostics import capture_diagnostic

                    diagnostic = capture_diagnostic(
                        error,
                        error_code="RUNTIME_EVENT_PERSISTENCE_FAILED",
                        stage="persistence",
                        operation="append_runtime_event",
                        safe_message="Runtime event could not be persisted.",
                        run_id=self.run_id,
                        trace_id=self.trace_id,
                    )
                    if self.sink is not None:
                        self.sink(runtime_event.model_copy(update={
                            "event_type": "terminal_error",
                            "stage": "persistence",
                            "node_name": "persistence",
                            "label": "Runtime Event Persistence Failed",
                            "status": "failed",
                            "summary": diagnostic.safe_message,
                            **diagnostic.runtime_fields(),
                            "transient": True,
                        }))
                    raise
            if self.sink is not None:
                self.sink(runtime_event)
            return runtime_event


_ACTIVE_RUNTIME_EMITTER: ContextVar[RuntimeEventEmitter | None] = ContextVar(
    "opc_mis_runtime_event_emitter",
    default=None,
)


def current_runtime_emitter() -> RuntimeEventEmitter | None:
    return _ACTIVE_RUNTIME_EMITTER.get()


@contextmanager
def runtime_event_context(emitter: RuntimeEventEmitter) -> Iterator[RuntimeEventEmitter]:
    token = _ACTIVE_RUNTIME_EMITTER.set(emitter)
    try:
        yield emitter
    finally:
        _ACTIVE_RUNTIME_EMITTER.reset(token)
