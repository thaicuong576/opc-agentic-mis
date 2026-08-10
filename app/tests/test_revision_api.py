from __future__ import annotations

from threading import Event, Thread
from time import sleep

from fastapi.testclient import TestClient

from backend.api.app import app
from backend.api.routers import revisions
from backend.api.services.revision_operations import unrelated_revision_scope_reason
from backend.api.services.workflow_execution import persisted_upload_revision_candidate
from opc_mis.artifacts import FinanceAssessment, RiskAssessment
from opc_mis.case_revisions import FactChange, route_impact
from opc_mis.persistence import get_persistence_store, reset_persistence_store
from opc_mis.revision_conversation import RevisionInterpretation


def _configure(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "false")
    reset_persistence_store()
    return TestClient(app)


def _seed_case(
    client: TestClient,
    *,
    with_parent_artifacts: bool = True,
) -> tuple[str, str]:
    response = client.post(
        "/cases",
        json={
            "case_title": "An Phu expansion",
            "request_type": "commercial_assessment",
            "requested_action": "assess_opportunity",
        },
    )
    assert response.status_code == 200
    case_id = response.json()["case_submission_id"]
    store = get_persistence_store()
    store.create_case_revision(
        {
            "revision_id": "REV-BASELINE-001",
            "case_id": case_id,
            "revision_number": 1,
            "parent_revision_id": None,
            "source": "initial_upload",
            "status": "confirmed",
            "created_by": "admin",
            "created_at": "2026-07-30T09:00:00+07:00",
            "confirmed_at": "2026-07-30T09:00:00+07:00",
        }
    )
    store.save_fact_snapshot(
        {
            "revision_id": "REV-BASELINE-001",
            "case_id": case_id,
            "facts": {
                "payment_terms": "Net 30",
                "estimated_cost": 900_000_000,
                "location_scope": "Ho Chi Minh City",
            },
            "evidence_map": {
                "payment_terms": ["EVD-BASE-001"],
                "estimated_cost": ["09_CASHFLOW"],
                "location_scope": ["04_CONTRACTS"],
            },
            "created_at": "2026-07-30T09:00:00+07:00",
        }
    )
    if with_parent_artifacts:
        finance = FinanceAssessment(
            artifact_id=f"{case_id}:finance:v1",
            produced_by="test",
            evidence_refs=["09_CASHFLOW"],
            summary="Validated Finance Assessment.",
            calculation={"peak_funding_gap": 0},
        )
        risk = RiskAssessment(
            artifact_id=f"{case_id}:risk:v1",
            produced_by="test",
            evidence_refs=["13_RISK_RULES"],
            summary="Validated Risk Assessment.",
            payload={"risk_level": "medium"},
        )
        for versioned_artifact in (finance, risk):
            store.save_agent_artifact(
                {
                    "artifact_id": versioned_artifact.artifact_id,
                    "case_id": case_id,
                    "revision_id": "REV-BASELINE-001",
                    "run_id": "RUN-BASELINE-001",
                    "kind": versioned_artifact.kind,
                    "produced_by": versioned_artifact.produced_by,
                    "version": 1,
                    "supersedes_artifact_id": None,
                    "evidence_refs": versioned_artifact.evidence_refs,
                    "artifact_payload": versioned_artifact.model_dump(
                        mode="json"
                    ),
                    "created_at": "2026-07-30T09:00:00+07:00",
                }
            )
    return case_id, "REV-BASELINE-001"


def _payment_candidate(parent_revision_id: str) -> dict:
    return {
        "parent_revision_id": parent_revision_id,
        "source": "founder_revision",
        "changes": [
            {
                "change_type": "payment_change",
                "field": "payment_terms",
                "before": "Net 30",
                "after": "Net 60",
                "unit": "text",
                "source_refs": ["CRISIS-FOUNDER-001"],
            }
        ],
    }


