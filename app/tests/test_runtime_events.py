from opc_mis.runtime_events import RuntimeEventEmitter
import pytest


def test_runtime_event_carries_allowlisted_semantic_activity():
    emitter = RuntimeEventEmitter(run_id="RUN-1", trace_id="TRACE-1")
    event = emitter.emit(
        "finance_activity",
        stage="finance",
        status="running",
        summary="Reading dossier.",
        semantic_activity={
            "version": 1,
            "activity_id": "finance.evidence_review",
            "phase": "evidence",
            "status": "running",
            "title": "Read dossier",
            "summary": "0/2 files",
            "evidence_refs": ["EVD-001"],
            "result": None,
            "safe_preview": "must not cross the runtime boundary",
        },
    )

    assert event.semantic_activity == {
        "version": 1,
        "activity_id": "finance.evidence_review",
        "phase": "evidence",
        "status": "running",
        "title": "Read dossier",
        "summary": "0/2 files",
        "evidence_refs": ["EVD-001"],
        "result": None,
    }
    assert "safe_preview" not in event.model_dump_json()


def test_runtime_event_persistence_failure_emits_safe_transient_diagnostic():
    class FailingStore:
        @staticmethod
        def events_for_run(_run_id):
            return []

        @staticmethod
        def append_event(_run_id, _event):
            raise OSError("SECRET database connection string")

    streamed = []
    emitter = RuntimeEventEmitter(
        run_id="RUN-FAIL",
        trace_id="TRACE-FAIL",
        store=FailingStore(),
        sink=streamed.append,
    )

    with pytest.raises(OSError):
        emitter.emit(
            "finance_started",
            stage="finance",
            status="running",
            summary="Finance started.",
        )

    assert len(streamed) == 1
    diagnostic = streamed[0]
    assert diagnostic.event_type == "terminal_error"
    assert diagnostic.stage == "persistence"
    assert diagnostic.error_code == "RUNTIME_EVENT_PERSISTENCE_FAILED"
    assert diagnostic.diagnostic_ref.startswith("server-log:ERR-")
    assert diagnostic.transient is True
    assert "SECRET" not in diagnostic.model_dump_json()
