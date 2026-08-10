from datetime import datetime, timezone

from backend.api import test_support as api
from fastapi.testclient import TestClient

from opc_mis.contracts import IntakeDraftPayload, NormalizedIntakeDraft, RawCaseSubmission
from opc_mis.persistence import get_persistence_store, reset_persistence_store


def configure(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_DOCUMENT_STORAGE_PATH", str(tmp_path / "documents"))
    monkeypatch.setenv("OPC_WORKBOOK_PATH", str(api.DEFAULT_WORKBOOK_PATH))
    monkeypatch.delenv("OPC_QWEN_DETECTOR_URL", raising=False)
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "123")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-token")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "123")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-token")
    reset_persistence_store()


CONFLICT = {
    "field": "estimated_contract_value",
    "values": [
        {"value": 500000000, "evidence_id": "EVD-A-0001"},
        {"value": 600000000, "evidence_id": "EVD-B-0001"},
    ],
    "evidence_ids": ["EVD-A-0001", "EVD-B-0001"],
    "note": "Hai tài liệu có giá trị hợp đồng khác nhau.",
    "conflict_type": "true_conflict",
    "requires_resolution": True,
    "recommended_value": 500000000,
    "recommendation": "Giữ giá trị 500,000,000 làm giá trị chuẩn hóa vì tài liệu mới hơn.",
}


def _seed_case_with_conflict(tmp_path, *, extra_conflicting_fields=None) -> str:
    case_id = "CASE-CONFLICT-001"
    store = get_persistence_store()
    store.create_case({
        "case_submission_id": case_id,
        "case_title": "Case with conflict",
        "request_type": "RFQ",
        "requested_action": "review",
        "customer_hint": "",
        "operator_note": "",
        "created_by": "admin",
        "created_at": datetime.now(timezone.utc).astimezone(),
        "current_status": "created",
    })
    draft = NormalizedIntakeDraft(
        draft_id="DRAFT-CONFLICT-001",
        case_submission_id=case_id,
        normalized_intake=IntakeDraftPayload(
            case_id=case_id,
            request_type="RFQ",
            requested_action="review",
            customer_name="Khách hàng test",
            opportunity_description="Cơ hội test",
            estimated_contract_value=500000000,
        ),
        evidence_map={"customer_name": ["EVD-A-0001"], "opportunity_description": ["EVD-A-0001"]},
        conflicting_fields=[CONFLICT, *(extra_conflicting_fields or [])],
        created_by_model="test",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    store.save_draft(draft.model_dump(mode="json"))
    return case_id


def _admin_headers(client: TestClient) -> dict[str, str]:
    login = client.post("/auth/login", json={"username": "admin", "password": "123"})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_accept_suggestion_uses_recommended_value_and_clears_blocker(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    headers = _admin_headers(client)
    case_id = _seed_case_with_conflict(tmp_path)

    response = client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "estimated_contract_value",
            "resolution_type": "accept_suggestion",
            "reason": "Founder chấp nhận giá trị đề xuất hệ thống",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["draft"]["readiness"]["unresolved_conflicts"] == []

    readiness = client.get(f"/cases/{case_id}/readiness", headers=headers)
    assert readiness.status_code == 200
    assert "estimated_contract_value" not in readiness.json()["unresolved_conflicts"]


def test_alternative_value_requires_non_empty_value(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    headers = _admin_headers(client)
    case_id = _seed_case_with_conflict(tmp_path)

    missing_value = client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "estimated_contract_value",
            "resolution_type": "alternative_value",
            "reason": "Founder nhập giá trị khác",
        },
    )
    assert missing_value.status_code == 422

    with_value = client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "estimated_contract_value",
            "resolution_type": "alternative_value",
            "selected_value": 550000000,
            "reason": "Founder xác nhận qua điện thoại với khách hàng",
        },
    )
    assert with_value.status_code == 200
    assert with_value.json()["draft"]["readiness"]["unresolved_conflicts"] == []


def test_request_documents_keeps_blocker_unresolved(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    headers = _admin_headers(client)
    case_id = _seed_case_with_conflict(tmp_path)

    response = client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "estimated_contract_value",
            "resolution_type": "request_documents",
            "reason": "Cần hồ sơ gốc để xác nhận giá trị",
        },
    )
    assert response.status_code == 200
    assert "estimated_contract_value" in response.json()["draft"]["readiness"]["unresolved_conflicts"]


def test_resolution_is_recorded_in_audit_log_with_actor_and_evidence(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    headers = _admin_headers(client)
    case_id = _seed_case_with_conflict(tmp_path)

    client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "estimated_contract_value",
            "resolution_type": "accept_suggestion",
            "reason": "Founder chấp nhận giá trị đề xuất hệ thống",
        },
    )
    store = get_persistence_store()
    events = store.list_audit_events(case_id=case_id)["items"]
    matching = [event for event in events if event.get("action") == "conflict_resolution_submitted"]
    assert matching, f"expected a conflict_resolution_submitted audit event, got: {events}"
    entry = matching[0]
    assert entry["metadata"]["field"] == "estimated_contract_value"
    assert entry["metadata"]["resolution_type"] == "accept_suggestion"
    assert entry["metadata"]["selected_value"] == 500000000
    assert entry["metadata"]["evidence_ids"] == ["EVD-A-0001", "EVD-B-0001"]
    assert "admin" in entry["actor_id"]


def test_unknown_field_returns_404(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    headers = _admin_headers(client)
    case_id = _seed_case_with_conflict(tmp_path)

    response = client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "no_such_field",
            "resolution_type": "accept_suggestion",
            "reason": "test",
        },
    )
    assert response.status_code == 404


def test_judge_cannot_resolve_conflicts(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    client = TestClient(api.app)
    case_id = _seed_case_with_conflict(tmp_path)
    login = client.post("/auth/login", json={"username": "judge", "password": "123"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.post(
        f"/cases/{case_id}/intake/conflicts/resolve",
        headers=headers,
        json={
            "field": "estimated_contract_value",
            "resolution_type": "accept_suggestion",
            "reason": "test",
        },
    )
    assert response.status_code == 403
