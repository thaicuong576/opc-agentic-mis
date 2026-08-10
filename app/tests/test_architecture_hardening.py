import json
import time
from datetime import datetime, timezone
from pathlib import Path

from backend.api.app import app
from backend.api import test_support as api
from backend.api.services import normalization_operations
from backend.api.services.runtime_exports import _safe_runtime_event_for_export, build_runtime_log_export
from backend.api.services.runtime_state import RUN_EVENTS, RUN_TRACE_IDS
from fastapi.testclient import TestClient

from opc_mis.contracts import (
    IntakeDraftPayload,
    NormalizationModelOutput,
    NormalizedIntakeDraft,
    RawCaseSubmission,
    SafeBusinessContext,
    SafeBusinessFact,
    SafeIntakePayload,
)
from opc_mis.agents.finance.production import ProductionFinanceResult
from opc_mis.agents.finance.events import FinanceAgentEvent
from opc_mis.agents.risk.events import RiskAgentEvent
from opc_mis.agents.decision.events import DecisionAgentEvent
from opc_mis.agents.finance.activity import FinanceActivityEvent
from opc_mis.agents.risk.activity import RiskActivityEvent
from opc_mis.agents.decision.activity import DecisionActivityEvent
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.intake_normalization import _restore_approved_context_tokens, normalize_case_submission
from opc_mis.model_routing import select_model_route
from opc_mis.persistence import get_persistence_store, reset_persistence_store
from opc_mis.runtime_trace import TraceRecorder, current_trace, trace_context
from opc_mis.graph import AgentBundle, safe_diagnostic_runtime_fields
from opc_mis.access_control import require_admin
from test_demo_runtime import build_semifinal_agents
from test_llm_agents import FakeClient


def test_graph_projects_only_safe_diagnostic_fields():
    projected = safe_diagnostic_runtime_fields({
        "diagnostic": {
            "error_id": "ERR-SAFE-001",
            "error_code": "FINANCE_PROVIDER_REQUEST_FAILED",
            "diagnostic_ref": "server-log:ERR-SAFE-001",
            "retryable": True,
            "attempt": 2,
            "exception_type": "RuntimeError",
            "stack": ["secret.py:1"],
            "provider_body": "never persist this",
        },
    })

    assert projected == {
        "error_id": "ERR-SAFE-001",
        "error_code": "FINANCE_PROVIDER_REQUEST_FAILED",
        "diagnostic_ref": "server-log:ERR-SAFE-001",
        "retryable": True,
        "attempt": 2,
    }


def test_runtime_log_export_keeps_diagnostic_correlation_without_server_details():
    exported = _safe_runtime_event_for_export(
        {
            "event_type": "terminal_error",
            "status": "blocked",
            "stage": "finance",
            "summary": "Finance provider request failed.",
            "error_id": "ERR-SAFE-002",
            "error_code": "FINANCE_PROVIDER_REQUEST_FAILED",
            "diagnostic_ref": "server-log:ERR-SAFE-002",
            "retryable": True,
            "attempt": 2,
            "exception_type": "TimeoutError",
            "stack": ["provider.py:9"],
        },
        decision_card_version="DEC-TEST",
    )

    assert exported["error_id"] == "ERR-SAFE-002"
    assert exported["error_code"] == "FINANCE_PROVIDER_REQUEST_FAILED"
    assert exported["diagnostic_ref"] == "server-log:ERR-SAFE-002"
    assert exported["retryable"] is True
    assert exported["attempt"] == 2
    assert "exception_type" not in exported
    assert "stack" not in exported


def configure_isolated_runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_DOCUMENT_STORAGE_PATH", str(tmp_path / "documents"))
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.delenv("OPC_ACCESS_CONTROL_ENABLED", raising=False)
    reset_persistence_store()
    RUN_EVENTS.clear()
    RUN_TRACE_IDS.clear()


def fake_normalize_case_submission(case, documents, *, store, client=None, **_kwargs):
    trace = current_trace()
    assert trace is not None
    trace.record_api_call(
        provider="openai",
        tool_or_endpoint="Responses API /responses",
        purpose="normalize_intake",
        input_reference="SafeIntakePayload:test",
        output_reference="schema:NormalizationModelOutput",
        status="completed",
        model="gpt-test-light",
        model_route="light_extract",
        reasoning_tier="low",
        estimated_complexity="low",
        estimated_risk_level="unknown",
    )
    draft = NormalizedIntakeDraft(
        draft_id="DRAFT-TEST-001",
        case_submission_id=case.case_submission_id,
        version=store.next_draft_version(case.case_submission_id),
        normalized_intake=IntakeDraftPayload(
            case_id="DEMO-004",
            request_type="opportunity_acceptance_review",
            requested_action="decide_go_to_contracting",
            customer_id="CUS-001",
            opportunity_id="OPP-001",
            estimated_contract_value=250_000_000,
            submission_channel="raw_document_flow",
            attached_documents=["opportunity_brief"],
            operator_note="Human review required before workflow.",
        ),
        evidence_map={
            "customer_id": [documents[0]["blocks"][0]["evidence_id"]],
            "opportunity_id": [documents[0]["blocks"][0]["evidence_id"]],
            "estimated_contract_value": [documents[0]["blocks"][0]["evidence_id"]],
        },
        missing_fields=[],
        confidence_flags=[],
        extraction_notes=["Text document parsed successfully."],
        created_by_model="gpt-test-light",
        created_at=datetime.now(timezone.utc).astimezone(),
        status="needs_review",
    )
    store.save_draft(draft.model_dump())
    store.update_case_status(case.case_submission_id, "intake_review_required")
    return draft


