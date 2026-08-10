from __future__ import annotations

import copy
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.api import test_support as api
from backend.api.routers import revisions
from backend.api.services import normalization_operations
from opc_mis.case_revisions import FactChange, route_impact
from opc_mis.contracts import IntakeDraftPayload, NormalizedIntakeDraft
from opc_mis.persistence import get_persistence_store
from opc_mis.revision_conversation import RevisionInterpretation
from test_architecture_hardening import (
    configure_isolated_runtime,
    fake_normalize_case_submission,
    traced_decision_executor,
    traced_finance_executor,
    traced_risk_executor,
    traced_semifinal_agents,
)
from test_decision_report_room import _report


def _wait_for_report(
    client: TestClient,
    case_id: str,
    version: int,
    *,
    timeout: float = 6,
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/cases/{case_id}/decision-reports/{version}")
        if response.status_code == 200:
            return response.json()
        time.sleep(0.05)
    history = client.get(f"/cases/{case_id}").json()
    raise AssertionError(
        f"Decision Report V{version} was not persisted; "
        f"runs={history.get('runs')}"
    )


def _install_revision_runner(monkeypatch) -> None:
    def fake_run_revision_case(
        *,
        case_id,
        revision_id,
        run_id,
        trace_id,
        actor_id,
        actor_role,
        event_sink=None,
    ):
        store = get_persistence_store()
        revision = store.revision_for_case(case_id, revision_id)
        assert revision is not None
        version = int(revision["revision_number"])
        parent = store.decision_report_by_version(case_id, version - 1)
        assert parent is not None
        previous_report = parent["report_payload"]
        changes = store.fact_deltas(case_id, revision_id)
        for parent_artifact in store.artifacts_for_revision(
            case_id,
            revision["parent_revision_id"],
        ):
            if parent_artifact["kind"] not in {
                "finance_assessment",
                "risk_assessment",
            }:
                continue
            artifact_payload = copy.deepcopy(
                parent_artifact["artifact_payload"]
            )
            artifact_id = (
                f"{case_id}:{parent_artifact['kind']}:v{version}"
            )
            artifact_payload["artifact_id"] = artifact_id
            store.save_agent_artifact(
                {
                    "artifact_id": artifact_id,
                    "case_id": case_id,
                    "revision_id": revision_id,
                    "run_id": run_id,
                    "kind": parent_artifact["kind"],
                    "produced_by": parent_artifact["produced_by"],
                    "version": version,
                    "supersedes_artifact_id": parent_artifact["artifact_id"],
                    "evidence_refs": parent_artifact["evidence_refs"],
                    "artifact_payload": artifact_payload,
                    "created_at": "2026-07-30T12:00:00+07:00",
                }
            )
        report = copy.deepcopy(previous_report)
        report.update(
            {
                "report_id": f"{case_id}:decision-report:v{version}",
                "case_id": case_id,
                "revision_id": revision_id,
                "decision_version": version,
                "executive_rationale": (
                    f"Decision Agent đã đánh giá tác động của {len(changes)} "
                    f"dữ kiện được Founder xác nhận cho V{version}."
                ),
                "change_summary": [
                    {
                        **change,
                        "citation_ids": ["CIT-FINANCE-V2"],
                    }
                    for change in changes
                ],
            }
        )
        now = "2026-07-30T12:00:00+07:00"
        store.create_run(
            {
                "run_id": run_id,
                "case_id": case_id,
                "trace_id": trace_id,
                "run_status": "running",
                "revision_id": revision_id,
                "parent_run_id": parent.get("run_id"),
                "rerun_reason": ",".join(
                    change["change_type"] for change in changes
                ),
                "starting_stage": route_impact(
                    [FactChange.model_validate(change) for change in changes]
                ).earliest_stage,
                "started_at": now,
            }
        )
        event = {
            "event_id": f"EVT-{version}-DECISION",
            "run_id": run_id,
            "trace_id": trace_id,
            "sequence_no": 1,
            "stage": "decision",
            "event_type": "terminal_message_completed",
            "status": "completed",
            "summary": (
                f"Decision Agent đã tổng hợp Decision Report V{version} "
                "từ dữ kiện đã xác nhận."
            ),
            "message_id": f"MSG-DECISION-V{version}",
            "terminal_category": "agent",
            "terminal_text": (
                f"Decision Agent đã tổng hợp Decision Report V{version} "
                "từ dữ kiện đã xác nhận."
            ),
            "timestamp": now,
        }
        store.append_event(run_id, event)
        if event_sink is not None:
            event_sink(event)
        store.save_decision_report(
            {
                "report_id": report["report_id"],
                "case_id": case_id,
                "revision_id": revision_id,
                "run_id": run_id,
                "decision_version": version,
                "report_payload": report,
                "created_at": now,
            }
        )
        payload = {
            "meta": {
                "case_id": case_id,
                "run_id": run_id,
                "revision_id": revision_id,
            },
            "status": {
                "terminal_state": "approval_pending",
                "approval_status": "pending_founder_approval",
            },
            "zone_decision_dashboard": {"decision_report": report},
        }
        store.finish_run(
            run_id,
            {
                "run_status": "approval_pending",
                "result_payload": payload,
                "finished_at": now,
            },
        )
        store.update_case_status(case_id, "approval_pending")
        return SimpleNamespace(
            model_dump=lambda mode="json": {
                "run_id": run_id,
                "trace_id": trace_id,
                "payload": payload,
                "events": [event],
            }
        )

    monkeypatch.setattr(revisions, "_execute_revision", fake_run_revision_case)


def _decision_executor_with_report():
    base = traced_decision_executor()

    class Executor:
        def run(self, **kwargs):
            result = base.run(**kwargs)
            report = _report()
            report.update(
                {
                    "case_id": kwargs["case_package"].case_meta["case_id"],
                    "recommendation": "accept",
                    "required_conditions": [],
                }
            )
            report["decision_brief"].update(
                {
                    "funding_need": 0,
                    "risk_level": "medium",
                    "protective_condition": None,
                }
            )
            result.draft.payload["decision_report"] = report
            return result

    return Executor()


def _versioned_normalize_case_submission(
    case,
    documents,
    *,
    store,
    **_kwargs,
):
    version = store.next_draft_version(case.case_submission_id)
    evidence_id = documents[-1]["blocks"][0]["evidence_id"]
    draft = NormalizedIntakeDraft(
        draft_id=f"DRAFT-E2E-{version}",
        case_submission_id=case.case_submission_id,
        version=version,
        normalized_intake=IntakeDraftPayload(
            case_id="DEMO-004",
            request_type="opportunity_acceptance_review",
            requested_action="decide_go_to_contracting",
            customer_id="CUS-001",
            opportunity_id="OPP-001",
            estimated_contract_value=250_000_000,
            submission_channel="raw_document_flow",
            attached_documents=[
                document["filename"] for document in documents
            ],
        ),
        evidence_map={
            "customer_id": [documents[0]["blocks"][0]["evidence_id"]],
            "opportunity_id": [documents[0]["blocks"][0]["evidence_id"]],
            "estimated_contract_value": [
                documents[0]["blocks"][0]["evidence_id"]
            ],
            "payment_terms": [evidence_id],
        },
        missing_fields=[],
        confidence_flags=[],
        extraction_notes=["Updated dossier parsed successfully."],
        created_by_model="gpt-test-light",
        created_at=datetime.now(timezone.utc).astimezone(),
        status="needs_review",
    )
    store.save_draft(draft.model_dump())
    store.update_case_status(case.case_submission_id, "intake_review_required")
    return draft


def test_founder_case_survives_initial_run_chat_revision_and_uploaded_revision(
    monkeypatch,
    tmp_path,
) -> None:
    configure_isolated_runtime(monkeypatch, tmp_path)
    monkeypatch.setattr(
        normalization_operations,
        "normalize_case_submission",
        fake_normalize_case_submission,
    )
    monkeypatch.setattr(api.providers, "agent_bundle", traced_semifinal_agents)
    monkeypatch.setattr(
        api.providers,
        "finance_executor",
        traced_finance_executor,
    )
    monkeypatch.setattr(api.providers, "risk_executor", traced_risk_executor)
    monkeypatch.setattr(
        api.providers,
        "decision_executor",
        lambda: _decision_executor_with_report(),
    )
    client = TestClient(api.app)

    created = client.post(
        "/cases",
        json={
            "case_title": "Founder lifecycle V1-V3",
            "request_type": "opportunity_acceptance_review",
            "requested_action": "decide_go_to_contracting",
        },
    )
    assert created.status_code == 200, created.text
    case_id = created.json()["case_submission_id"]
    first_upload = client.post(
        f"/cases/{case_id}/documents",
        data={"document_role": "opportunity_brief"},
        files={
            "file": (
                "01_opportunity.txt",
                (
                    "Customer CUS-001 is linked to opportunity OPP-001. "
                    "Liên hiệp HTX Xanh đề nghị đánh giá."
                ).encode(),
                "text/plain",
            )
        },
    )
    assert first_upload.status_code == 200, first_upload.text
    first_document = first_upload.json()
    original = client.get(
        f"/cases/{case_id}/documents/{first_document['document_id']}/original"
    )
    assert original.status_code == 200
    assert b"CUS-001" in original.content

    review = client.get(f"/cases/{case_id}/security-review").json()
    preview = client.post(
        f"/cases/{case_id}/security-review/redaction-previews",
        json={"text": "Liên hiệp HTX Xanh"},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["occurrence_count"] == 1
    applied = client.post(
        f"/cases/{case_id}/security-review/redactions/by-text",
        json={
            "preview_id": preview.json()["preview_id"],
            "redaction_version_id": review["redaction_version_id"],
        },
    )
    assert applied.status_code == 200, applied.text
    confirmed_security = client.post(
        f"/cases/{case_id}/security-review/confirm",
        json={
            "redaction_version_id": applied.json()["redaction_version_id"],
            "manual_full_review_complete": True,
        },
    )
    assert confirmed_security.status_code == 200, confirmed_security.text

    normalized = client.post(f"/cases/{case_id}/normalize")
    assert normalized.status_code == 200, normalized.text
    confirmed = client.post(
        f"/cases/{case_id}/confirm-intake",
        json={"confirmed_by": "founder"},
    )
    assert confirmed.status_code == 200, confirmed.text
    initial_run = client.post(f"/cases/{case_id}/run")
    assert initial_run.status_code == 202, initial_run.text
    report_v1 = _wait_for_report(client, case_id, 1)
    assert report_v1["decision_version"] == 1
    replay_v1 = client.get(
        f"/runs/{initial_run.json()['run_id']}/events"
    )
    assert replay_v1.status_code == 200
    assert any(
        item["event_type"] == "terminal_message_completed"
        for item in replay_v1.json()["items"]
    )
    assert client.get(
        f"/cases/{case_id}/documents/{first_document['document_id']}/original"
    ).content == original.content

    changes_v2 = [
        FactChange(
            change_type="payment_change",
            field="payment_delay_days",
            before=0,
            after=30,
            unit="days",
            source_refs=["FOUNDER-CONFIRMED:payment_delay_days"],
        ),
        FactChange(
            change_type="cost_change",
            field="cost_change_vnd",
            before=0,
            after=150_000_000,
            unit="VND",
            source_refs=["FOUNDER-CONFIRMED:cost_change_vnd"],
        ),
        FactChange(
            change_type="deadline_change",
            field="deadline_change_days",
            before=0,
            after=10,
            unit="days",
            source_refs=["FOUNDER-CONFIRMED:deadline_change_days"],
        ),
    ]

    class Interpreter:
        @staticmethod
        def interpret(**_kwargs):
            return RevisionInterpretation(
                status="ready",
                agent_message="Xác nhận ba thay đổi này trước khi đánh giá lại?",
                public_narration=(
                    "Tôi đang đối chiếu yêu cầu với phiên bản đang có hiệu lực."
                ),
                summary="Ba dữ kiện được Founder yêu cầu thay đổi.",
                changes=changes_v2,
                impact_plan=route_impact(changes_v2),
            )

    monkeypatch.setattr(
        revisions,
        "DecisionRevisionInterpreter",
        lambda: Interpreter(),
    )
    conversation = client.post(
        f"/cases/{case_id}/revision-conversations",
        json={
            "message": (
                "Dời thanh toán 30 ngày, tăng chi phí 150 triệu "
                "và lùi tiến độ 10 ngày."
            ),
            "run_id": initial_run.json()["run_id"],
        },
    )
    assert conversation.status_code == 200, conversation.text
    assert len(conversation.json()["interpretation"]["changes"]) == 3
    confirmed_v2 = client.post(
        (
            f"/cases/{case_id}/revision-conversations/"
            f"{conversation.json()['conversation_id']}/confirm"
        )
    )
    assert confirmed_v2.status_code == 200, confirmed_v2.text
    revision_v2 = confirmed_v2.json()["revision"]

    _install_revision_runner(monkeypatch)
    rerun_v2 = client.post(
        f"/cases/{case_id}/revisions/{revision_v2['revision_id']}/run"
    )
    assert rerun_v2.status_code == 202, rerun_v2.text
    report_v2 = _wait_for_report(client, case_id, 2)
    assert report_v2["revision_id"] == revision_v2["revision_id"]
    assert len(report_v2["report_payload"]["change_summary"]) == 3

    second_upload = client.post(
        f"/cases/{case_id}/documents",
        data={"document_role": "contract"},
        files={
            "file": (
                "02_commercial_schedule_v2.txt",
                b"Updated commercial schedule: payment terms Net 60.",
                "text/plain",
            )
        },
    )
    assert second_upload.status_code == 200, second_upload.text
    second_document = second_upload.json()
    second_review = client.get(f"/cases/{case_id}/security-review").json()
    second_security_confirmed = client.post(
        f"/cases/{case_id}/security-review/confirm",
        json={
            "redaction_version_id": second_review["redaction_version_id"],
            "manual_full_review_complete": True,
        },
    )
    assert second_security_confirmed.status_code == 200
    monkeypatch.setattr(
        normalization_operations,
        "normalize_case_submission",
        _versioned_normalize_case_submission,
    )
    normalized_v3 = client.post(f"/cases/{case_id}/normalize")
    assert normalized_v3.status_code == 200, normalized_v3.text
    draft_v3 = normalized_v3.json()["draft"]
    updated_intake = {
        **draft_v3["normalized_intake"],
        "payment_terms": "Net 60",
        "attached_documents": [
            "01_opportunity.txt",
            "02_commercial_schedule_v2.txt",
        ],
    }
    evidence_id = second_document["blocks"][0]["evidence_id"]
    candidate_v3 = client.post(
        f"/cases/{case_id}/confirm-intake",
        json={
            "intake": updated_intake,
            "confirmed_by": "founder",
            "correction_reasons": {
                "payment_terms": (
                    "Founder confirmed the value shown in the uploaded schedule."
                )
            },
            "evidence_map": {
                **draft_v3["evidence_map"],
                "payment_terms": [evidence_id],
            },
        },
    )
    assert candidate_v3.status_code == 200, candidate_v3.text
    candidate = candidate_v3.json()["revision_candidate"]
    # The old dossier had no verified payment-term baseline. The uploaded
    # schedule establishes that fact through a full evidence refresh rather
    # than pretending an unknown value was a business delta.
    assert [change["field"] for change in candidate["candidate"]["changes"]] == [
        "dossier_version"
    ]
    assert "02_commercial_schedule_v2.txt" in candidate["document_diff"]["added"]
    active_before_v3 = client.get(f"/cases/{case_id}").json()[
        "confirmed_intake"
    ]
    assert active_before_v3["intake"].get("payment_terms") is None

    confirmed_v3 = client.post(
        f"/cases/{case_id}/revisions",
        json={
            **candidate["candidate"],
            "candidate_intake_id": candidate["candidate_intake_id"],
            "confirmed_by": "founder",
        },
    )
    assert confirmed_v3.status_code == 200, confirmed_v3.text
    revision_v3 = confirmed_v3.json()["revision"]
    rerun_v3 = client.post(
        f"/cases/{case_id}/revisions/{revision_v3['revision_id']}/run"
    )
    assert rerun_v3.status_code == 202, rerun_v3.text
    report_v3 = _wait_for_report(client, case_id, 3)
    assert report_v3["report_payload"]["decision_version"] == 3

    reloaded = client.get(f"/cases/{case_id}")
    reports = client.get(f"/cases/{case_id}/decision-reports")
    assert reloaded.status_code == 200
    assert (
        reloaded.json()["confirmed_intake"]["intake"]["payment_terms"]
        == "Net 60"
    )
    assert reloaded.json()["revision_candidate"] is None
    assert [
        item["decision_version"] for item in reports.json()["items"]
    ] == [3, 2, 1]
    latest_comparison = reports.json()["items"][0]["comparison"]
    assert [step["stage"] for step in latest_comparison["impact_steps"]] == [
        "founder_change", "finance", "risk", "decision"
    ]
    assert client.get(
        f"/cases/{case_id}/decision-reports/1"
    ).json()["report_payload"] == report_v1["report_payload"]
    assert client.get(
        f"/runs/{rerun_v3.json()['run_id']}/events"
    ).json()["items"][0]["terminal_text"].endswith(
        "từ dữ kiện đã xác nhận."
    )
