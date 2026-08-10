from threading import Event

from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.api import test_support as api
from backend.api.routers import live_runs
from test_demo_runtime import build_semifinal_agents
from opc_mis.access_control import access_configuration_ready
from opc_mis.persistence import reset_persistence_store


def test_shared_sse_message_includes_optional_event_id():
    from backend.api.services.streaming import sse_message

    assert sse_message("progress", {"stage": "finance"}, event_id=7) == (
        'id: 7\nevent: progress\ndata: {"stage": "finance"}\n\n'
    )


def test_workflow_execution_service_exposes_live_run_contract():
    from backend.api.services.workflow_execution import RunCaseRequest

    assert RunCaseRequest(case_id="demo_001").case_id == "demo_001"


def test_safe_model_failure_codes_do_not_include_provider_messages():
    from pydantic import ValidationError

    from opc_mis.contracts import DecisionAgentOutput
    from opc_mis.llm_provider import (
        model_failure_retryable,
        safe_model_failure_code,
        safe_model_failure_message,
    )

    error = ValidationError.from_exception_data(
        DecisionAgentOutput.__name__,
        [{"type": "missing", "loc": ("agent_name",), "input": {}}],
    )

    assert safe_model_failure_code(error) == "MODEL_OUTPUT_SCHEMA_INVALID"
    assert safe_model_failure_code(RuntimeError("do not expose this message")) == "OPENAI_REQUEST_FAILED"
    assert safe_model_failure_code(TimeoutError("secret")) == "OPENAI_TIMEOUT"
    assert model_failure_retryable(TimeoutError("secret")) is True
    bad_request = type("BadRequestError", (Exception,), {})("secret")
    assert model_failure_retryable(bad_request) is False
    assert safe_model_failure_message("Finance", bad_request) == (
        "Finance model provider rejected the bounded tool request."
    )


def test_openai_normalization_uses_valid_json_object_mode():
    from opc_mis.llm_provider import ProviderConfig, openai_json_object_format, request_structured_output
    from test_llm_agents import FakeClient

    class JsonProbe(BaseModel):
        ok: bool

    assert openai_json_object_format() == {"format": {"type": "json_object"}}
    client = FakeClient({"ok": True})

    request_structured_output(
        JsonProbe,
        system_prompt="Return a response.",
        payload={"safe_context": []},
        client=client,
        config=ProviderConfig(
            provider="openai",
            api_key="test",
            base_url="https://api.openai.com/v1",
            model="test-model",
        ),
        json_object=True,
    )

    assert client.responses.last_request["text"] == {"format": {"type": "json_object"}}
    assert client.responses.last_request["input"].startswith("Return only one valid JSON object")


def test_frontend_routes_separate_login_from_dashboard():
    client = TestClient(api.app)

    login_page = client.get("/")
    dashboard_page = client.get("/app")

    assert login_page.status_code == 200
    assert 'id="login-form"' in login_page.text
    assert 'id="room-navigation"' not in login_page.text
    assert dashboard_page.status_code == 200
    assert 'id="room-navigation"' in dashboard_page.text
    assert 'id="login-form"' not in dashboard_page.text


def test_health_reports_openai_competition_runtime(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    client = TestClient(api.app)

    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["workbook_loaded"] is True
    assert body["provider"] == "openai"
    assert body["provider_ready"] is True
    assert body["provider_message"] == "OpenAI runtime is ready."
    assert body["model"]


def test_health_explains_missing_openai_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = TestClient(api.app)

    body = client.get("/health").json()

    assert body["provider"] == "openai"
    assert body["provider_ready"] is False
    assert "OPENAI_API_KEY is missing" in body["provider_message"]


def test_health_verifies_persistence_schema_and_auth_configuration(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "admin-user")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "admin-password")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge-user")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "judge-password")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "b" * 32)
    reset_persistence_store()

    body = TestClient(api.app).get("/health").json()

    assert body["persistence_ready"] is True
    assert body["persistence_schema_version"] == 6
    assert body["auth_ready"] is True


def test_health_rejects_demo_auth_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "123")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "short")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "123")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "short")
    reset_persistence_store()

    body = TestClient(api.app).get("/health").json()

    assert body["auth_ready"] is False


def test_auth_configuration_requires_distinct_users_and_secrets(monkeypatch):
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "same-user")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "same-user")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "admin-password")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "judge-password")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "b" * 32)

    assert access_configuration_ready() is False

    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge-user")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "a" * 32)

    assert access_configuration_ready() is False