def test_revision_conversation_rejects_explicit_foreign_customer_or_contract() -> None:
    intake = {"intake": {"customer_id": "CUS-005", "contract_id": "CON-004"}}

    foreign = unrelated_revision_scope_reason(
        message="Dời khoản thanh toán của CON-999 thêm 30 ngày.",
        confirmed_intake=intake,
    )
    current = unrelated_revision_scope_reason(
        message="Dời khoản thanh toán của CON-004 thêm 30 ngày.",
        confirmed_intake=intake,
    )

    assert foreign is not None
    assert "không thuộc hồ sơ đang mở" in foreign
    assert current is None


def _save_changed_confirmed_intake(
    case_id: str,
    *,
    confirmed_at: str = "2026-07-30T09:10:00+07:00",
    lifecycle_status: str = "candidate",
) -> None:
    get_persistence_store().save_confirmed_intake(
        {
            "confirmed_intake_id": "INTAKE-UPLOAD-002",
            "case_submission_id": case_id,
            "draft_id": "DRAFT-UPLOAD-002",
            "intake": {
                "case_id": case_id,
                "request_type": "commercial_assessment",
                "requested_action": "assess_opportunity",
                "customer_name": "An Phu",
                "opportunity_description": "Expansion",
                "payment_terms": "Net 60",
                "location_scope": "Ho Chi Minh City",
                "submission_channel": "document_upload",
                "attached_documents": ["DOC-UPDATED-001"],
            },
            "evidence_map": {
                "payment_terms": ["EVD-UPLOAD-PAYMENT-001"],
                "location_scope": ["EVD-BASE-SCOPE-001"],
            },
            "corrections": [],
            "lifecycle_status": lifecycle_status,
            "confirmed_by": "founder",
            "confirmed_at": confirmed_at,
        }
    )


