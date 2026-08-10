from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from backend.api import test_support as api
from fastapi.testclient import TestClient

from opc_mis.persistence import get_persistence_store, reset_persistence_store


ADMIN_HEADERS = {"Authorization": "Bearer admin-token"}
JUDGE_HEADERS = {"Authorization": "Bearer judge-token"}


def configure(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_DOCUMENT_STORAGE_PATH", str(tmp_path / "documents"))
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-token")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-token")
    reset_persistence_store()
    api.RUN_EVENTS.clear()
    api.RUN_TRACE_IDS.clear()


def create_case(client: TestClient, title: str) -> str:
    response = client.post(
        "/cases",
        json={"case_title": title, "request_type": "RFQ", "requested_action": "review"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 200, response.text
    return response.json()["case_submission_id"]


def attach_full_case_artifacts(client: TestClient, case_id: str) -> tuple[str, Path]:
    upload = client.post(
        f"/cases/{case_id}/documents",
        files={"file": ("private.txt", b"private source data", "text/plain")},
        headers=ADMIN_HEADERS,
    )
    assert upload.status_code == 200, upload.text
    document_path = api.document_storage_root() / upload.json()["storage_path"]
    assert document_path.exists()

    store = get_persistence_store()
    timestamp = datetime.now(timezone.utc).isoformat()
    draft_id = f"DRAFT-{case_id[-6:]}"
    intake_id = f"INTAKE-{case_id[-6:]}"
    run_id = f"RUN-{case_id[-6:]}"
    trace_id = f"TRACE-{case_id[-6:]}"
    store.save_security_redaction_version(
        {
            "redaction_version_id": f"REDACT-{case_id[-6:]}",
            "case_id": case_id,
            "status": "confirmed",
            "policy_source": {"policy": "test"},
            "document_sha256": {},
            "masked_fields": ["email"],
            "detection_summary": {"count": 1},
            "token_count": 1,
            "redaction_count": 1,
            "created_at": timestamp,
            "approved_by": "admin",
            "approved_at": timestamp,
        },
        token_mapping={"TOK-TEST": "private@example.test"},
    )
    store.save_draft(
        {
            "draft_id": draft_id,
            "case_submission_id": case_id,
            "version": 1,
            "normalized_intake": {"case_id": case_id, "request_type": "RFQ"},
            "evidence_map": {},
            "missing_fields": [],
            "confidence_flags": [],
            "extraction_notes": [],
            "created_by_model": "test-model",
            "created_at": timestamp,
            "status": "needs_review",
        }
    )
    store.save_confirmed_intake(
        {
            "confirmed_intake_id": intake_id,
            "case_submission_id": case_id,
            "draft_id": draft_id,
            "intake": {"case_id": case_id},
            "confirmed_by": "admin",
            "confirmed_at": timestamp,
        }
    )
    store.create_run(
        {
            "run_id": run_id,
            "case_id": case_id,
            "intake_id": intake_id,
            "trace_id": trace_id,
            "run_status": "decision_ready",
            "started_at": timestamp,
            "finished_at": timestamp,
        }
    )
    store.save_events(
        run_id,
        [{
            "trace_id": trace_id,
            "stage": "decision",
            "event_type": "decision_completed",
            "status": "completed",
            "summary": "Decision completed.",
            "sequence_no": 1,
            "timestamp": timestamp,
        }],
    )
    store.save_api_calls(
        run_id,
        [{
            "call_id": f"CALL-{case_id[-6:]}",
            "trace_id": trace_id,
            "timestamp": timestamp,
            "status": "completed",
        }],
    )
    store.save_outputs(
        run_id,
        {
            "zone_agent_workflow": {"agents": []},
            "zone_decision_dashboard": {
                "decision_card": {"recommended_decision": "accept", "confidence": "high"}
            },
        },
        timestamp,
    )
    store.save_approval_action(
        {"run_id": run_id, "action": "approve_with_conditions", "acted_by": "admin", "acted_at": timestamp}
    )
    store.append_audit_event(
        {
            "audit_event_id": f"AUDIT-{case_id[-6:]}",
            "occurred_at": timestamp,
            "actor_id": "admin",
            "actor_role": "admin",
            "action": "workflow_finished",
            "resource_type": "workflow_run",
            "resource_id": run_id,
            "case_id": case_id,
            "run_id": run_id,
            "trace_id": trace_id,
            "summary": "Workflow finished.",
        }
    )
    return run_id, document_path


def test_admin_deletes_case_and_all_dependent_artifacts(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    workbook = api.workbook_path()
    workbook_hash_before = hashlib.sha256(workbook.read_bytes()).hexdigest()
    deleted_case = create_case(client, "Delete this case")
    retained_case = create_case(client, "Keep this case")
    run_id, document_path = attach_full_case_artifacts(client, deleted_case)

    response = client.delete(f"/cases/{deleted_case}", headers=ADMIN_HEADERS)
    assert response.status_code == 200, response.text
    assert response.json() == {"case_id": deleted_case, "deleted": True}
    assert not document_path.exists()
    assert not (tmp_path / "documents" / deleted_case).exists()

    store = get_persistence_store()
    assert store.get_case(deleted_case) is None
    assert store.get_case(retained_case) is not None
    assert store.documents_for_case(deleted_case) == []
    assert store.latest_security_redaction_version(deleted_case) is None
    assert store.latest_draft(deleted_case) is None
    assert store.latest_confirmed_intake(deleted_case) is None
    assert store.runs_for_case(deleted_case) == []
    assert store.get_run(run_id) is None
    assert store.events_for_run(run_id) == []
    assert store.api_calls_for_run(run_id) == []
    assert store.list_audit_events(case_id=deleted_case)["total"] == 0
    deletion_events = [event for event in store.list_audit_events(page_size=200)["items"] if event["action"] == "case_deleted"]
    assert len(deletion_events) == 1
    assert deletion_events[0]["case_id"] is None
    assert deleted_case not in str(deletion_events[0])
    assert hashlib.sha256(workbook.read_bytes()).hexdigest() == workbook_hash_before

    reset_persistence_store()
    assert get_persistence_store().get_case(deleted_case) is None


def test_judge_viewer_cannot_delete_and_admin_cannot_delete_running_case(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    protected_case = create_case(client, "Protected case")
    assert client.delete(f"/cases/{protected_case}", headers=JUDGE_HEADERS).status_code == 403
    assert get_persistence_store().get_case(protected_case) is not None

    running_case = create_case(client, "Running case")
    store = get_persistence_store()
    store.create_run(
        {
            "run_id": "RUN-ACTIVE-DELETE",
            "case_id": running_case,
            "trace_id": "TRACE-ACTIVE-DELETE",
            "run_status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    response = client.delete(f"/cases/{running_case}", headers=ADMIN_HEADERS)
    assert response.status_code == 409
    assert response.json()["detail"] == "Không thể xóa khi workflow đang chạy."
    assert store.get_case(running_case) is not None


def test_overview_only_renders_delete_controls_for_admin() -> None:
    source = (Path(__file__).resolve().parents[1] / "frontend" / "rooms" / "overview-room.js").read_text(encoding="utf-8")
    assert "function canDeleteCase(context)" in source
    assert '=== "admin"' in source
    assert "data-overview-delete-case" in source
    assert "data-overview-delete-modal" in source
