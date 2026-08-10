from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api import test_support as api
from opc_mis.contracts import DecisionAgentOutput, FinanceAgentOutput, RiskAgentOutput
from opc_mis.graph import AgentBundle
from opc_mis.persistence import reset_persistence_store


def isolated_client(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    reset_persistence_store()
    return TestClient(api.app)


def test_configuration_endpoints_seed_rules_and_return_real_partner_catalog(monkeypatch, tmp_path) -> None:
    client = isolated_client(monkeypatch, tmp_path)

    governance = client.get("/configuration/governance-rules")
    partners = client.get("/configuration/financial-partners")

    assert governance.status_code == 200
    assert governance.json()["version"] == 1
    assert len(governance.json()["rules_payload"]) == 7
    assert governance.json()["rules_sha256"]
    assert partners.status_code == 200
    assert partners.json()["record_count"] == 8
    assert len(partners.json()["products"]) == 8
    assert partners.json()["partner_catalog_sha256"]
    assert partners.json()["read_only"] is True


def test_admin_validate_publish_and_stale_version_conflict(monkeypatch, tmp_path) -> None:
    client = isolated_client(monkeypatch, tmp_path)
    active = client.get("/configuration/governance-rules").json()
    rules = active["rules_payload"]
    next(rule for rule in rules if rule["rule_id"] == "RR-005")["right_operand"] = 500_000_000

    validation = client.post("/configuration/governance-rules/validate", json={"rules": rules})
    published = client.put("/configuration/governance-rules", json={
        "base_version": 1,
        "change_note": "Raise major financial decision threshold for A/B smoke",
        "rules": rules,
    })
    stale = client.put("/configuration/governance-rules", json={
        "base_version": 1,
        "change_note": "Stale edit must not overwrite version 2",
        "rules": rules,
    })

    assert validation.status_code == 200 and validation.json()["valid"] is True
    assert published.status_code == 200 and published.json()["version"] == 2
    assert stale.status_code == 409
    versions = client.get("/configuration/governance-rules/versions").json()["items"]
    assert [item["version"] for item in versions] == [2, 1]


def test_judge_can_read_but_cannot_validate_or_publish(monkeypatch, tmp_path) -> None:
    client = isolated_client(monkeypatch, tmp_path)
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-secret")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-secret")
    headers = {"Authorization": "Bearer judge-secret"}

    assert client.get("/configuration/governance-rules", headers=headers).status_code == 200
    assert client.get("/configuration/financial-partners", headers=headers).status_code == 200
    assert client.get("/audit-events", headers=headers).status_code == 200
    assert client.post(
        "/configuration/governance-rules/validate",
        headers=headers,
        json={"rules": []},
    ).status_code == 403
    assert client.put(
        "/configuration/governance-rules",
        headers=headers,
        json={"base_version": 1, "change_note": "forbidden", "rules": []},
    ).status_code == 403


def test_audit_filter_detail_and_export_preserve_context(monkeypatch, tmp_path) -> None:
    client = isolated_client(monkeypatch, tmp_path)
    client.get("/configuration/governance-rules")

    page = client.get("/audit-events", params={"action": "governance_rule_set_published"}).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert client.get(f"/audit-events/{item['audit_event_id']}").json()["resource_id"] == item["resource_id"]
    exported = client.get("/audit-events/export", params={"format": "json", "action": "governance_rule_set_published"})
    assert exported.status_code == 200
    assert exported.json()["items"][0]["action"] == "governance_rule_set_published"
    assert client.get("/audit-events/export", params={"format": "txt"}).status_code == 200


