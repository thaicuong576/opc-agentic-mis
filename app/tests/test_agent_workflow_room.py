from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ROOM_JS = ROOT / "frontend" / "rooms" / "agent-workflow-room.js"
ROOM_CSS = ROOT / "frontend" / "styles" / "rooms" / "agent-workflow-room.css"


def read_room_source() -> str:
    return ROOM_JS.read_text(encoding="utf-8")


def test_pipeline_has_exact_five_nodes_in_spec_order() -> None:
    source = read_room_source()
    labels = [
        "Evidence Gate",
        "Data & Finance Agent",
        "Risk & Compliance Agent",
        "Decision & Partner Agent",
        "Founder Approval Gate",
    ]
    positions = [source.index(f'label: "{label}"') for label in labels]

    assert positions == sorted(positions)
    assert source.count("{ key:") == 5
    assert 'rooms.agents = { render: renderRoom };' in source
    assert "renderPayloadAgentRoomLegacy" not in source


def test_room_uses_context_snapshot_and_context_actions_only() -> None:
    source = read_room_source()

    for required in (
        "context?.runtimeEvents",
        "context?.dashboardPayload",
        "context?.currentUser",
        "OPCMISRoomContext().actions.setRoom",
        "OPCMISRoomContext().actions.selectWorkflowNode",
        "OPCMISRoomContext().actions.filterRuntimeEvents",
        "OPCMISRoomContext().actions.exportRuntimeLog",
        "OPCMISRoomContext().actions.runCase",
    ):
        assert required in source

    assert "fetch(" not in source
    assert "liveState" not in source
    assert "window.render" not in source


def test_runtime_truth_guards_and_safe_failure_paths_are_present() -> None:
    source = read_room_source()

    for required in (
        "sequence_no",
        "event_id",
        "dedupeEvents",
        "eventsForNode",
        "need_more_data",
        "blocked",
        "failed",
        "skipped",
        "not_required",
        "Bổ sung dữ liệu",
        "Không tự động chạy lại",
        "Handoff chỉ hiển thị sau khi output",
        "Judge Viewer chỉ có quyền xem trace đã mask",
    ):
        assert required in source

    for forbidden in ("setInterval", "setTimeout", "heartbeat", "Agent thinking", "chain-of-thought"):
        assert forbidden not in source


def test_room_does_not_duplicate_founder_approval_form() -> None:
    source = read_room_source()

    assert "submitFounderApproval" not in source
    assert "approve_with_conditions" not in source
    assert "request_revision" not in source
    assert "Founder Gate" in source
    assert "Đang chờ quyết định tại Tổng quan hồ sơ" in source


def test_styles_are_room_namespaced_and_responsive() -> None:
    source = ROOM_CSS.read_text(encoding="utf-8")

    assert ".agents-room" in source
    assert ".agents-room-detail-grid" in source
    assert ".agents-room-side" in source
    assert "@media (max-width: 1279px)" in source
    assert "@media (max-width: 899px)" in source
    assert "@media (max-width: 560px)" in source
    assert ".rail" not in source


