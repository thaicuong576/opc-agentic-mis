from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ROOM_JS = ROOT / "frontend" / "rooms" / "revision-composer.js"
ROOM_CSS = ROOT / "frontend" / "styles" / "rooms" / "revision-composer.css"
INPUT_CONTROLLER = ROOT / "frontend" / "app" / "controllers" / "input-controller.js"


def render(state: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required")
    script = r"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const state = JSON.parse(process.argv[2]);
const window = {};
vm.runInNewContext(source, { window, Intl, Number, String, Array, Object });
process.stdout.write(window.OPCMISRevisionComposer.render(state));
"""
    result = subprocess.run(
        [node, "-e", script, str(ROOM_JS), json.dumps(state, ensure_ascii=False)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def render_conversation(state: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required")
    script = r"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const state = JSON.parse(process.argv[2]);
const window = {};
vm.runInNewContext(source, { window, Intl, Number, String, Array, Object, Set });
process.stdout.write(window.OPCMISRevisionComposer.renderConversation(state));
"""
    result = subprocess.run(
        [node, "-e", script, str(ROOM_JS), json.dumps(state, ensure_ascii=False)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_composer_renders_confirmed_before_after_and_affected_agents() -> None:
    html = render(
        {
            "status": "awaiting_founder_changes",
            "supported_changes": [
                {
                    "change_type": "payment_change",
                    "fields": ["payment_terms"],
                    "affected_from": "finance",
                }
            ],
            "facts": {"payment_terms": "Net 30"},
            "changes": [
                {
                    "change_type": "payment_change",
                    "field": "payment_terms",
                    "before": "Net 30",
                    "after": "Net 60",
                    "unit": "text",
                    "source_refs": ["FOUNDER-CONFIRMED"],
                }
            ],
            "impact_plan": {
                "earliest_stage": "finance",
                "stages_to_run": ["finance", "risk", "decision"],
            },
            "valid": True,
        }
    )

    assert "Tối đa" not in html
    assert "Net 30" in html and "Net 60" in html
    assert "Data &amp; Finance Agent" in html
    assert "Risk &amp; Compliance Agent" in html
    assert "Decision &amp; Partner Agent" in html
    assert "data-revision-confirm" in html


def test_composer_disables_confirmation_until_preview_is_valid() -> None:
    html = render(
        {
            "status": "awaiting_founder_changes",
            "supported_changes": [],
            "facts": {},
            "changes": [],
            "impact_plan": None,
            "valid": False,
        }
    )

    assert "data-revision-confirm" in html
    assert "disabled" in html
    assert "data-revision-add" not in html


def test_composer_renders_more_than_two_changes_and_prevents_duplicate_fields() -> None:
    source = (
        ROOT / "frontend" / "app" / "controllers" / "revision-controller.js"
    ).read_text(encoding="utf-8")
    html = render(
        {
            "status": "awaiting_founder_changes",
            "supported_changes": [
                {
                    "change_type": "payment_change",
                    "fields": ["payment_terms", "payment_delay_days"],
                    "affected_from": "finance",
                },
                {
                    "change_type": "scope_change",
                    "fields": ["province_count"],
                    "affected_from": "finance",
                },
            ],
            "facts": {
                "payment_terms": "Net 30",
                "payment_delay_days": 0,
                "province_count": 10,
            },
            "changes": [
                {"change_type": "payment_change", "field": "payment_terms", "before": "Net 30", "after": "Net 60", "unit": "text", "source_refs": ["FOUNDER"]},
                {"change_type": "payment_change", "field": "payment_delay_days", "before": 0, "after": 30, "unit": "days", "source_refs": ["FOUNDER"]},
                {"change_type": "scope_change", "field": "province_count", "before": 10, "after": 20, "unit": "count", "source_refs": ["FOUNDER"]},
            ],
            "impact_plan": None,
            "valid": False,
        }
    )

    assert "Dữ kiện 3" in html
    assert "max_changes" not in source
    assert "duplicate" in source.lower()


def test_case_reload_restores_persisted_upload_or_founder_revision() -> None:
    source = INPUT_CONTROLLER.read_text(encoding="utf-8")

    assert "data.revision_candidate" in source
    assert "openUploadRevisionCandidate" in source
    assert "data.revision_composer" in source
    assert "openRevisionComposer" in source


def test_conversation_shows_chat_and_agent_confirmed_before_after() -> None:
    html = render_conversation(
        {
            "conversation_id": "RCONV-001",
            "status": "ready",
            "messages": [
                {
                    "role": "founder",
                    "content": "Đổi thanh toán thành Net 60.",
                },
                {
                    "role": "decision_agent",
                    "content": "Xác nhận đổi Net 30 thành Net 60?",
                },
            ],
            "interpretation": {
                "summary": "Điều khoản thanh toán thay đổi.",
                "changes": [
                    {
                        "field": "payment_terms",
                        "before": "Net 30",
                        "after": "Net 60",
                    }
                ],
                "impact_plan": {
                    "stages_to_run": ["finance", "risk", "decision"],
                },
            },
            "draft_message": "",
            "busy": False,
        }
    )

    assert "Founder" in html and "Decision Agent" in html
    assert "Net 30" in html and "Net 60" in html
    assert "data-revision-conversation-confirm" in html
    assert "data-revision-conversation-manual" in html


def test_upload_candidate_explains_document_and_business_impact_before_rerun() -> None:
    html = render(
        {
            "status": "upload_candidate_ready",
            "supported_changes": [
                {
                    "change_type": "payment_change",
                    "fields": ["payment_terms"],
                    "affected_from": "finance",
                }
            ],
            "facts": {"payment_terms": "Net 30"},
            "changes": [
                {
                    "change_type": "payment_change",
                    "field": "payment_terms",
                    "before": "Net 30",
                    "after": "Net 60",
                    "unit": "text",
                    "source_refs": ["EVD-UPLOAD-001"],
                }
            ],
            "document_diff": {
                "added": ["Phu_luc_hop_dong_v2.docx"],
                "removed": ["Phu_luc_hop_dong_v1.docx"],
                "retained": ["Ho_so_doanh_nghiep.pdf"],
            },
            "impact_explanation": (
                "Hồ sơ mới làm thay đổi 1 dữ kiện nghiệp vụ; "
                "3 agent cần đánh giá lại từ finance."
            ),
            "impact_plan": {
                "earliest_stage": "finance",
                "stages_to_run": ["finance", "risk", "decision"],
            },
            "valid": True,
        }
    )

    assert "Phu_luc_hop_dong_v2.docx" in html
    assert "Phu_luc_hop_dong_v1.docx" in html
    assert "Hồ sơ mới làm thay đổi 1 dữ kiện nghiệp vụ" in html
    assert html.index("Phu_luc_hop_dong_v2.docx") < html.index("Net 30")


def test_upload_confirmation_sends_candidate_intake_identity() -> None:
    source = (
        ROOT / "frontend" / "app" / "controllers" / "revision-controller.js"
    ).read_text(encoding="utf-8")

    assert "candidate_intake_id: composer.candidate_intake_id" in source
    assert "document_diff: candidate.document_diff" in source


def test_evidence_only_upload_still_requires_agent_rerun() -> None:
    html = render(
        {
            "status": "upload_candidate_ready",
            "supported_changes": [
                {
                    "change_type": "evidence_change",
                    "fields": ["dossier_version"],
                    "affected_from": "finance",
                }
            ],
            "facts": {},
            "changes": [
                {
                    "change_type": "evidence_change",
                    "field": "dossier_version",
                    "before": "INTAKE-V1",
                    "after": "INTAKE-V2",
                    "unit": "version",
                    "source_refs": ["INTAKE-V2"],
                }
            ],
            "document_diff": {
                "added": ["supporting-note.pdf"],
                "removed": [],
                "retained": ["contract.pdf"],
            },
            "impact_explanation": (
                "Phiên bản hồ sơ mới cần được đánh giá lại từ Finance."
            ),
            "impact_plan": {
                "earliest_stage": "finance",
                "stages_to_run": ["finance", "risk", "decision"],
            },
            "no_material_change": False,
            "valid": True,
            "busy": False,
        }
    )
    source = (
        ROOT / "frontend" / "app" / "controllers" / "revision-controller.js"
    ).read_text(encoding="utf-8")

    assert "Data &amp; Finance Agent" in html
    assert "Risk &amp; Compliance Agent" in html
    assert "Decision &amp; Partner Agent" in html
    assert "dossier_version" not in html
    assert "evidence_change" not in html
    assert "data-revision-confirm disabled" not in html
    assert "runConfirmedRevisionStream" in source


def test_revision_runtime_starts_a_durable_run_then_polls_persisted_events() -> None:
    source = (ROOT / "frontend" / "app" / "controllers" / "runtime-controller.js").read_text(encoding="utf-8")

    assert "/revisions/${encodeURIComponent(revisionId)}/run`" in source
    assert "await followPersistedRun(started.run_id, controller.signal);" in source
    assert "liveState.selectedOverviewKey = caseId;" in source
    assert "liveState.workflowRuns = [];" in source
    assert "refreshCompletedCaseProjection" in source
    assert "/decision-reports" in source


def test_live_revision_does_not_hydrate_the_previous_run_or_close_an_open_drawer() -> None:
    app_source = (ROOT / "frontend" / "app" / "app.js").read_text(encoding="utf-8")
    approval_source = (ROOT / "frontend" / "app" / "controllers" / "approval-controller.js").read_text(encoding="utf-8")
    report_source = (ROOT / "frontend" / "rooms" / "decision-report-room.js").read_text(encoding="utf-8")

    assert "if (liveState.running) return;" in app_source
    assert "!liveState.decisionDrawerOpen" in approval_source
    assert "window.liveState.decisionDrawerOpen = key" in report_source