def traced_semifinal_agents():
    baseline = build_semifinal_agents()

    def record(purpose):
        trace = current_trace()
        assert trace is not None
        trace.record_api_call(
            provider="openai",
            tool_or_endpoint="Responses API /responses",
            purpose=purpose,
            input_reference=f"masked-input:{purpose}",
            output_reference=f"schema:{purpose}",
            status="completed",
            model="gpt-test",
            model_route="deep_decision" if purpose == "decision_synthesis" else "standard_analysis",
            reasoning_tier="high" if purpose == "decision_synthesis" else "standard",
            estimated_complexity="medium",
            estimated_risk_level="medium",
        )

    def finance(case_package):
        record("finance_analysis")
        return baseline.data_finance(case_package)

    def risk(case_package, finance_output):
        record("risk_analysis")
        return baseline.risk_compliance(case_package, finance_output)

    def decision(case_package, finance_output, risk_output):
        record("decision_synthesis")
        return baseline.decision_partner(case_package, finance_output, risk_output)

    return AgentBundle(
        data_finance=finance,
        risk_compliance=risk,
        decision_partner=decision,
    )


def traced_finance_executor():
    """Deterministic Finance seam for the raw-flow runtime contract test."""
    agents = traced_semifinal_agents()

    class Executor:
        def run(self, *, case_package, activity_sink=None, observability_sink=None, **_kwargs):
            output = agents.data_finance(case_package)
            assessment = FinanceAssessment(
                artifact_id=f"{case_package.case_meta['case_id']}:finance:v1",
                produced_by="test_finance_harness",
                evidence_refs=output.evidence_used,
                summary=output.summary,
                calculation={"peak_funding_gap": output.funding_need or 0, "lowest_cash_period": "2026-06"},
            )
            if activity_sink:
                activity_sink(FinanceActivityEvent(
                    activity_id="finance.assessment",
                    phase="assessment",
                    status="completed",
                    title="Tạo Finance Assessment",
                    summary="Finance Assessment đã được kiểm chứng và bàn giao cho Risk Agent.",
                    evidence_refs=assessment.evidence_refs,
                    result={"artifact_id": assessment.artifact_id},
                ))
            if observability_sink:
                observability_sink(FinanceAgentEvent(
                    kind="fact",
                    summary="Internal provider wait text must not cross the boundary.",
                    payload_ref="awaiting_model_turn",
                    metadata={"next_tool": "list_submission_documents"},
                ))
                observability_sink(FinanceAgentEvent(
                    kind="narration",
                    summary="Finance has enough evidence to create the assessment.",
                    evidence_refs=assessment.evidence_refs,
                    payload_ref="MSG-FIN-TEST",
                    metadata={"public_reasoning": {
                        "message_id": "MSG-FIN-TEST",
                        "stage": "finance",
                        "kind": "conclusion",
                        "text": "Finance has enough evidence to create the assessment.",
                        "evidence_refs": assessment.evidence_refs,
                        "confidence": "high",
                        "visibility": "operator",
                    }},
                ))
            return ProductionFinanceResult(finance_output=output, assessment=assessment)

    return Executor()


def traced_risk_executor():
    """Deterministic Risk seam for the raw-flow runtime contract test."""
    agents = traced_semifinal_agents()

    class Executor:
        def run(self, *, case_package, finance_assessment, activity_sink=None, observability_sink=None, **_kwargs):
            output = agents.risk_compliance(case_package, build_semifinal_agents().data_finance(case_package))
            assessment = RiskAssessment(
                artifact_id=f"{case_package.case_meta['case_id']}:risk:v1",
                produced_by="test_risk_harness",
                evidence_refs=[*output.evidence_used, *finance_assessment.evidence_refs],
                summary=output.summary,
                rule_codes=output.rule_hits,
                payload={"risk_level": output.risk_level, "risk_flags": output.risk_flags},
            )
            if activity_sink:
                activity_sink(RiskActivityEvent(
                    activity_id="risk.assessment", phase="assessment", status="completed",
                    title="Tạo Risk Assessment",
                    summary="Risk Assessment đã được kiểm chứng và bàn giao cho Decision Agent.",
                    evidence_refs=assessment.evidence_refs, result={"artifact_id": assessment.artifact_id},
                ))
            if observability_sink:
                observability_sink(RiskAgentEvent(
                    kind="narration",
                    summary="Risk controls are evidence-bound.",
                    evidence_refs=assessment.evidence_refs,
                    payload_ref="MSG-RISK-TEST",
                    metadata={"public_reasoning": {
                        "message_id": "MSG-RISK-TEST",
                        "stage": "risk",
                        "kind": "conclusion",
                        "text": "Risk controls are evidence-bound.",
                        "evidence_refs": assessment.evidence_refs,
                        "confidence": "high",
                        "visibility": "operator",
                    }},
                ))
            return type("RiskResult", (), {"risk_output": output, "assessment": assessment, "blocked_reason": None})()

    return Executor()


