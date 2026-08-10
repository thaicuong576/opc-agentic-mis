from __future__ import annotations

import json
import logging
import traceback
import uuid
from typing import Any

from pydantic import BaseModel, Field


_LOGGER = logging.getLogger("opc_mis.diagnostics")

_EXPECTED_BLOCKING_EVENTS = {
    "approval_triggered",
    "approval_pending",
    "evidence_gate_blocked",
    "finance_blocked",
    "risk_blocked",
    "decision_blocked",
    "readiness_blocked",
}

_INSPECTION_TARGETS = {
    "evidence_gate": "opc_mis.evidence_gate",
    "finance": "opc_mis.agents.finance",
    "risk": "opc_mis.agents.risk",
    "decision": "opc_mis.agents.decision",
    "approval": "opc_mis.approval_gate",
    "decision_card": "opc_mis.decision_reporting",
    "persistence": "opc_mis.persistence",
    "workflow": "opc_mis.graph",
}


class DiagnosticError(BaseModel):
    """Safe correlation data that may cross the operator/runtime boundary."""

    error_id: str
    error_code: str
    stage: str
    operation: str
    safe_message: str
    diagnostic_ref: str
    case_id: str | None = None
    revision_id: str | None = None
    run_id: str | None = None
    trace_id: str | None = None
    retryable: bool = False
    attempt: int | None = None

    def runtime_fields(self) -> dict[str, Any]:
        return {
            "error_id": self.error_id,
            "error_code": self.error_code,
            "diagnostic_ref": self.diagnostic_ref,
            "retryable": self.retryable,
            "attempt": self.attempt,
        }


class RunDiagnosis(BaseModel):
    run_id: str
    case_id: str | None = None
    revision_id: str | None = None
    trace_id: str | None = None
    run_status: str
    failed_stage: str | None = None
    first_causal_event: dict[str, Any] | None = None
    error_id: str | None = None
    error_code: str | None = None
    diagnostic_ref: str | None = None
    attempt: int | None = None
    last_successful_artifact: str | None = None
    provider_attempts: int = 0
    recoveries: list[str] = Field(default_factory=list)
    recommended_inspection: str | None = None


def capture_diagnostic(
    error: BaseException,
    *,
    error_code: str,
    stage: str,
    operation: str,
    safe_message: str,
    case_id: str | None = None,
    revision_id: str | None = None,
    run_id: str | None = None,
    trace_id: str | None = None,
    retryable: bool = False,
    attempt: int | None = None,
) -> DiagnosticError:
    """Record a server-only stack and return a safe correlation envelope.

    The exception message is intentionally excluded because provider and parser
    errors can contain response bodies or submitted business data.
    """

    if run_id is None or trace_id is None:
        try:
            from opc_mis.runtime_events import current_runtime_emitter

            emitter = current_runtime_emitter()
        except ImportError:
            emitter = None
        if emitter is not None:
            run_id = run_id or emitter.run_id
            trace_id = trace_id or emitter.trace_id

    error_id = f"ERR-{uuid.uuid4().hex[:12].upper()}"
    diagnostic = DiagnosticError(
        error_id=error_id,
        error_code=error_code,
        stage=stage,
        operation=operation,
        safe_message=safe_message,
        diagnostic_ref=f"server-log:{error_id}",
        case_id=case_id,
        revision_id=revision_id,
        run_id=run_id,
        trace_id=trace_id,
        retryable=retryable,
        attempt=attempt,
    )
    server_record = {
        **diagnostic.model_dump(mode="json"),
        "exception_type": type(error).__name__,
        "stack": [
            f"{frame.filename}:{frame.lineno} in {frame.name}"
            for frame in traceback.extract_tb(error.__traceback__)
        ],
    }
    _LOGGER.error(
        "OPC_DIAGNOSTIC %s",
        json.dumps(server_record, ensure_ascii=False, separators=(",", ":")),
    )
    return diagnostic


def _is_causal_failure(event: dict[str, Any]) -> bool:
    event_type = str(event.get("event_type") or "")
    status = str(event.get("status") or "")
    if event.get("error_id") or event.get("error_code"):
        return True
    if event_type in _EXPECTED_BLOCKING_EVENTS:
        return False
    if event_type in {"terminal_error", "workflow_failed", "revision_workflow_failed"}:
        return True
    return status in {"failed", "error"}


