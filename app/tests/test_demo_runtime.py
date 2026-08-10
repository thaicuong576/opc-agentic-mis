import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import test_support as api
from opc_mis.contracts import DecisionAgentOutput, FinanceAgentOutput, RiskAgentOutput
from opc_mis.graph import AgentBundle


DEMO_INPUTS_ROOT = Path(__file__).resolve().parents[1] / "data" / "demo_inputs"


def build_semifinal_agents() -> AgentBundle:
    def data_finance(case_package):
        case_id = case_package.case_meta["case_id"]
        if case_id == "DEMO-004":
            return FinanceAgentOutput(
                agent_name="data_finance_agent",
                status="completed",
                summary="Recurring support case has stable evidence and no capital gap.",
                key_findings=["Invoices and cashflow support a go-to-contract decision."],
                evidence_used=["03_CUSTOMERS", "07_INVOICES", "09_CASHFLOW"],
                missing_evidence=[],
                confidence="high",
                requires_human_approval=False,
                approval_reason=[],
                next_recommended_route="risk_review",
                funding_need=0,
                cashflow_warning=[],
            )
        return FinanceAgentOutput(
            agent_name="data_finance_agent",
            status="completed",
            summary="Cash is below reserve threshold in the near term, so structured support is required.",
            key_findings=["Projected closing cash falls below reserve threshold."],
            evidence_used=["09_CASHFLOW"],
            missing_evidence=[],
            confidence="medium",
            requires_human_approval=False,
            approval_reason=[],
            next_recommended_route="risk_review",
            funding_need=950000000,
            cashflow_warning=["Projected cash below reserve"],
        )

    def risk_compliance(case_package, finance_output):
        case_id = case_package.case_meta["case_id"]
        if case_id == "DEMO-004":
            return RiskAgentOutput(
                agent_name="risk_compliance_agent",
                status="completed",
                summary="No deterministic risk gate is triggered for this opportunity.",
                key_findings=["Risk remains within normal operating review range."],
                evidence_used=["14_ALERTS", "13_RISK_RULES"],
                missing_evidence=[],
                confidence="high",
                requires_human_approval=False,
                approval_reason=[],
                next_recommended_route="decision_synthesis",
                risk_level="medium",
                risk_flags=[],
            )
        return RiskAgentOutput(
            agent_name="risk_compliance_agent",
            status="completed",
            summary="Execution risk is elevated because the rollout scope may exceed current capacity.",
            key_findings=["Founder review is required before final go/no-go."],
            evidence_used=["14_ALERTS:AL-003"],
            missing_evidence=[],
            confidence="medium",
            requires_human_approval=True,
            approval_reason=["high_or_critical_risk"],
            next_recommended_route="decision_synthesis",
            risk_level="high",
            risk_flags=["execution_capacity_risk"],
        )

    def decision_partner(case_package, finance_output, risk_output):
        case_id = case_package.case_meta["case_id"]
        if case_id == "DEMO-004":
            return DecisionAgentOutput(
                agent_name="decision_partner_agent",
                status="completed",
                summary="The system recommends moving this opportunity to contracting.",
                key_findings=[
                    "Core OPC records are matched.",
                    "No approval gate is active after finance and risk review.",
                    "The case has a clear next action.",
                ],
                evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
                missing_evidence=[],
                confidence="high",
                requires_human_approval=False,
                approval_reason=[],
                next_recommended_route="decision_card",
                recommended_decision="accept",
                required_actions=["Move opportunity to contracting"],
                partner_recommendation=None,
                risk_notes=["Monitor normal delivery controls."],
            )
        return DecisionAgentOutput(
            agent_name="decision_partner_agent",
            status="completed",
            summary="The system recommends conditional acceptance pending founder approval.",
            key_findings=[
                "The opportunity is attractive but cannot be approved as a straight-through win.",
                "The case needs financing and phased execution discipline.",
            ],
            evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
            missing_evidence=[],
            confidence="medium",
            requires_human_approval=True,
            approval_reason=["major_financial_decision"],
            next_recommended_route="founder_approval",
            recommended_decision="accept_with_conditions",
            required_actions=[
                "Phase rollout by province cluster",
                "Confirm performance bond path",
                "Prepare working capital support",
            ],
            partner_recommendation="Performance bond plus SME working capital line",
            risk_notes=["Execution capacity is still a live constraint."],
        )

    return AgentBundle(
        data_finance=data_finance,
        risk_compliance=risk_compliance,
        decision_partner=decision_partner,
    )