def test_demo_cases_are_locked_for_semifinal_flow():
    client = TestClient(api.app)

    response = client.get("/demo-cases")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["case_id"] for item in items] == [
        "decision_ready",
        "need_more_data",
        "approval_pending",
    ]
    assert [item["expected_terminal_state"] for item in items] == [
        "decision_ready",
        "need_more_data",
        "approval_pending",
    ]
    assert all(item["demo_story"] for item in items)


def test_run_case_rejects_unknown_demo_case():
    client = TestClient(api.app)

    response = client.post("/run-case", json={"case_id": "missing_case"})

    assert response.status_code == 404


def test_run_case_rejects_invalid_direct_intake_before_engine_execution():
    client = TestClient(api.app)

    response = client.post(
        "/run-case",
        json={
            "intake": {
                "case_id": "ADHOC-INVALID",
                "request_type": "contract_acceptance_review",
                "requested_action": "decide_accept_or_conditional_accept",
                "customer_id": "CUS-005",
                "submission_channel": "operator_form",
            }
        },
    )

    assert response.status_code == 422
    assert "Business scope must be provided" in response.text


def test_run_case_requires_exactly_one_input_source():
    client = TestClient(api.app)
    intake = {
        "case_id": "ADHOC-001",
        "request_type": "opportunity_acceptance_review",
        "requested_action": "decide_go_to_contracting",
        "customer_id": "CUS-001",
        "opportunity_id": "OPP-001",
        "submission_channel": "operator_form",
    }

    assert client.post("/run-case", json={}).status_code == 422
    assert (
        client.post(
            "/run-case",
            json={"case_id": "decision_ready", "intake": intake},
        ).status_code
        == 422
    )


def test_run_case_stream_emits_progress_before_final_result(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    monkeypatch.setattr(api.time, "sleep", lambda _seconds: None)
    client = TestClient(api.app)

    with client.stream("GET", "/run-case/stream?case_id=decision_ready") as response:
        body = response.read().decode("utf-8")

    assert response.status_code == 200
    assert "event: workflow_started" in body
    assert "event: finance_started" in body
    assert "event: finance_completed" in body
    assert "event: run_result" in body
    assert body.index("event: workflow_started") < body.index("event: run_result")
    assert body.index("event: finance_started") < body.index("event: run_result")
    assert response.headers["cache-control"] == "no-cache, no-transform"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["x-run-id"].startswith("RUN-")
    assert body.startswith(": stream-open\n\n")


def test_post_run_case_stream_supports_direct_intake(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    monkeypatch.setattr(api.time, "sleep", lambda _seconds: None)
    client = TestClient(api.app)
    intake = {
        "case_id": "DEMO-004",
        "request_type": "opportunity_acceptance_review",
        "requested_action": "decide_go_to_contracting",
        "customer_id": "CUS-001",
        "opportunity_id": "OPP-001",
        "submission_channel": "manual_upload",
        "attached_documents": ["opportunity_brief", "contract_scan"],
        "operator_note": "Direct intake streaming test",
    }

    with client.stream(
        "POST",
        "/run-case/stream",
        json={"intake": intake},
    ) as response:
        body = response.read().decode("utf-8")

    assert response.status_code == 200
    assert "event: workflow_started" in body
    assert "event: run_result" in body
    assert '"case_id": "DEMO-004"' in body
    assert '"terminal_state": "decision_ready"' in body


def test_confirmed_case_start_endpoint_returns_run_identity_before_streaming(monkeypatch):
    executed = Event()
    received = {}

    monkeypatch.setattr(live_runs, "confirmed_case_run_arguments", lambda _case_id, _principal: {
        "request": {"case_id": "CASE-LIVE"},
        "case_submission_id": "CASE-LIVE",
    })

    def fake_run_case(**kwargs):
        received.update(kwargs)
        executed.set()

    monkeypatch.setattr(live_runs, "execute_run", fake_run_case)
    client = TestClient(api.app)

    response = client.post("/cases/CASE-LIVE/run")

    assert response.status_code == 202
    assert response.json()["case_id"] == "CASE-LIVE"
    assert response.json()["run_id"].startswith("RUN-")
    assert executed.wait(timeout=1)
    assert received["run_id"] == response.json()["run_id"]