def traced_decision_executor():
    """Deterministic Decision seam for the raw-flow runtime contract test."""
    agents = traced_semifinal_agents()

    class Executor:
        def run(self, *, case_package, finance_assessment, risk_assessment, activity_sink=None, observability_sink=None, **_kwargs):
            output = agents.decision_partner(
                case_package,
                build_semifinal_agents().data_finance(case_package),
                build_semifinal_agents().risk_compliance(case_package, build_semifinal_agents().data_finance(case_package)),
            )
            draft = DecisionDraft(
                artifact_id=f"{case_package.case_meta['case_id']}:decision:v1",
                produced_by="test_decision_harness", evidence_refs=[*output.evidence_used, *finance_assessment.evidence_refs, *risk_assessment.evidence_refs],
                summary=output.summary, recommendation=output.recommended_decision,
            )
            if activity_sink:
                activity_sink(DecisionActivityEvent(
                    activity_id="decision.draft", phase="decision", status="completed",
                    title="Táº¡o Decision Draft", summary="Decision Draft Ä‘Ã£ Ä‘Æ°á»£c kiá»ƒm chá»©ng vÃ  bÃ n giao cho Founder Gate.",
                    evidence_refs=draft.evidence_refs, result={"artifact_id": draft.artifact_id},
                ))
            if observability_sink:
                observability_sink(DecisionAgentEvent(
                    kind="narration",
                    summary="Decision conditions are ready for Founder review.",
                    evidence_refs=draft.evidence_refs,
                    payload_ref="MSG-DEC-TEST",
                    metadata={"public_reasoning": {
                        "message_id": "MSG-DEC-TEST",
                        "stage": "decision",
                        "kind": "conclusion",
                        "text": "Decision conditions are ready for Founder review.",
                        "evidence_refs": draft.evidence_refs,
                        "confidence": "high",
                        "visibility": "operator",
                    }},
                ))
            return type("DecisionResult", (), {"decision_output": output, "draft": draft, "blocked_reason": None})()

    return Executor()