def test_run_case_returns_dashboard_payload_and_runtime_events(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)

    response = client.post("/run-case", json={"case_id": "decision_ready"})

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"].startswith("RUN-")
    assert body["payload"]["status"]["terminal_state"] == "decision_ready"
    assert body["payload"]["zone_decision_dashboard"]["decision_card"]["recommended_decision"] == "accept"
    assert all(event["sequence_no"] == index for index, event in enumerate(body["events"], start=1))
    assert any(event["event_type"] == "finance_completed" for event in body["events"])

    events_response = client.get(f"/runs/{body['run_id']}/events")
    assert events_response.status_code == 200
    assert events_response.json()["items"] == body["events"]


def test_run_case_projects_workbench_steps_separately_from_runtime_events(monkeypatch):
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)

    response = client.post("/run-case", json={"case_id": "decision_ready"})

    assert response.status_code == 200
    workbench = response.json()["payload"]["zone_agent_workflow"]["workbench"]
    assert any(step["step_type"] == "run_calculation" for step in workbench["steps"])
    assert workbench["artifacts"]["finance_assessment"]["kind"] == "finance_assessment"
    assert "trace_id" not in str(workbench)


def test_locked_demo_cases_return_expected_business_terminal_states(monkeypatch):
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)

    expected = {
        "decision_ready": "decision_ready",
        "need_more_data": "need_more_data",
        "approval_pending": "approval_pending",
    }

    for case_id, terminal_state in expected.items():
        response = client.post("/run-case", json={"case_id": case_id})
        assert response.status_code == 200
        body = response.json()
        assert body["payload"]["status"]["terminal_state"] == terminal_state
        assert body["payload"]["status"]["dashboard_status"] == terminal_state
        assert body["events"][-1]["status"] == terminal_state


@pytest.mark.parametrize(
    ("action", "note", "approval_status", "terminal_state", "event_type"),
    [
        (
            "approve_with_conditions",
            "Triển khai theo từng cụm tỉnh và giữ hạn mức vốn lưu động.",
            "approved_with_conditions",
            "decision_ready",
            "founder_approval_recorded",
        ),
        (
            "reject",
            "Năng lực triển khai hiện tại chưa đáp ứng phạm vi hợp đồng.",
            "rejected_by_founder",
            "decision_ready",
            "founder_rejection_recorded",
        ),
        (
            "request_revision",
            "Bổ sung phương án bảo lãnh và chia giai đoạn triển khai.",
            "revision_requested",
            "approval_pending",
            "revision_requested",
        ),
    ],
)
def test_founder_approval_actions_update_payload_persistence_and_event_history(
    monkeypatch,
    action,
    note,
    approval_status,
    terminal_state,
    event_type,
):
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)
    run_response = client.post("/run-case", json={"case_id": "approval_pending"})
    assert run_response.status_code == 200
    run = run_response.json()
    assert run["payload"]["status"]["approval_status"] == "pending_founder_approval"

    response = client.post(
        "/founder-approval",
        json={"run_id": run["run_id"], "action": action, "note": note},
    )

    assert response.status_code == 200
    body = response.json()
    payload = body["payload"]
    assert body["approval_status"] == approval_status
    assert body["terminal_state"] == terminal_state
    assert body["human_approval_id"].startswith("HUMAN-APPROVAL-")
    assert payload["status"]["approval_status"] == approval_status
    assert payload["status"]["terminal_state"] == terminal_state
    assert payload["zone_decision_dashboard"]["approval_panel"]["human_approval_id"] == body["human_approval_id"]
    assert body["approval_history"][-1]["acted_by"] == "local-development"
    assert body["approval_history"][-1]["note"] == note

    persisted = api.get_persistence_store().get_run(run["run_id"])
    assert persisted["run_status"] == terminal_state
    assert persisted["result_payload"]["status"]["approval_status"] == approval_status
    events = client.get(f"/runs/{run['run_id']}/events").json()["items"]
    assert events[-1]["event_type"] == "workflow_finished"
    assert any(item["event_type"] == event_type for item in events)
    assert any(item["event_type"] == "founder_action_recorded" for item in events)
    approval_event = next(item for item in events if item["event_type"] == event_type)
    assert approval_event["human_approval_id"] == body["human_approval_id"]
    assert [item["sequence_no"] for item in events] == list(range(1, len(events) + 1))

    runtime_log = client.get(f"/runs/{run['run_id']}/runtime-log")
    assert runtime_log.status_code == 200
    exported_event = next(item for item in runtime_log.json()["trace"] if item["event_type"] == event_type)
    assert exported_event["human_approval_id"] == body["human_approval_id"]
    final_event = runtime_log.json()["trace"][-1]
    assert final_event["event_type"] == "workflow_finished"
    assert final_event["human_approval_id"] == body["human_approval_id"]

    if action == "reject":
        assert payload["status"]["recommended_decision"] == "reject_or_no_recommendation"
        assert payload["zone_decision_dashboard"]["decision_card"]["recommended_decision"] == "reject_or_no_recommendation"
    if action == "request_revision":
        composer = body["revision_composer"]
        assert composer["status"] == "awaiting_founder_changes"
        assert "max_changes" not in composer
        assert {
            item["change_type"] for item in composer["supported_changes"]
        } == {
            "deadline_change",
            "cost_change",
            "payment_change",
            "finance_condition_change",
            "scope_change",
        }
        assert body["approval_history"][-1]["decision_version"] == 1
    else:
        assert body["revision_composer"] is None