def _last_artifact_before(
    events: list[dict[str, Any]],
    failure_sequence: int | None,
) -> str | None:
    candidates: list[str] = []
    for event in events:
        sequence = int(event.get("sequence_no") or 0)
        if failure_sequence is not None and sequence >= failure_sequence:
            break
        if event.get("event_type") == "artifact_created" and event.get("output_reference"):
            candidates.append(str(event["output_reference"]))
            continue
        output_reference = str(event.get("output_reference") or "")
        if any(token in output_reference for token in ("Assessment", "Draft", "Artifact")):
            candidates.append(output_reference)
    return candidates[-1] if candidates else None


def diagnose_persisted_run(store: Any, run_id: str) -> RunDiagnosis:
    run = store.get_run(run_id)
    if run is None:
        raise KeyError(f"Run not found: {run_id}")
    events = sorted(
        store.events_for_run(run_id),
        key=lambda item: int(item.get("sequence_no") or 0),
    )
    first_failure = next((event for event in events if _is_causal_failure(event)), None)
    failure_sequence = (
        int(first_failure.get("sequence_no") or 0)
        if first_failure is not None
        else None
    )
    api_calls = (
        list(store.api_calls_for_run(run_id))
        if hasattr(store, "api_calls_for_run")
        else []
    )
    recoveries = [
        str(event.get("message_id") or event.get("summary") or event.get("event_type"))
        for event in events
        if any(
            marker in str(event.get("message_id") or "")
            for marker in (
                "provider_retry",
                "required_tool_retry",
                "phase_recovery",
                "extra_tool_calls_discarded",
            )
        )
    ]
    failed_stage = str(first_failure.get("stage")) if first_failure else None
    return RunDiagnosis(
        run_id=run_id,
        case_id=run.get("case_id"),
        revision_id=run.get("revision_id"),
        trace_id=run.get("trace_id"),
        run_status=str(run.get("run_status") or "unknown"),
        failed_stage=failed_stage,
        first_causal_event=first_failure,
        error_id=first_failure.get("error_id") if first_failure else None,
        error_code=first_failure.get("error_code") if first_failure else None,
        diagnostic_ref=first_failure.get("diagnostic_ref") if first_failure else None,
        attempt=first_failure.get("attempt") if first_failure else None,
        last_successful_artifact=_last_artifact_before(events, failure_sequence),
        provider_attempts=len(api_calls),
        recoveries=recoveries,
        recommended_inspection=_INSPECTION_TARGETS.get(failed_stage) if failed_stage else None,
    )


def render_run_diagnosis(diagnosis: RunDiagnosis) -> str:
    event = diagnosis.first_causal_event or {}
    lines = [
        f"Run: {diagnosis.run_id}",
        f"Case: {diagnosis.case_id or 'unknown'}",
        f"Revision: {diagnosis.revision_id or 'baseline/unknown'}",
        f"Trace: {diagnosis.trace_id or 'unknown'}",
        f"Status: {diagnosis.run_status}",
    ]
    if diagnosis.first_causal_event is None:
        lines.append("First causal event: none (no technical failure detected)")
    else:
        lines.extend(
            [
                f"Failed stage: {diagnosis.failed_stage}",
                (
                    "First causal event: "
                    f"{event.get('event_type')} (#{event.get('sequence_no')})"
                ),
                f"Error: {diagnosis.error_code or 'unclassified'}",
                f"Diagnostic: {diagnosis.diagnostic_ref or 'not recorded'}",
                f"Attempt: {diagnosis.attempt or 'unknown'}",
            ]
        )
    lines.extend(
        [
            f"Last successful artifact: {diagnosis.last_successful_artifact or 'none'}",
            f"Provider calls: {diagnosis.provider_attempts}",
            f"Recoveries: {len(diagnosis.recoveries)}",
            f"Inspect: {diagnosis.recommended_inspection or 'no failure-specific module'}",
        ]
    )
    return "\n".join(lines)