def run_renderer(fixture: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the room module smoke test")

    fixture_json = json.dumps(fixture, ensure_ascii=False)
    script = f"""
const fs = require('fs');
const vm = require('vm');
const window = {{ OPCMISRooms: {{}} }};
const source = fs.readFileSync({json.dumps(str(ROOM_JS))}, 'utf8');
vm.runInNewContext(source, {{ window, Intl, Date, Set, Number, String }});
const fixture = {fixture_json};
process.stdout.write(window.OPCMISRooms.agents.render(fixture));
"""
    result = subprocess.run(
        [node, "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def base_fixture() -> dict:
    return {
        "currentUser": {"role": "judge_viewer"},
        "selectedCaseId": "CASE-001",
        "selectedRunId": "RUN-001",
        "cases": [{"case_id": "CASE-001", "customer_name": "Khách hàng mẫu"}],
        "dashboardPayload": {
            "meta": {"case_id": "CASE-001"},
            "status": {
                "dashboard_status": "approval_pending",
                "terminal_state": "approval_pending",
                "readiness_status": "decision_ready",
            },
            "zone_input_data": {
                "intake_summary": {"operator_note": "Đã ghi nhận"},
                "matched_entities": {"customer": {"customer_id": "CUS-001"}},
                "data_health": {"missing_evidence": []},
            },
            "zone_agent_workflow": {
                "agents": [
                    {
                        "agent_name": "data_finance_agent",
                        "status": "completed",
                        "summary": "Finance output đã hoàn tất.",
                        "evidence_used": ["cashflow"],
                        "next_recommended_route": "risk_review",
                    }
                ],
                "gate_events": [{"gate_code": "RR-001", "message": "Rule đang được đánh giá", "severity": "high"}],
            },
            "zone_decision_dashboard": {
                "approval_panel": {
                    "approval_status": "pending_founder_approval",
                    "requires_human_approval": True,
                    "approval_reason_codes": ["high_risk"],
                },
                "decision_card": {"evidence_used": ["cashflow"]},
            },
        },
        "runtimeEvents": [
            {
                "sequence_no": 3,
                "run_id": "RUN-001",
                "timestamp": "2026-07-19T10:00:03+07:00",
                "event_type": "approval_triggered",
                "stage": "approval",
                "node_name": "approval",
                "status": "needs_founder",
                "label": "Founder gate triggered",
                "summary": "Founder review required.",
            },
            {
                "sequence_no": 1,
                "run_id": "RUN-001",
                "timestamp": "2026-07-19T10:00:01+07:00",
                "event_type": "agent_completed",
                "stage": "finance",
                "node_name": "finance",
                "status": "completed",
                "label": "Finance completed",
                "summary": "Finance output done.",
            },
            {
                "sequence_no": 1,
                "run_id": "RUN-001",
                "timestamp": "2026-07-19T10:00:01+07:00",
                "event_type": "agent_completed",
                "stage": "finance",
                "node_name": "finance",
                "status": "completed",
                "label": "Duplicate finance event",
                "summary": "Should not render twice.",
            },
            {
                "sequence_no": 2,
                "run_id": "RUN-001",
                "timestamp": "2026-07-19T10:00:02+07:00",
                "event_type": "agent_started",
                "stage": "risk",
                "node_name": "risk",
                "status": "running",
                "label": "Risk started",
                "summary": "Risk review is running.",
                "evidence_refs": ["alerts"],
            },
        ],
        "actions": {},
    }


def test_renderer_orders_pipeline_and_deduplicates_runtime_events() -> None:
    html = run_renderer(base_fixture())

    labels = [
        "Evidence Gate",
        "Data &amp; Finance Agent",
        "Risk &amp; Compliance Agent",
        "Decision &amp; Partner Agent",
        "Founder Approval Gate",
    ]
    positions = [html.index(label) for label in labels]

    assert positions == sorted(positions)
    assert "3 event đã ghi nhận" in html
    assert "Duplicate finance event" not in html
    assert "Risk started" in html
    assert "Founder gate triggered" in html
    assert "Chờ Founder" in html


def test_renderer_routes_need_more_data_without_completing_downstream_nodes() -> None:
    fixture = base_fixture()
    fixture["currentUser"] = {"role": "admin"}
    fixture["dashboardPayload"]["status"] = {
        "dashboard_status": "need_more_data",
        "terminal_state": "need_more_data",
        "readiness_status": "need_more_data",
    }
    fixture["dashboardPayload"]["zone_input_data"]["data_health"] = {
        "missing_evidence": ["supplier_confirmation", "contract_scan"]
    }
    fixture["dashboardPayload"]["zone_agent_workflow"]["agents"] = []
    fixture["runtimeEvents"] = [
        {
            "sequence_no": 1,
            "event_type": "readiness_blocked",
            "stage": "package",
            "status": "blocked",
            "label": "Evidence gate blocked",
            "summary": "Required evidence is missing.",
        }
    ]

    html = run_renderer(fixture)

    assert "Cần thêm dữ liệu" in html
    assert "Bổ sung dữ liệu" in html
    assert "chưa tạo Decision Card hoàn tất" in html
    assert "Data &amp; Finance Agent" in html
    assert "Chưa nhận handoff từ node trước." in html
    assert "Chạy lại hồ sơ" not in html


def test_renderer_hides_retry_from_judge_and_allows_it_for_admin() -> None:
    fixture = base_fixture()
    fixture["dashboardPayload"]["status"] = {
        "dashboard_status": "decision_ready",
        "terminal_state": "decision_ready",
    }
    fixture["runtimeEvents"] = [
        {
            "sequence_no": 1,
            "event_type": "readiness_blocked",
            "stage": "package",
            "status": "failed",
            "label": "Evidence gate failed",
            "summary": "Runtime stopped safely.",
        }
    ]

    judge_html = run_renderer(fixture)
    fixture["currentUser"] = {"role": "admin"}
    admin_html = run_renderer(fixture)

    assert "Judge Viewer chỉ có quyền xem trace đã mask." in judge_html
    assert "Chạy lại hồ sơ" not in judge_html
    assert "Chạy lại hồ sơ" in admin_html