@pytest.mark.parametrize("action", ["reject", "request_revision"])
def test_founder_rejection_and_revision_require_a_note(action):
    client = TestClient(api.app)

    response = client.post(
        "/founder-approval",
        json={"run_id": "RUN-NOTE-REQUIRED", "action": action},
    )

    assert response.status_code == 422


def test_request_revision_retry_is_idempotent_and_preserves_decision_payload(
    monkeypatch,
):
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)
    run = client.post("/run-case", json={"case_id": "approval_pending"}).json()
    request = {
        "run_id": run["run_id"],
        "action": "request_revision",
        "note": "Giữ nguyên hồ sơ và mở trao đổi điều chỉnh.",
    }

    first = client.post("/founder-approval", json=request)
    events_after_first = client.get(
        f"/runs/{run['run_id']}/events"
    ).json()["items"]
    second = client.post("/founder-approval", json=request)
    events_after_second = client.get(
        f"/runs/{run['run_id']}/events"
    ).json()["items"]

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["idempotent_replay"] is True
    assert second.json()["payload"] == first.json()["payload"]
    assert len(second.json()["approval_history"]) == 1
    assert events_after_second == events_after_first


def test_judge_viewer_cannot_record_founder_approval(monkeypatch):
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-token")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "viewer-token")
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)
    run_response = client.post(
        "/run-case",
        json={"case_id": "approval_pending"},
        headers={"Authorization": "Bearer admin-token"},
    )
    assert run_response.status_code == 200

    response = client.post(
        "/founder-approval",
        json={
            "run_id": run_response.json()["run_id"],
            "action": "approve_with_conditions",
        },
        headers={"Authorization": "Bearer viewer-token"},
    )

    assert response.status_code == 403


def test_run_case_supports_direct_intake(monkeypatch):
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)

    response = client.post(
        "/run-case",
        json={
            "intake": {
                "case_id": "ADHOC-001",
                "request_type": "opportunity_acceptance_review",
                "requested_action": "decide_go_to_contracting",
                "customer_id": "CUS-001",
                "opportunity_id": "OPP-001",
                "submission_channel": "operator_form",
                "attached_documents": ["opportunity_brief"],
                "operator_note": "Ad-hoc opportunity check",
            }
        },
    )

    assert response.status_code == 200
    assert response.json()["payload"]["meta"]["case_id"] == "ADHOC-001"


