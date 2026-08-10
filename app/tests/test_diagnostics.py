import json
import logging

import pytest

from opc_mis.diagnostics import (
    DiagnosticError,
    capture_diagnostic,
    diagnose_persisted_run,
    render_run_diagnosis,
)
from opc_mis.runtime_events import RuntimeEventEmitter


def _raise_provider_error() -> None:
    raise RuntimeError("SECRET provider response must not enter diagnostics")


def test_capture_diagnostic_logs_stack_without_exception_message(caplog) -> None:
    caplog.set_level(logging.ERROR, logger="opc_mis.diagnostics")

    try:
        _raise_provider_error()
    except RuntimeError as error:
        diagnostic = capture_diagnostic(
            error,
            error_code="PROVIDER_REQUEST_FAILED",
            stage="finance",
            operation="create_finance_assessment",
            safe_message="Finance provider could not complete the bounded assessment.",
            case_id="CASE-001",
            retryable=False,
            attempt=2,
        )

    assert isinstance(diagnostic, DiagnosticError)
    assert diagnostic.error_id.startswith("ERR-")
    assert diagnostic.diagnostic_ref == f"server-log:{diagnostic.error_id}"
    assert diagnostic.model_dump() == {
        "error_id": diagnostic.error_id,
        "error_code": "PROVIDER_REQUEST_FAILED",
        "stage": "finance",
        "operation": "create_finance_assessment",
        "safe_message": "Finance provider could not complete the bounded assessment.",
        "diagnostic_ref": f"server-log:{diagnostic.error_id}",
        "case_id": "CASE-001",
        "revision_id": None,
        "run_id": None,
        "trace_id": None,
        "retryable": False,
        "attempt": 2,
    }
    record = next(record for record in caplog.records if "OPC_DIAGNOSTIC" in record.message)
    payload = json.loads(record.message.split("OPC_DIAGNOSTIC ", 1)[1])
    assert payload["exception_type"] == "RuntimeError"
    assert any("_raise_provider_error" in frame for frame in payload["stack"])
    assert "SECRET provider response" not in record.message


def test_diagnose_persisted_run_finds_first_failure_and_last_artifact() -> None:
    class FakeStore:
        @staticmethod
        def get_run(run_id):
            assert run_id == "RUN-001"
            return {
                "run_id": run_id,
                "case_id": "CASE-001",
                "revision_id": "REV-002",
                "trace_id": "TRACE-001",
                "run_status": "failed",
            }

        @staticmethod
        def events_for_run(_run_id):
            return [
                {
                    "sequence_no": 1,
                    "stage": "finance",
                    "event_type": "artifact_created",
                    "status": "completed",
                    "output_reference": "FinanceAssessment:v2",
                    "summary": "Finance artifact created.",
                },
                {
                    "sequence_no": 2,
                    "stage": "decision",
                    "event_type": "terminal_error",
                    "status": "blocked",
                    "error_id": "ERR-001",
                    "error_code": "PROVIDER_REQUEST_FAILED",
                    "diagnostic_ref": "server-log:ERR-001",
                    "attempt": 2,
                    "summary": "Decision provider could not complete the bounded draft.",
                },
                {
                    "sequence_no": 3,
                    "stage": "workflow",
                    "event_type": "workflow_failed",
                    "status": "failed",
                    "summary": "Workflow failed.",
                },
            ]

        @staticmethod
        def api_calls_for_run(_run_id):
            return [
                {
                    "purpose": "decision_analysis",
                    "status": "failed",
                    "provider": "minimax",
                    "model": "MiniMax-M3",
                }
            ]

    diagnosis = diagnose_persisted_run(FakeStore(), "RUN-001")

    assert diagnosis.failed_stage == "decision"
    assert diagnosis.first_causal_event["sequence_no"] == 2
    assert diagnosis.error_id == "ERR-001"
    assert diagnosis.error_code == "PROVIDER_REQUEST_FAILED"
    assert diagnosis.last_successful_artifact == "FinanceAssessment:v2"
    assert diagnosis.provider_attempts == 1
    assert diagnosis.recommended_inspection == "opc_mis.agents.decision"
    rendered = render_run_diagnosis(diagnosis)
    assert "First causal event: terminal_error (#2)" in rendered
    assert "Diagnostic: server-log:ERR-001" in rendered


def test_diagnose_persisted_run_does_not_treat_founder_gate_as_failure() -> None:
    class FakeStore:
        @staticmethod
        def get_run(_run_id):
            return {
                "case_id": "CASE-001",
                "trace_id": "TRACE-001",
                "run_status": "approval_pending",
            }

        @staticmethod
        def events_for_run(_run_id):
            return [
                {
                    "sequence_no": 1,
                    "stage": "approval",
                    "event_type": "approval_triggered",
                    "status": "blocked",
                    "summary": "Founder approval required.",
                }
            ]

        @staticmethod
        def api_calls_for_run(_run_id):
            return []

    diagnosis = diagnose_persisted_run(FakeStore(), "RUN-APPROVAL")

    assert diagnosis.first_causal_event is None
    assert diagnosis.failed_stage is None
    assert diagnosis.error_code is None


def test_diagnose_persisted_run_rejects_unknown_run() -> None:
    class FakeStore:
        @staticmethod
        def get_run(_run_id):
            return None

    with pytest.raises(KeyError, match="RUN-MISSING"):
        diagnose_persisted_run(FakeStore(), "RUN-MISSING")


def test_runtime_event_persists_only_safe_diagnostic_fields() -> None:
    class FakeStore:
        def __init__(self):
            self.saved = []

        @staticmethod
        def events_for_run(_run_id):
            return []

        def append_event(self, _run_id, event):
            self.saved.append(event)

    store = FakeStore()
    emitter = RuntimeEventEmitter(
        run_id="RUN-001",
        trace_id="TRACE-001",
        store=store,
    )

    event = emitter.emit(
        "terminal_error",
        stage="finance",
        status="blocked",
        summary="Finance provider could not complete the bounded assessment.",
        error_id="ERR-001",
        error_code="PROVIDER_REQUEST_FAILED",
        diagnostic_ref="server-log:ERR-001",
        retryable=False,
        attempt=2,
    )

    assert event.error_id == "ERR-001"
    assert event.error_code == "PROVIDER_REQUEST_FAILED"
    assert event.diagnostic_ref == "server-log:ERR-001"
    assert event.attempt == 2
    persisted = store.saved[0]
    assert persisted["error_id"] == "ERR-001"
    assert "exception_type" not in persisted
    assert "stack" not in persisted