def test_raw_case_flow_persists_and_exports_submission_safe_trace(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    monkeypatch.setattr(normalization_operations, "normalize_case_submission", fake_normalize_case_submission)
    monkeypatch.setattr(api.providers, "agent_bundle", traced_semifinal_agents)
    monkeypatch.setattr(api.providers, "finance_executor", traced_finance_executor)
    monkeypatch.setattr(api.providers, "risk_executor", traced_risk_executor)
    monkeypatch.setattr(api.providers, "decision_executor", traced_decision_executor)
    client = TestClient(app)

    created = client.post(
        "/cases",
        json={
            "case_title": "Recurring support opportunity",
            "request_type": "opportunity_acceptance_review",
            "requested_action": "decide_go_to_contracting",
            "customer_hint": "Customer code appears in the opportunity brief",
            "operator_note": "Normalize this raw submission before running agents.",
        },
    )
    assert created.status_code == 200
    case_id = created.json()["case_submission_id"]

    uploaded = client.post(
        f"/cases/{case_id}/documents",
        data={"document_role": "opportunity_brief", "uploaded_by": "operator"},
        files={
            "file": (
                "opportunity.md",
                b"Customer CUS-001 is linked to opportunity OPP-001.",
                "text/markdown",
            )
        },
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["extraction_status"] == "extracted"

    security_review = client.get(f"/cases/{case_id}/security-review")
    assert security_review.status_code == 200
    security_confirmed = client.post(
        f"/cases/{case_id}/security-review/confirm",
        json={
            "redaction_version_id": security_review.json()["redaction_version_id"],
            "manual_full_review_complete": True,
        },
    )
    assert security_confirmed.status_code == 200

    normalized = client.post(f"/cases/{case_id}/normalize")
    assert normalized.status_code == 200
    assert normalized.json()["draft"]["normalized_intake"]["customer_id"] == "CUS-001"

    confirmed = client.post(
        f"/cases/{case_id}/confirm-intake",
        json={"confirmed_by": "operator"},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["intake"]["opportunity_id"] == "OPP-001"
    repeated_confirmation = client.post(
        f"/cases/{case_id}/confirm-intake",
        json={"confirmed_by": "operator"},
    )
    assert repeated_confirmation.status_code == 200
    assert (
        repeated_confirmation.json()["confirmed_intake_id"]
        == confirmed.json()["confirmed_intake_id"]
    )
    assert repeated_confirmation.json()["revision_candidate"] is None
    assert get_persistence_store().latest_candidate_intake(case_id) is None

    executed = client.post(f"/cases/{case_id}/run")
    assert executed.status_code == 202
    result = executed.json()
    assert result["trace_id"].startswith("TRACE-")
    run_id = result["run_id"]

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        completed = client.get(f"/runs/{run_id}")
        completed_payload = (completed.json().get("payload") or {}) if completed.status_code == 200 else {}
        if (
            completed.status_code == 200
            and completed_payload.get("status", {}).get("terminal_state")
            == "decision_ready"
        ):
            result = completed.json()
            break
        time.sleep(0.05)
    else:
        raise AssertionError("Background workflow did not reach decision_ready")

    RUN_EVENTS.clear()
    RUN_TRACE_IDS.clear()
    reset_persistence_store()

    persisted_events = client.get(f"/runs/{run_id}/events")
    assert persisted_events.status_code == 200
    assert any(
            item["event_type"] == "intake_confirmed"
        for item in persisted_events.json()["items"]
    )
    assert any(
        item["event_type"] == "finance_activity"
        and item.get("semantic_activity", {}).get("activity_id") == "finance.assessment"
        for item in persisted_events.json()["items"]
    )
    terminal_events = [
        item for item in persisted_events.json()["items"]
        if item["event_type"] == "terminal_message_completed"
    ]
    assert [item["message_id"] for item in terminal_events] == [
        "MSG-FIN-TEST",
        "MSG-RISK-TEST",
        "MSG-DEC-TEST",
    ]


    harness_status = next(
        item for item in persisted_events.json()["items"]
        if item["event_type"] == "terminal_status"
    )
    assert harness_status["terminal_category"] == "system"
    assert harness_status["terminal_text"] == (
        "Đang xác định bước tiếp theo trong phạm vi tool được phép."
    )
    assert "Internal provider wait text" not in str(harness_status)
    persisted_run = client.get(f"/runs/{run_id}")
    assert persisted_run.status_code == 200
    assert persisted_run.json()["payload"]["status"]["terminal_state"] == "decision_ready"
    case_list = client.get("/cases")
    assert case_list.status_code == 200
    listed_case = next(
        item
        for item in case_list.json()["items"]
        if item["case_submission_id"] == case_id
    )
    assert listed_case["latest_run"]["run_id"] == run_id

    exported = client.get(f"/runs/{run_id}/runtime-log")
    assert exported.status_code == 200
    log = exported.json()
    assert log["run_meta"]["trace_id"] == result["trace_id"]
    assert len(log["api_calls"]) == 4
    assert {item["model_route"] for item in log["api_calls"]} == {
        "light_extract",
        "standard_analysis",
        "deep_decision",
    }
    assert log["masking_summary"]["masking_policy_version"]
    assert isinstance(log["masked_fields"], list)
    assert all(
        {"field_type", "document_id", "masking_method", "policy_version"} <= set(item)
        for item in log["masked_fields"]
    )
    assert log["masking_summary"]["raw_payload_exclusion_applied"] is True
    assert "raw_fields_excluded_from_log" not in log["masking_summary"]
    assert "CUS-001" not in json.dumps(log)
    assert "OPENAI_API_KEY" not in json.dumps(log)
    assert "customer_name" not in json.dumps(log["run_meta"])
    assert log["run_meta"]["decision_version"].startswith("DEC-")
    assert log["trace"]
    assert {
        "agent_or_component", "input_source", "response_status",
        "validation_note", "human_approval_id",
    }.issubset(log["trace"][0])
    assert "raw@example.com" not in json.dumps(log)
    event_types = [item["event_type"] for item in log["trace"]]
    assert event_types.index("document_extracted") < event_types.index("normalize_intake")
    assert event_types.index("masking_completed") < event_types.index("normalize_intake")
    assert "founder_security_review_confirmed" in event_types
    assert "safe_content" not in json.dumps(log)
    assert "token_mapping" not in json.dumps(log)

    text_export = client.get(f"/runs/{run_id}/runtime-log.txt")
    assert text_export.status_code == 200
    assert text_export.content.startswith(b"\xef\xbb\xbf")
    assert "charset=utf-8" in text_export.headers["content-type"].lower()
    assert "MASKED_FIELDS" in text_export.text
    assert "NHẬT KÝ RUNTIME AN TOÀN" in text_export.text
    assert "Raw document text, token mapping và secrets" in text_export.text


def test_founder_correction_records_before_after_and_source_evidence(monkeypatch, tmp_path):
    """Dropping correction provenance must make a reloaded intake unverifiable."""
    configure_isolated_runtime(monkeypatch, tmp_path)
    monkeypatch.setattr(normalization_operations, "normalize_case_submission", fake_normalize_case_submission)
    client = TestClient(app)
    created = client.post(
        "/cases",
        json={
            "case_title": "Founder correction",
            "request_type": "opportunity_acceptance_review",
            "requested_action": "decide_go_to_contracting",
        },
    )
    case_id = created.json()["case_submission_id"]
    uploaded = client.post(
        f"/cases/{case_id}/documents",
        data={"document_role": "opportunity_brief"},
        files={"file": ("opportunity.md", b"Customer CUS-001 is linked to opportunity OPP-001.", "text/markdown")},
    ).json()
    review = client.get(f"/cases/{case_id}/security-review").json()
    client.post(
        f"/cases/{case_id}/security-review/confirm",
        json={
            "redaction_version_id": review["redaction_version_id"],
            "manual_full_review_complete": True,
        },
    )
    draft = client.post(f"/cases/{case_id}/normalize").json()["draft"]
    evidence_id = uploaded["blocks"][0]["evidence_id"]
    corrected = {
        **draft["normalized_intake"],
        "estimated_contract_value": 260_000_000,
    }

    response = client.post(
        f"/cases/{case_id}/confirm-intake",
        json={
            "intake": corrected,
            "confirmed_by": "founder",
            "correction_reasons": {
                "estimated_contract_value": "Founder corrected the extraction to match the original dossier.",
            },
            "evidence_map": {
                **draft["evidence_map"],
                "estimated_contract_value": [evidence_id],
            },
        },
    )

    assert response.status_code == 200
    correction = response.json()["corrections"][0]
    assert correction == {
        "field": "estimated_contract_value",
        "before": 250_000_000,
        "after": 260_000_000,
        "reason": "Founder corrected the extraction to match the original dossier.",
        "source_evidence_ids": [evidence_id],
        "edited_by": "founder",
        "edited_at": correction["edited_at"],
    }


def test_failed_run_history_remains_observable_without_dashboard_payload(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    store = get_persistence_store()
    store.create_run(
        {
            "run_id": "RUN-FAILED-HISTORY",
            "case_id": "CASE-FAILED-HISTORY",
            "trace_id": "TRACE-FAILED-HISTORY",
            "run_status": "running",
            "provider": "openai",
            "started_at": "2026-07-19T09:00:00+00:00",
        }
    )
    store.append_event(
        "RUN-FAILED-HISTORY",
        {
            "event_id": "EVT-FAILED-HISTORY",
            "run_id": "RUN-FAILED-HISTORY",
            "trace_id": "TRACE-FAILED-HISTORY",
            "sequence_no": 1,
            "timestamp": "2026-07-19T09:00:01+00:00",
            "event_type": "workflow_failed",
            "stage": "workflow",
            "status": "failed",
            "summary": "Workflow stopped because of a technical error; existing trace was preserved.",
            "masked_fields": [],
        },
    )
    store.finish_run(
        "RUN-FAILED-HISTORY",
        {
            "run_status": "failed",
            "provider": "openai",
            "finished_at": "2026-07-19T09:00:01+00:00",
        },
    )

    response = TestClient(app).get("/runs/RUN-FAILED-HISTORY")

    assert response.status_code == 200
    assert response.json()["payload"] in (None, {})
    assert response.json()["run_status"] == "failed"
    assert response.json()["events"][0]["event_type"] == "workflow_failed"


def test_access_control_separates_admin_and_judge_viewer(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-secret")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-secret")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "admin-user")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "admin-password")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge-user")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "judge-password")
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/demo-cases").status_code == 401
    login = client.post(
        "/auth/login",
        json={"username": "judge-user", "password": "judge-password"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "judge_viewer"
    assert login.json()["access_token"] == "judge-secret"
    assert (
        client.post(
            "/auth/login",
            json={"username": "judge-user", "password": "wrong"},
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/demo-cases",
            headers={"Authorization": "Bearer judge-secret"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/cases",
            headers={"Authorization": "Bearer judge-secret"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/cases",
            headers={"Authorization": "Bearer judge-secret"},
            json={
                "case_title": "Blocked mutation",
                "request_type": "review",
                "requested_action": "review",
                "customer_hint": "customer",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/cases",
            headers={"Authorization": "Bearer admin-secret"},
            json={
                "case_title": "Allowed mutation",
                "request_type": "review",
                "requested_action": "review",
                "customer_hint": "customer",
            },
        ).status_code
        == 200
    )


def test_every_case_and_workflow_mutation_route_requires_admin() -> None:
    protected = {
        ("POST", "/configuration/governance-rules/validate"),
        ("PUT", "/configuration/governance-rules"),
        ("POST", "/run-case"),
        ("POST", "/run-case/stream"),
        ("POST", "/cases"),
        ("POST", "/cases/{case_id}/documents"),
        ("POST", "/cases/{case_id}/documents/{document_id}/retry-extraction"),
        ("POST", "/cases/{case_id}/security-review/redactions"),
        ("POST", "/cases/{case_id}/security-review/confirm"),
        ("POST", "/cases/{case_id}/security-review/defer"),
        ("POST", "/cases/{case_id}/normalize"),
        ("POST", "/cases/{case_id}/readiness"),
        ("POST", "/cases/{case_id}/normalize/retry"),
        ("POST", "/cases/{case_id}/confirm-intake"),
        ("POST", "/cases/{case_id}/run"),
        ("POST", "/cases/{case_id}/run/stream"),
        ("POST", "/cases/{case_id}/entity-resolution"),
        ("POST", "/cases/{case_id}/evidence-gate"),
        ("POST", "/founder-approval"),
    }
    def registered_routes(routes):
        for route in routes:
            nested_router = getattr(route, "original_router", None)
            if nested_router is not None:
                yield from registered_routes(nested_router.routes)
            else:
                yield route

    discovered = set()
    for route in registered_routes(app.routes):
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", set()) or set()
        if not path:
            continue
        for method in methods:
            key = (method, path)
            if key not in protected:
                continue
            discovered.add(key)
            dependencies = getattr(getattr(route, "dependant", None), "dependencies", [])
            assert any(getattr(dependency, "call", None) is require_admin for dependency in dependencies), key
    assert discovered == protected


def test_model_router_uses_task_ambiguity_risk_and_explainability():
    assert select_model_route("normalize_intake", ambiguity="low").model_route == "light_extract"
    assert select_model_route("normalize_intake", ambiguity="high").model_route == "standard_analysis"
    assert (
        select_model_route("risk_analysis", risk_level="high").model_route
        == "deep_decision"
    )
    decision = select_model_route(
        "decision_synthesis",
        risk_level="medium",
        explainability_required=True,
    )
    assert decision.model_route == "deep_decision"
    assert "explanation" in decision.route_reason.lower()


def test_openai_normalization_uses_light_route_and_records_evidence(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    monkeypatch.setenv("OPENAI_MODEL_LIGHT_EXTRACT", "gpt-light-extract-test")
    store = get_persistence_store()
    case = RawCaseSubmission(
        case_submission_id="CASE-NORMALIZE-001",
        case_title="Contract review",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_hint="CUS-005",
        operator_note="Review contract evidence.",
        created_by="operator",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    store.create_case(case.model_dump())
    model_output = NormalizationModelOutput(
        normalized_intake=IntakeDraftPayload(
            case_id="RAW-INTAKE-001",
            request_type="contract_acceptance_review",
            requested_action="decide_accept_or_conditional_accept",
            customer_id="CUS-005",
            contract_id="CON-004",
            attached_documents=["contract"],
        ),
        evidence_map={
            "customer_id": ["EVD-001-0001"],
            "contract_id": ["EVD-001-0001"],
        },
        missing_fields=["contract_id", "opportunity_id", "customer_id"],
        confidence_flags=["Identifiers are explicit in the contract."],
        extraction_notes=["Parsed a text document."],
    )
    client = FakeClient(model_output.model_dump())
    recorder = TraceRecorder()

    with trace_context(recorder):
        draft = normalize_case_submission(
            case,
            [
                {
                    "document_id": "DOC-001",
                    "filename": "contract.md",
                    "document_role": "contract",
                    "extraction_status": "extracted",
                    "extracted_text": "Customer CUS-005, contract CON-004.",
                    "blocks": [
                        {
                            "evidence_id": "EVD-001-0001",
                            "document_id": "DOC-001",
                            "content_type": "text",
                            "content": "Customer CUS-005, contract CON-004.",
                            "masked_preview": "Customer [MASKED_INTERNAL_ID], contract [MASKED_INTERNAL_ID].",
                            "sensitivity_class": "confidential",
                            "source_location": {"line_start": 1, "line_end": 1},
                        }
                    ],
                }
            ],
            store=store,
            client=client,
            safe_payload=SafeIntakePayload(
                safe_payload_version="safe-intake-v2",
                redaction_version_id="RED-NORMALIZE-001",
                case_reference="TOK-DAT-NORMALIZE",
                request_type="contract_acceptance_review",
                requested_action="decide_accept_or_conditional_accept",
                evidence_references=["EVD-001-0001"],
                safe_evidence_blocks=[{
                    "evidence_id": "EVD-001-0001",
                    "document_id": "DOC-001",
                    "filename": "contract.md",
                    "source_location": {"line_start": 1, "line_end": 1},
                    "safe_content": "Customer TOK-CUS-005, contract TOK-CON-004.",
                }],
            ),
            internal_token_mapping={"TOK-CUS-005": "CUS-005", "TOK-CON-004": "CON-004"},
        )

    assert draft.missing_fields == []
    assert draft.evidence_map["contract_id"] == ["EVD-001-0001"]
    assert client.responses.last_request["model"] == "gpt-light-extract-test"
    assert len(recorder.api_calls) == 1
    assert recorder.api_calls[0].purpose == "normalize_intake"
    assert recorder.api_calls[0].model_route == "light_extract"
    assert recorder.api_calls[0].input_reference == "SafeIntakePayload:RED-NORMALIZE-001"


def test_openai_normalization_only_receives_the_safe_intake_payload(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    store = get_persistence_store()
    case = RawCaseSubmission(
        case_submission_id="CASE-SAFE-001",
        case_title="Sensitive contract",
        request_type="RFQ",
        requested_action="review",
        created_by="operator",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    store.create_case(case.model_dump())
    output = NormalizationModelOutput(
        normalized_intake=IntakeDraftPayload(case_id="CASE-SAFE-001", request_type="RFQ", requested_action="review"),
        evidence_map={"case_id": ["EVD-SAFE-001"]},
    )
    client = FakeClient(output.model_dump())
    safe_payload = SafeIntakePayload(
        safe_payload_version="safe-intake-v2",
        redaction_version_id="RED-SAFE-001",
        case_reference="TOK-DAT-AAAA0001",
        request_type="RFQ",
        requested_action="review",
        structured_facts=[{"field": "customer_name", "value": "TOK-ORG-1234", "evidence_id": "EVD-SAFE-001"}],
        evidence_references=["EVD-SAFE-001"],
        safe_evidence_blocks=[{
            "evidence_id": "EVD-SAFE-001",
            "document_id": "DOC-SAFE-001",
            "filename": "safe.txt",
            "source_location": {"line_start": 1, "line_end": 1},
            "safe_content": "Customer TOK-ORG-1234; email TOK-EML-1234",
        }],
        policy_source={"policy_sha256": "policy-test"},
    )
    normalize_case_submission(
        case,
        [{"document_id": "DOC-SAFE-001", "document_role": "brief", "blocks": [{"evidence_id": "EVD-SAFE-001", "content": "Customer Minh Tam; email raw@example.com"}]}],
        store=store,
        client=client,
        safe_payload=safe_payload,
        internal_token_mapping={"TOK-ORG-1234": "Minh Tam"},
    )
    sent = client.responses.last_request["input"]
    assert "raw@example.com" not in sent
    assert "Customer Minh Tam" not in sent
    assert "TOK-ORG-1234" in sent
    assert "safe_business_context" in sent
    assert "safe_evidence_blocks" not in sent
    assert "safe_content" not in sent
    assert "token_mapping" not in sent


def test_duoc_an_khang_legacy_safe_token_restores_480m_after_openai_response(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    store = get_persistence_store()
    case = RawCaseSubmission(
        case_submission_id="CASE-DUOC-AN-KHANG",
        case_title="Dược An Khang gia hạn dịch vụ",
        request_type="contract_continuation_review",
        requested_action="decide_continue_or_extend_service",
        created_by="operator",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    store.create_case(case.model_dump())
    # Legacy review compatibility: v3 records may still reference a safe
    # value token; v4 emits only confidential bands and uses the private key.
    value_token = "TOK-CON-480M0001"
    customer_token = "TOK-ORG-ANKHANG1"
    safe_payload = SafeIntakePayload(
        safe_payload_version="safe-intake-v2",
        redaction_version_id="RED-DUOC-AN-KHANG",
        case_reference="TOK-DAT-DUOC",
        request_type="contract_continuation_review",
        requested_action="decide_continue_or_extend_service",
        evidence_references=["EVD-DAK-001", "EVD-DAK-002"],
        safe_evidence_blocks=[
            {
                "evidence_id": "EVD-DAK-001", "document_id": "DOC-DAK-001", "filename": "01_email_xac_nhan_gia_han.txt",
                "source_location": {"line_start": 1, "line_end": 4},
                "safe_content": f"Khách hàng: {customer_token}. Gia hạn tiếp nhận đơn hàng, theo dõi giao nhận và báo cáo vận hành trong 12 tháng từ 01/09/2026. Giá trị [CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M] {value_token}.",
            },
            {
                "evidence_id": "EVD-DAK-002", "document_id": "DOC-DAK-002", "filename": "04_ke_hoach_phi_va_nghiem_thu.xlsx",
                "source_location": {"sheet": "Kế hoạch", "cell_range": "B2:B5"},
                "safe_content": "Thanh toán theo tháng, trong 30 ngày sau nghiệm thu.",
            },
        ],
    )
    output = NormalizationModelOutput(
        normalized_intake=IntakeDraftPayload(
            request_type="contract_continuation_review",
            requested_action="decide_continue_or_extend_service",
            customer_name=customer_token,
            opportunity_description="Tiếp nhận đơn hàng, theo dõi giao nhận và báo cáo vận hành trong 12 tháng.",
            expected_start_date="2026-09-01",
            payment_terms="40.000.000 đồng/tháng, thanh toán trong 30 ngày sau nghiệm thu",
        ),
        evidence_map={
            "customer_name": ["EVD-DAK-001"], "request_type": ["EVD-DAK-001"],
            "requested_action": ["EVD-DAK-001"], "opportunity_description": ["EVD-DAK-001"],
            "estimated_contract_value": ["EVD-DAK-001"], "expected_start_date": ["EVD-DAK-001"],
            "payment_terms": ["EVD-DAK-002"],
        },
        safe_value_tokens={"estimated_contract_value": value_token},
    )
    client = FakeClient(output.model_dump())
    draft = normalize_case_submission(
        case,
        [{"document_role": "other", "blocks": [{"evidence_id": "EVD-DAK-001"}]}],
        store=store,
        client=client,
        safe_payload=safe_payload,
        internal_token_mapping={customer_token: "Dược An Khang", value_token: "480.000.000 đồng"},
    )
    assert draft.normalized_intake.customer_name == "Dược An Khang"
    assert draft.normalized_intake.estimated_contract_value == 480_000_000
    assert set(output.evidence_map).issubset(draft.evidence_map)
    sent = client.responses.last_request["input"]
    assert "Dược An Khang" not in sent and "480.000.000" not in sent
    assert "token_mapping" not in sent


def test_normalization_output_canonicalizes_numeric_safe_value_tokens_to_strings():
    """Regression: MiniMax may encode a safe token value as a JSON number."""
    output = NormalizationModelOutput.model_validate({
        "normalized_intake": {},
        "safe_value_tokens": {"schedule_total_vnd": 950000000},
    })

    assert output.safe_value_tokens == {"schedule_total_vnd": "950000000"}


def test_normalization_restores_approved_customer_name_token_with_evidence():
    """Regression: a model omission must not discard an approved safe identity fact."""
    payload = SafeIntakePayload(
        safe_payload_version="safe-intake-v2",
        redaction_version_id="RED-RESTORE-IDENTITY",
        case_reference="TOK-CASE-001",
        safe_business_context=SafeBusinessContext(policy_version="test", taxonomy_version="test", facts=[SafeBusinessFact(
            field="customer_name",
            value="TOK-ORG-RESTORE",
            evidence_id="EVD-IDENTITY-001",
            field_classification="restricted",
            transformation_method="tokenized",
        )]),
    )

    draft, evidence_map = _restore_approved_context_tokens(
        payload,
        IntakeDraftPayload(
            customer_name="Model guessed company",
            opportunity_description="Submitted scope.",
        ),
        {},
        {"TOK-ORG-RESTORE": "Approved Legal Company"},
    )

    assert draft.customer_name == "Approved Legal Company"
    assert evidence_map["customer_name"] == ["EVD-IDENTITY-001"]


def test_runtime_export_redacts_raw_identifier_secret_and_email_in_persisted_event(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    store = get_persistence_store()
    store.create_run({
        "run_id": "RUN-EXPORT-SCAN", "case_id": "CASE-RAW-001", "trace_id": "TRACE-EXPORT-SCAN",
        "run_status": "decision_ready", "provider": "openai", "started_at": "2026-07-20T10:00:00+07:00",
    })
    store.append_event("RUN-EXPORT-SCAN", {
        "run_id": "RUN-EXPORT-SCAN", "trace_id": "TRACE-EXPORT-SCAN", "span_id": "SPAN-1",
        "sequence_no": 1, "timestamp": "2026-07-20T10:00:00+07:00", "event_type": "validate",
        "stage": "security", "node_name": "Governance Gate", "label": "Validate", "status": "completed",
        "summary": "Checked CUS-001, raw@example.com and sk-abcdefghijklmnop.",
    })
    exported = build_runtime_log_export("RUN-EXPORT-SCAN").model_dump()
    dumped = json.dumps(exported)
    assert "CUS-001" not in dumped
    assert "raw@example.com" not in dumped
    assert "sk-abcdefghijklmnop" not in dumped
    assert "[MASKED_IDENTIFIER]" in dumped
    assert "[MASKED_EMAIL]" in dumped
    assert "[SECRET]" in dumped


def test_sqlite_schema_covers_required_persistence_entities(monkeypatch, tmp_path):
    configure_isolated_runtime(monkeypatch, tmp_path)
    store = get_persistence_store()
    with store._connect() as connection:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

    assert {
        "cases",
        "case_documents",
        "intake_drafts",
        "confirmed_intakes",
        "workflow_runs",
        "workflow_events",
        "agent_outputs",
        "decision_cards",
        "security_redaction_versions",
        "approval_actions",
        "api_calls",
    }.issubset(tables)


def test_supabase_migration_and_backend_selector_cover_deployment_contract(
    monkeypatch,
    tmp_path,
):
    configure_isolated_runtime(monkeypatch, tmp_path)
    migration = (
        Path(__file__).resolve().parents[1]
        / "infra"
        / "supabase"
        / "migrations"
        / "001_opc_mis_runtime.sql"
    ).read_text(encoding="utf-8")
    for table in (
        "cases",
        "case_documents",
        "intake_drafts",
        "confirmed_intakes",
        "workflow_runs",
        "workflow_events",
        "agent_outputs",
        "decision_cards",
        "approval_actions",
    ):
        assert f"public.{table}" in migration
    assert "case-documents" in migration
    assert "runtime-exports" in migration
    assert "judge_viewer" in migration
    assert "enable row level security" in migration

    monkeypatch.setenv("PERSISTENCE_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-role-test")
    reset_persistence_store()

    store = get_persistence_store()

    assert store.__class__.__name__ == "SupabasePersistenceStore"
    assert store.client.url == "https://example.supabase.co"


def test_real_openai_sample_runtime_log_is_submission_safe():
    sample_path = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "sample_runtime_logs"
        / "openai_raw_case_success.json"
    )
    sample = json.loads(sample_path.read_text(encoding="utf-8-sig"))
    serialized = json.dumps(sample)

    assert set(sample) == {"run_meta", "trace", "api_calls", "masking_summary"}
    assert sample["run_meta"]["provider"] == "openai"
    assert sample["run_meta"]["terminal_state"] == "decision_ready"
    assert sample["run_meta"]["trace_id"].startswith("TRACE-")
    assert len(sample["api_calls"]) == 4
    assert {call["purpose"] for call in sample["api_calls"]} == {
        "normalize_intake",
        "finance_analysis",
        "risk_analysis",
        "decision_synthesis",
    }
    assert all(call["status"] == "completed" for call in sample["api_calls"])
    assert all(
        event["span_id"] and event.get("parent_span_id") is not None
        for event in sample["trace"][1:]
    )
    assert sample["masking_summary"]["masked_identifier_count"] >= 1
    assert "customer_id" in sample["masking_summary"]["masked_fields"]
    assert "CUS-001" not in serialized
    assert "OPP-001" not in serialized
    assert "OPENAI_API_KEY" not in serialized