@pytest.mark.parametrize(
    ("filename", "expected_terminal_state"),
    [
        ("manual_or_upload_decision_ready.json", "decision_ready"),
        ("manual_or_upload_need_more_data.json", "need_more_data"),
        ("manual_or_upload_approval_pending.json", "approval_pending"),
    ],
)
def test_demo_input_files_reproduce_locked_outcomes(
    monkeypatch,
    filename,
    expected_terminal_state,
):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)
    intake = json.loads((DEMO_INPUTS_ROOT / filename).read_text(encoding="utf-8"))

    response = client.post("/run-case", json={"intake": intake})

    assert response.status_code == 200
    body = response.json()
    assert body["payload"]["status"]["terminal_state"] == expected_terminal_state
    assert body["payload"]["status"]["dashboard_status"] == expected_terminal_state


def test_runtime_events_preserve_agent_level_need_more_data(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    baseline = build_semifinal_agents()

    def decision_needs_more_data(case_package, finance_output, risk_output):
        output = baseline.decision_partner(case_package, finance_output, risk_output)
        data = output.model_dump()
        data.update(
            {
                "status": "escalated",
                "summary": "The decision requires more operating evidence.",
                "recommended_decision": "need_more_data",
                "required_actions": ["Collect operating capacity evidence"],
            }
        )
        return DecisionAgentOutput.model_validate(data)

    agents = AgentBundle(
        data_finance=baseline.data_finance,
        risk_compliance=baseline.risk_compliance,
        decision_partner=decision_needs_more_data,
    )
    monkeypatch.setattr(api.providers, "agent_bundle", lambda: agents)
    client = TestClient(api.app)
    intake = json.loads(
        (DEMO_INPUTS_ROOT / "manual_or_upload_decision_ready.json").read_text(
            encoding="utf-8"
        )
    )

    response = client.post("/run-case", json={"intake": intake})

    assert response.status_code == 200
    body = response.json()
    assert body["payload"]["status"]["terminal_state"] == "need_more_data"
    assert body["payload"]["status"]["recommended_decision"] == "need_more_data"
    assert len([event for event in body["events"] if event["event_type"] in {"finance_completed", "risk_completed", "decision_completed", "decision_blocked"}]) == 3
    # An evidence-based need_more_data conclusion is a completed Decision
    # assessment, not a failed/blocked agent execution.
    completed = next(event for event in body["events"] if event["event_type"] == "decision_completed")
    assert completed["stage"] == "decision"
    assert not any(event["event_type"] == "decision_blocked" for event in body["events"])
    assert not any(event["event_type"] == "approval_not_required" for event in body["events"])


def test_runtime_event_order_comes_from_graph_nodes_and_supports_replay(monkeypatch):
    monkeypatch.setattr(api.providers, "agent_bundle", build_semifinal_agents)
    client = TestClient(api.app)

    response = client.post("/run-case", json={"case_id": "decision_ready"})

    assert response.status_code == 200
    body = response.json()
    event_types = [item["event_type"] for item in body["events"]]
    assert event_types.index("evidence_gate_started") < event_types.index("case_package_built")
    assert event_types.index("finance_started") < event_types.index("finance_completed")
    assert event_types.index("finance_completed") < event_types.index("risk_started")
    assert event_types.index("risk_completed") < event_types.index("decision_started")
    assert event_types.index("dashboard_payload_completed") < event_types.index("workflow_finished")

    replay = client.get(f"/runs/{body['run_id']}/events?after_sequence=5")
    assert replay.status_code == 200
    assert replay.json()["items"]
    assert all(item["sequence_no"] > 5 for item in replay.json()["items"])

    header_replay = client.get(
        f"/runs/{body['run_id']}/events",
        headers={"Last-Event-ID": "5"},
    )
    assert header_replay.status_code == 200
    assert header_replay.json()["items"] == replay.json()["items"]

    with client.stream(
        "GET",
        f"/runs/{body['run_id']}/stream",
        headers={"Last-Event-ID": "5"},
    ) as stream_response:
        stream_text = "".join(stream_response.iter_text())
    assert stream_response.status_code == 200
    assert "id: 5\n" not in stream_text
    assert f"id: {body['events'][-1]['sequence_no']}\n" in stream_text