def deterministic_agents() -> AgentBundle:
    common = {
        "status": "completed",
        "key_findings": ["Deterministic A/B smoke"],
        "evidence_used": ["CasePackage"],
        "missing_evidence": [],
        "confidence": "high",
        "requires_human_approval": False,
        "approval_reason": [],
    }

    def finance(_case_package):
        return FinanceAgentOutput(
            agent_name="data_finance_agent", summary="Finance completed.",
            next_recommended_route="risk_review", funding_need=400_000_000, **common,
        )

    def risk(_case_package, _finance_output):
        return RiskAgentOutput(
            agent_name="risk_compliance_agent", summary="Risk is low.",
            next_recommended_route="decision_synthesis", risk_level="low", **common,
        )

    def decision(_case_package, _finance_output, _risk_output):
        return DecisionAgentOutput(
            agent_name="decision_partner_agent", summary="Accept.",
            next_recommended_route="founder_approval", recommended_decision="accept",
            required_actions=[], **common,
        )

    return AgentBundle(data_finance=finance, risk_compliance=risk, decision_partner=decision)


def test_ab_run_keeps_old_snapshot_and_new_run_uses_published_rr005(monkeypatch, tmp_path) -> None:
    client = isolated_client(monkeypatch, tmp_path)
    monkeypatch.setattr(api.providers, "agent_bundle", deterministic_agents)
    active = client.get("/configuration/governance-rules").json()

    before = api.run_case(
        api.RunCaseRequest(case_id="demo_001"),
        run_id="RUN-AB-BEFORE",
        actor_id="admin",
        actor_role="admin",
    )
    old_run_before_publish = api.get_persistence_store().get_run("RUN-AB-BEFORE")
    rules = active["rules_payload"]
    next(rule for rule in rules if rule["rule_id"] == "RR-005")["right_operand"] = 5_000_000_000
    published = client.put("/configuration/governance-rules", json={
        "base_version": active["version"],
        "change_note": "A/B raise threshold above the evidenced contract value",
        "rules": rules,
    })
    assert published.status_code == 200

    after = api.run_case(
        api.RunCaseRequest(case_id="demo_001"),
        run_id="RUN-AB-AFTER",
        actor_id="admin",
        actor_role="admin",
    )
    old_run_after_publish = api.get_persistence_store().get_run("RUN-AB-BEFORE")
    new_run = api.get_persistence_store().get_run("RUN-AB-AFTER")

    assert before.payload.status.terminal_state == "approval_pending"
    assert "major_financial_decision" in before.payload.zone_decision_dashboard.approval_panel["approval_reason_codes"]
    assert after.payload.status.terminal_state == "decision_ready"
    assert "major_financial_decision" not in after.payload.zone_decision_dashboard.approval_panel["approval_reason_codes"]
    assert old_run_after_publish["route_metadata"]["governance_rules_sha256"] == old_run_before_publish["route_metadata"]["governance_rules_sha256"]
    assert new_run["route_metadata"]["governance_rule_version"] == active["version"] + 1
    assert new_run["route_metadata"]["governance_rules_sha256"] != old_run_after_publish["route_metadata"]["governance_rules_sha256"]
    assert any(event.event_type == "governance_rules_loaded" for event in before.events)

    approval = client.post("/founder-approval", json={
        "run_id": "RUN-AB-BEFORE",
        "action": "approve_with_conditions",
        "note": "A/B audit smoke",
        "acted_by": "admin",
    })
    assert approval.status_code == 200
    assert client.get("/audit-events/export", params={"format": "json", "run_id": "RUN-AB-BEFORE"}).status_code == 200
    audit = client.get("/audit-events", params={"run_id": "RUN-AB-BEFORE"}).json()["items"]
    actions = {item["action"] for item in audit}
    assert {"workflow_run_started", "workflow_run_completed", "founder_approval_recorded"} <= actions
    actors_by_action = {item["action"]: item["actor_id"] for item in audit}
    assert actors_by_action["workflow_run_started"] == "admin"
    assert actors_by_action["founder_approval_recorded"] == "local-development"
    assert all(item["resource_id"] and item["trace_id"] for item in audit if item["resource_type"] == "workflow_run")