def test_case_history_rehydrates_unconfirmed_upload_candidate(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    _save_changed_confirmed_intake(case_id)

    response = client.get(f"/cases/{case_id}")

    assert response.status_code == 200, response.text
    candidate = response.json()["revision_candidate"]
    assert candidate["candidate"]["parent_revision_id"] == parent_revision_id
    assert candidate["candidate"]["source"] == "new_document"
    assert candidate["candidate"]["changes"][0]["field"] == "payment_terms"
    assert candidate["impact_plan"]["earliest_stage"] == "finance"
    assert candidate["candidate_intake_id"] == "INTAKE-UPLOAD-002"
    assert candidate["document_diff"]["added"] == ["DOC-UPDATED-001"]


def test_evidence_blocked_case_exposes_same_case_resume_contract(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    store = get_persistence_store()
    # Existing finals data may retain intake_confirmed on the case row even
    # though the latest persisted run safely stopped at Evidence Gate.
    store.update_case_status(case_id, "intake_confirmed")
    store.create_run(
        {
            "run_id": "RUN-EVIDENCE-BLOCKED",
            "case_id": case_id,
            "trace_id": "TRACE-EVIDENCE-BLOCKED",
            "run_status": "need_more_data",
            "revision_id": parent_revision_id,
            "result_payload": {
                "status": {
                    "dashboard_status": "need_more_data",
                    "terminal_state": "need_more_data",
                }
            },
            "started_at": "2026-08-03T09:00:00+07:00",
            "finished_at": "2026-08-03T09:01:00+07:00",
        }
    )

    blocked = client.get(f"/cases/{case_id}")
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["intake_workflow"] == {
        "resume_available": True,
        "blocked_run_id": "RUN-EVIDENCE-BLOCKED",
        "supplement_received": False,
        "requires_renormalization": False,
        "resume_from": "evidence_gate",
    }

    store.update_case_status(case_id, "documents_uploaded")
    supplemented = client.get(f"/cases/{case_id}")
    assert supplemented.status_code == 200, supplemented.text
    assert supplemented.json()["intake_workflow"]["resume_available"] is True
    assert supplemented.json()["intake_workflow"]["supplement_received"] is True
    assert supplemented.json()["intake_workflow"]["requires_renormalization"] is True


def test_upload_candidate_does_not_replace_active_intake_until_confirmed(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    store = get_persistence_store()
    store.save_confirmed_intake(
        {
            "confirmed_intake_id": "INTAKE-ACTIVE-001",
            "case_submission_id": case_id,
            "draft_id": "DRAFT-ACTIVE-001",
            "intake": {
                "case_id": case_id,
                "request_type": "commercial_assessment",
                "requested_action": "assess_opportunity",
                "customer_name": "An Phu",
                "opportunity_description": "Expansion",
                "payment_terms": "Net 30",
                "location_scope": "Ho Chi Minh City",
                "submission_channel": "document_upload",
                "attached_documents": ["DOC-BASE-001"],
            },
            "evidence_map": {
                "payment_terms": ["EVD-BASE-001"],
                "location_scope": ["EVD-BASE-SCOPE-001"],
            },
            "corrections": [],
            "lifecycle_status": "active",
            "confirmed_by": "founder",
            "confirmed_at": "2026-07-30T09:01:00+07:00",
        }
    )
    _save_changed_confirmed_intake(case_id)

    history_before = client.get(f"/cases/{case_id}")

    assert history_before.status_code == 200, history_before.text
    assert (
        history_before.json()["confirmed_intake"]["intake"]["payment_terms"]
        == "Net 30"
    )
    upload_candidate = history_before.json()["revision_candidate"]
    assert upload_candidate["candidate_intake_id"] == "INTAKE-UPLOAD-002"
    assert upload_candidate["document_diff"] == {
        "added": ["DOC-UPDATED-001"],
        "removed": ["DOC-BASE-001"],
        "retained": [],
    }

    confirmed = client.post(
        f"/cases/{case_id}/revisions",
        json={
            "parent_revision_id": parent_revision_id,
            "source": "new_document",
            "candidate_intake_id": "INTAKE-UPLOAD-002",
            "changes": upload_candidate["candidate"]["changes"],
            "confirmed_by": "founder",
        },
    )

    assert confirmed.status_code == 200, confirmed.text
    assert (
        get_persistence_store()
        .latest_confirmed_intake(case_id)["intake"]["payment_terms"]
        == "Net 60"
    )
    assert get_persistence_store().latest_candidate_intake(case_id) is None


def test_post_run_upload_without_fact_delta_requires_evidence_rerun(
    monkeypatch,
    tmp_path,
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, _ = _seed_case(client)
    store = get_persistence_store()
    store.save_confirmed_intake(
        {
            "confirmed_intake_id": "INTAKE-ACTIVE-001",
            "case_submission_id": case_id,
            "draft_id": "DRAFT-ACTIVE-001",
            "intake": {
                "case_id": case_id,
                "request_type": "commercial_assessment",
                "requested_action": "assess_opportunity",
                "customer_name": "An Phu",
                "opportunity_description": "Expansion",
                "payment_terms": "Net 30",
                "location_scope": "Ho Chi Minh City",
                "submission_channel": "document_upload",
                "attached_documents": ["DOC-BASE-001"],
            },
            "evidence_map": {"payment_terms": ["EVD-BASE-001"]},
            "corrections": [],
            "lifecycle_status": "active",
            "confirmed_by": "founder",
            "confirmed_at": "2026-07-30T09:01:00+07:00",
        }
    )
    store.save_confirmed_intake(
        {
            "confirmed_intake_id": "INTAKE-UPLOAD-SAME",
            "case_submission_id": case_id,
            "draft_id": "DRAFT-UPLOAD-SAME",
            "intake": {
                "case_id": case_id,
                "request_type": "commercial_assessment",
                "requested_action": "assess_opportunity",
                "customer_name": "An Phu",
                "opportunity_description": "Expansion",
                "payment_terms": "Net 30",
                "location_scope": "Ho Chi Minh City",
                "submission_channel": "document_upload",
                "attached_documents": ["DOC-BASE-001", "DOC-SUPPORT-002"],
            },
            "evidence_map": {"payment_terms": ["EVD-BASE-001"]},
            "corrections": [],
            "lifecycle_status": "candidate",
            "confirmed_by": "founder",
            "confirmed_at": "2026-07-30T09:10:00+07:00",
        }
    )

    history = client.get(f"/cases/{case_id}")

    assert history.status_code == 200
    assert history.json()["confirmed_intake"]["confirmed_intake_id"] == "INTAKE-ACTIVE-001"
    candidate = history.json()["revision_candidate"]
    assert candidate["candidate_intake_id"] == "INTAKE-UPLOAD-SAME"
    assert candidate["no_material_change"] is False
    assert candidate["candidate"]["changes"] == [
        {
            "change_type": "evidence_change",
            "field": "dossier_version",
            "before": "INTAKE-ACTIVE-001",
            "after": "INTAKE-UPLOAD-SAME",
            "unit": "version",
            "source_refs": ["INTAKE-UPLOAD-SAME"],
        }
    ]
    assert candidate["impact_plan"]["earliest_stage"] == "finance"
    assert candidate["document_diff"]["added"] == ["DOC-SUPPORT-002"]

    confirmed = client.post(
        f"/cases/{case_id}/revisions",
        json={
            "parent_revision_id": "REV-BASELINE-001",
            "source": "new_document",
            "candidate_intake_id": "INTAKE-UPLOAD-SAME",
            "changes": candidate["candidate"]["changes"],
            "confirmed_by": "founder",
        },
    )

    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["rerun_required"] is True
    assert len(store.revisions_for_case(case_id)) == 2
    assert store.latest_confirmed_intake(case_id)["confirmed_intake_id"] == "INTAKE-UPLOAD-SAME"
    assert store.latest_candidate_intake(case_id) is None


def test_baseline_run_refuses_unconfirmed_upload_change(monkeypatch, tmp_path) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, _ = _seed_case(client)
    _save_changed_confirmed_intake(case_id)

    response = client.post(f"/cases/{case_id}/run")

    assert response.status_code == 409
    assert response.json()["detail"]["error_code"] == "REVISION_CONFIRMATION_REQUIRED"


def test_duplicate_candidate_from_same_confirmed_draft_does_not_block_retry(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    created = client.post(
        "/cases",
        json={
            "case_title": "Duplicate confirmation regression",
            "request_type": "commercial_assessment",
            "requested_action": "assess_opportunity",
        },
    )
    case_id = created.json()["case_submission_id"]
    store = get_persistence_store()
    store.create_case_revision(
        {
            "revision_id": "REV-DUPLICATE-001",
            "case_id": case_id,
            "revision_number": 1,
            "parent_revision_id": None,
            "source": "initial_upload",
            "status": "confirmed",
            "created_by": "founder",
            "created_at": "2026-07-30T09:00:00+07:00",
            "confirmed_at": "2026-07-30T09:00:00+07:00",
        }
    )
    intake = {
        "case_id": case_id,
        "request_type": "commercial_assessment",
        "requested_action": "assess_opportunity",
        "customer_name": "An Phu",
        "opportunity_description": "Expansion",
        "payment_terms": "Net 30",
        "submission_channel": "document_upload",
        "attached_documents": ["DOC-BASE-001"],
    }
    evidence_map = {"payment_terms": ["EVD-BASE-001"]}
    for intake_id, lifecycle_status, confirmed_at in (
        ("INTAKE-ACTIVE-DUPLICATE", "active", "2026-07-30T09:01:00+07:00"),
        ("INTAKE-CANDIDATE-DUPLICATE", "candidate", "2026-07-30T09:02:00+07:00"),
    ):
        store.save_confirmed_intake(
            {
                "confirmed_intake_id": intake_id,
                "case_submission_id": case_id,
                "draft_id": "DRAFT-SAME-001",
                "intake": intake,
                "evidence_map": evidence_map,
                "corrections": [],
                "lifecycle_status": lifecycle_status,
                "confirmed_by": "founder",
                "confirmed_at": confirmed_at,
            }
        )

    assert (
        persisted_upload_revision_candidate(
            store,
            case_id,
            store.latest_confirmed_intake(case_id),
        )
        is None
    )


def test_case_history_rehydrates_pending_founder_revision_composer(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    store = get_persistence_store()
    store.create_run(
        {
            "run_id": "RUN-REQUEST-REVISION",
            "case_id": case_id,
            "trace_id": "TRACE-REQUEST-REVISION",
            "run_status": "approval_pending",
            "revision_id": parent_revision_id,
            "result_payload": {
                "status": {"approval_status": "revision_requested"},
                "zone_decision_dashboard": {
                    "decision_report": {"decision_version": 1}
                },
            },
            "started_at": "2026-07-30T09:05:00+07:00",
            "finished_at": "2026-07-30T09:06:00+07:00",
        }
    )

    response = client.get(f"/cases/{case_id}")

    assert response.status_code == 200, response.text
    composer = response.json()["revision_composer"]
    assert composer["case_id"] == case_id
    assert composer["parent_revision_id"] == parent_revision_id
    assert composer["decision_version"] == 1
    assert "max_changes" not in composer


def test_revision_candidate_preview_is_non_mutating(monkeypatch, tmp_path) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)

    response = client.post(
        f"/cases/{case_id}/revision-candidates",
        json=_payment_candidate(parent_revision_id),
    )

    assert response.status_code == 200, response.text
    assert response.json()["impact_plan"]["earliest_stage"] == "finance"
    assert response.json()["impact_plan"]["stages_to_run"] == [
        "finance",
        "risk",
        "decision",
    ]
    assert len(get_persistence_store().revisions_for_case(case_id)) == 1


def test_confirm_revision_appends_child_snapshot_and_history(monkeypatch, tmp_path) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)

    response = client.post(
        f"/cases/{case_id}/revisions",
        json={**_payment_candidate(parent_revision_id), "confirmed_by": "founder"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["revision"]["revision_number"] == 2
    assert body["revision"]["parent_revision_id"] == parent_revision_id
    assert body["fact_snapshot"]["payment_terms"] == "Net 60"
    assert body["impact_plan"]["earliest_stage"] == "finance"

    history = client.get(f"/cases/{case_id}/revisions")
    assert history.status_code == 200
    assert [item["revision_number"] for item in history.json()["items"]] == [2, 1]
    assert get_persistence_store().fact_snapshot(
        case_id, parent_revision_id
    )["facts"]["payment_terms"] == "Net 30"


def test_decision_report_history_and_version_endpoints(monkeypatch, tmp_path) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, revision_id = _seed_case(client)
    store = get_persistence_store()
    store.save_decision_report(
        {
            "report_id": f"{case_id}:decision-report:v1",
            "case_id": case_id,
            "revision_id": revision_id,
            "run_id": "RUN-001",
            "decision_version": 1,
            "report_payload": {
                "report_id": f"{case_id}:decision-report:v1",
                "case_id": case_id,
                "revision_id": revision_id,
                "decision_version": 1,
                "recommendation": "accept_with_conditions",
                "executive_rationale": "Evidence-backed recommendation.",
                "sections": [],
                "decisive_reasons": [],
                "required_conditions": [],
                "confidence": "high",
                "confidence_basis": "Validated sources.",
                "citations": [],
                "change_summary": [],
            },
            "created_at": "2026-07-30T09:05:00+07:00",
        }
    )

    history = client.get(f"/cases/{case_id}/decision-reports")
    version = client.get(f"/cases/{case_id}/decision-reports/1")

    assert history.status_code == 200
    assert history.json()["items"][0]["decision_version"] == 1
    assert version.status_code == 200
    assert version.json()["report_payload"]["recommendation"] == "accept_with_conditions"


def test_revision_conversation_persists_and_confirms_exactly_once(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    changes = [
        FactChange(
            change_type="payment_change",
            field="payment_terms",
            before="Net 30",
            after="Net 60",
            unit="text",
            source_refs=["FOUNDER-CONFIRMED:payment_terms"],
        ),
        FactChange(
            change_type="cost_change",
            field="estimated_cost",
            before=900_000_000,
            after=1_050_000_000,
            unit="VND",
            source_refs=["FOUNDER-CONFIRMED:estimated_cost"],
        ),
        FactChange(
            change_type="scope_change",
            field="location_scope",
            before="Ho Chi Minh City",
            after="Ho Chi Minh City + Da Nang",
            unit="text",
            source_refs=["FOUNDER-CONFIRMED:location_scope"],
        ),
    ]

    class Interpreter:
        @staticmethod
        def interpret(**_kwargs):
            return RevisionInterpretation(
                status="ready",
                agent_message="Xác nhận ba thay đổi trước khi đánh giá lại?",
                public_narration="Tôi đang đối chiếu yêu cầu với dữ kiện hiện tại.",
                summary="Ba dữ kiện thay đổi.",
                changes=changes,
                impact_plan=route_impact(changes),
            )

    monkeypatch.setattr(
        revisions, "DecisionRevisionInterpreter", lambda: Interpreter()
    )
    get_persistence_store().create_run(
        {
            "run_id": "RUN-REVISION-CONVERSATION",
            "case_id": case_id,
            "trace_id": "TRACE-REVISION-CONVERSATION",
            "run_status": "approval_pending",
            "revision_id": parent_revision_id,
            "result_payload": {},
            "started_at": "2026-07-30T09:05:00+07:00",
            "finished_at": "2026-07-30T09:06:00+07:00",
        }
    )

    started = client.post(
        f"/cases/{case_id}/revision-conversations",
        json={
            "message": "Đổi Net 60, chi phí 1,05 tỷ và thêm Đà Nẵng.",
            "run_id": "RUN-REVISION-CONVERSATION",
        },
    )

    assert started.status_code == 200, started.text
    conversation = started.json()
    assert conversation["status"] == "ready"
    assert len(conversation["messages"]) == 2
    conversation_id = conversation["conversation_id"]

    reloaded = client.get(
        f"/cases/{case_id}/revision-conversations/{conversation_id}"
    )
    first_confirm = client.post(
        f"/cases/{case_id}/revision-conversations/{conversation_id}/confirm"
    )
    second_confirm = client.post(
        f"/cases/{case_id}/revision-conversations/{conversation_id}/confirm"
    )

    assert reloaded.status_code == 200
    assert first_confirm.status_code == 200, first_confirm.text
    assert second_confirm.status_code == 200, second_confirm.text
    assert first_confirm.json()["revision"]["parent_revision_id"] == parent_revision_id
    assert len(first_confirm.json()["fact_deltas"]) == 3
    assert second_confirm.json()["idempotent_replay"] is True
    assert len(get_persistence_store().revisions_for_case(case_id)) == 2
    terminal_texts = [
        event.get("terminal_text")
        for event in get_persistence_store().events_for_run(
            "RUN-REVISION-CONVERSATION"
        )
        if event.get("terminal_text")
    ]
    assert any("đối chiếu" in text.lower() for text in terminal_texts)
    assert any("xác nhận" in text.lower() for text in terminal_texts)


def test_post_approval_conversation_creates_v2_without_mutating_v1_approval(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    change = FactChange(
        change_type="payment_change",
        field="payment_terms",
        before="Net 30",
        after="Net 60",
        unit="text",
        source_refs=["FOUNDER-CONFIRMED:payment_terms"],
    )

    class Interpreter:
        @staticmethod
        def interpret(**_kwargs):
            return RevisionInterpretation(
                status="ready",
                agent_message="Xác nhận đổi điều khoản thanh toán?",
                public_narration="Đang đối chiếu với quyết định đã duyệt.",
                summary="Một dữ kiện thay đổi.",
                changes=[change],
                impact_plan=route_impact([change]),
            )

    monkeypatch.setattr(revisions, "DecisionRevisionInterpreter", lambda: Interpreter())
    store = get_persistence_store()
    approved_payload = {
        "status": {
            "approval_status": "approved_with_conditions",
            "terminal_state": "decision_ready",
        }
    }
    store.create_run({
        "run_id": "RUN-APPROVED-V1",
        "case_id": case_id,
        "trace_id": "TRACE-APPROVED-V1",
        "run_status": "decision_ready",
        "revision_id": parent_revision_id,
        "result_payload": approved_payload,
        "started_at": "2026-08-04T09:00:00+07:00",
        "finished_at": "2026-08-04T09:01:00+07:00",
    })
    store.save_approval_action({
        "run_id": "RUN-APPROVED-V1",
        "action": "approve_with_conditions",
        "note": "Approved V1",
        "acted_by": "founder",
        "acted_at": "2026-08-04T09:01:00+07:00",
        "decision_version": 1,
    })

    started = client.post(
        f"/cases/{case_id}/revision-conversations",
        json={"message": "Đổi sang Net 60", "run_id": "RUN-APPROVED-V1"},
    )
    confirmed = client.post(
        f"/cases/{case_id}/revision-conversations/{started.json()['conversation_id']}/confirm"
    )

    assert started.status_code == 200, started.text
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["revision"]["revision_number"] == 2
    assert confirmed.json()["revision"]["case_id"] == case_id
    unchanged_run = store.get_run("RUN-APPROVED-V1")
    assert unchanged_run["result_payload"] == approved_payload
    approval_history = store.approval_actions_for_run("RUN-APPROVED-V1")
    assert [(item["action"], item["decision_version"]) for item in approval_history] == [
        ("approve_with_conditions", 1)
    ]


def test_revision_conversation_rejects_a_run_from_another_case(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    get_persistence_store().create_run({
        "run_id": "RUN-OTHER-CASE",
        "case_id": "CASE-OTHER",
        "trace_id": "TRACE-OTHER-CASE",
        "run_status": "decision_ready",
        "revision_id": parent_revision_id,
        "result_payload": {"status": {"approval_status": "approved_with_conditions"}},
        "started_at": "2026-08-04T09:00:00+07:00",
        "finished_at": "2026-08-04T09:01:00+07:00",
    })

    response = client.post(
        f"/cases/{case_id}/revision-conversations",
        json={"message": "Đổi sang Net 60", "run_id": "RUN-OTHER-CASE"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Run does not belong to this case."


def test_confirmed_revision_can_start_the_selective_runner(monkeypatch, tmp_path) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    child = client.post(
        f"/cases/{case_id}/revisions",
        json={**_payment_candidate(parent_revision_id), "confirmed_by": "founder"},
    ).json()["revision"]
    called = Event()
    captured = {}

    def fake_run_revision_case(**kwargs):
        captured.update(kwargs)
        called.set()

    monkeypatch.setattr(revisions, "_execute_revision", fake_run_revision_case)

    response = client.post(
        f"/cases/{case_id}/revisions/{child['revision_id']}/run"
    )

    assert response.status_code == 202, response.text
    assert called.wait(timeout=2)
    assert captured["case_id"] == case_id
    assert captured["revision_id"] == child["revision_id"]
    assert response.json()["run_id"].startswith("RUN-")


def test_async_revision_failure_keeps_a_queryable_failed_run(
    monkeypatch,
    tmp_path,
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    child = client.post(
        f"/cases/{case_id}/revisions",
        json={**_payment_candidate(parent_revision_id), "confirmed_by": "founder"},
    ).json()["revision"]
    failed = Event()

    def fail_before_runner_creates_run(**_kwargs):
        failed.set()
        raise RuntimeError("pre-hydration failure")

    monkeypatch.setattr(
        revisions,
        "_execute_revision",
        fail_before_runner_creates_run,
    )

    started = client.post(
        f"/cases/{case_id}/revisions/{child['revision_id']}/run"
    )

    assert started.status_code == 202
    assert failed.wait(timeout=2)
    for _ in range(100):
        response = client.get(f"/runs/{started.json()['run_id']}")
        if response.status_code == 200 and response.json()["run_status"] == "failed":
            break
        sleep(0.01)
    assert response.status_code == 200
    assert response.json()["run_status"] == "failed"
    assert response.json()["payload"]["error_code"] == "REVISION_WORKFLOW_FAILED"


def test_duplicate_revision_run_request_reuses_the_durable_run(
    monkeypatch,
    tmp_path,
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    child = client.post(
        f"/cases/{case_id}/revisions",
        json={**_payment_candidate(parent_revision_id), "confirmed_by": "founder"},
    ).json()["revision"]
    started = Event()
    release = Event()
    calls = []

    def held_runner(**kwargs):
        calls.append(kwargs["run_id"])
        started.set()
        release.wait(timeout=2)

    monkeypatch.setattr(revisions, "_execute_revision", held_runner)

    first = client.post(f"/cases/{case_id}/revisions/{child['revision_id']}/run")
    assert started.wait(timeout=2)
    second = client.post(f"/cases/{case_id}/revisions/{child['revision_id']}/run")
    release.set()

    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json()["run_id"] == first.json()["run_id"]
    assert second.json()["idempotent_replay"] is True
    assert calls == [first.json()["run_id"]]


def test_stream_request_reuses_an_existing_revision_run(
    monkeypatch,
    tmp_path,
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    child = client.post(
        f"/cases/{case_id}/revisions",
        json={**_payment_candidate(parent_revision_id), "confirmed_by": "founder"},
    ).json()["revision"]
    started = Event()
    release = Event()
    calls = []

    def held_runner(**kwargs):
        calls.append(kwargs["run_id"])
        started.set()
        release.wait(timeout=2)
        store = get_persistence_store()
        store.append_event(
            kwargs["run_id"],
            {
                "run_id": kwargs["run_id"],
                "trace_id": kwargs["trace_id"],
                "sequence_no": 1,
                "timestamp": "2026-07-30T09:10:00+07:00",
                "stage": "finance",
                "event_type": "late_finance_activity",
                "status": "completed",
                "summary": "Late persisted activity reached the reused stream.",
            },
        )
        store.finish_run(
            kwargs["run_id"],
            {
                "run_status": "completed",
                "result_payload": {"status": {"terminal_state": "approval_pending"}},
                "finished_at": "2026-07-30T09:10:01+07:00",
            },
        )

    monkeypatch.setattr(revisions, "_execute_revision", held_runner)
    first = client.post(f"/cases/{case_id}/revisions/{child['revision_id']}/run")
    assert started.wait(timeout=2)

    def release_worker() -> None:
        sleep(0.2)
        release.set()

    Thread(target=release_worker, daemon=True).start()
    with client.stream(
        "POST",
        f"/cases/{case_id}/revisions/{child['revision_id']}/run/stream",
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert response.headers["x-run-id"] == first.json()["run_id"]
    assert "event: run_reused" in body
    assert "event: late_finance_activity" in body
    assert "Late persisted activity reached the reused stream." in body
    assert "event: run_result" in body
    assert '"idempotent_replay": true' in body
    assert calls == [first.json()["run_id"]]


def test_revision_run_fails_before_202_when_parent_artifacts_are_missing(
    monkeypatch,
    tmp_path,
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(
        client,
        with_parent_artifacts=False,
    )
    child = client.post(
        f"/cases/{case_id}/revisions",
        json={
            **_payment_candidate(parent_revision_id),
            "confirmed_by": "founder",
        },
    ).json()["revision"]

    response = client.post(
        f"/cases/{case_id}/revisions/{child['revision_id']}/run"
    )

    assert response.status_code == 409
    assert "Finance and Risk assessments" in response.json()["detail"]


def test_confirmed_revision_stream_keeps_the_run_and_semantic_events_on_one_sse(
    monkeypatch, tmp_path
) -> None:
    client = _configure(monkeypatch, tmp_path)
    case_id, parent_revision_id = _seed_case(client)
    child = client.post(
        f"/cases/{case_id}/revisions",
        json={**_payment_candidate(parent_revision_id), "confirmed_by": "founder"},
    ).json()["revision"]

    class FakeResult:
        def model_dump(self, mode="json"):
            return {
                "run_id": "RUN-STREAM",
                "trace_id": "TRACE-STREAM",
                "payload": {"status": {"terminal_state": "approval_pending"}},
                "events": [],
            }

    def fake_run_revision_case(**kwargs):
        kwargs["event_sink"](
            {
                "run_id": kwargs["run_id"],
                "trace_id": kwargs["trace_id"],
                "sequence_no": 1,
                "stage": "finance",
                "event_type": "finance_activity",
                "status": "running",
                "summary": "Reading submitted cashflow evidence.",
            }
        )
        return FakeResult()

    monkeypatch.setattr(revisions, "_execute_revision", fake_run_revision_case)

    with client.stream(
        "POST",
        f"/cases/{case_id}/revisions/{child['revision_id']}/run/stream",
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert response.headers["x-run-id"].startswith("RUN-")
    assert "event: finance_activity" in body
    assert "Reading submitted cashflow evidence." in body
    assert "event: run_result" in body
