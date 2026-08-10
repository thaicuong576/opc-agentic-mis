from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ROOM_JS = ROOT / "frontend" / "rooms" / "agent-workflow-console.js"
ROOM_CSS = ROOT / "frontend" / "styles" / "rooms" / "agent-workflow-console.css"
TERMINAL_JS = ROOT / "frontend" / "rooms" / "agent-terminal.js"


def test_spec_47_console_module_exists() -> None:
    assert ROOM_JS.exists()
    assert ROOM_CSS.exists()


def test_spec_47_layout_contract_is_declared() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    for marker in (
        "Evidence Gate",
        "Data & Finance Agent",
        "Risk & Compliance Agent",
        "Decision & Partner Agent",
        "Founder Approval Gate",
            "renderPipeline",
            "renderConsole",
            "renderCompletionBanner",
            "Execution transcript theo thứ tự thực thi",
    ):
        assert marker in source

    for forbidden in (
        "raw thinking",
        "chain-of-thought",
        "raw prompt",
        "setInterval",
        "typing animation",
        "onclick=",
        "onchange=",
        "oninput=",
    ):
        assert forbidden not in source.lower()


def render_room(context: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for room renderer tests")
    script = r"""
const fs = require("fs");
const vm = require("vm");
const terminalSource = fs.readFileSync(process.argv[3], "utf8");
const source = fs.readFileSync(process.argv[1], "utf8");
const context = JSON.parse(process.argv[2]);
const window = { OPCMISRooms: {} };
vm.runInNewContext(terminalSource, { window, Intl, Date, Set, Map, Number, String });
vm.runInNewContext(source, { window, Intl, Date, Set, Map, Number, String });
process.stdout.write(window.OPCMISRooms.agents.render(context));
"""
    result = subprocess.run(
        [node, "-e", script, str(ROOM_JS), json.dumps(context, ensure_ascii=False), str(TERMINAL_JS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_terminal_and_existing_transcript_share_a_split_below_full_width_pipeline() -> None:
    html = render_room(base_context())

    pipeline_position = html.index("workflow-console__pipeline-section")
    split_position = html.index("workflow-console__activity-split")
    terminal_position = html.index("agent-terminal", split_position)
    transcript_position = html.index("workflow-console__console", split_position)

    assert pipeline_position < split_position
    assert 'data-runtime-pipeline-panel' in html
    assert split_position < terminal_position < transcript_position
    assert html.count("HOẠT ĐỘNG AI VÀ HỆ THỐNG") == 1


def test_active_workflow_case_wins_over_a_stale_intake_or_dashboard() -> None:
    """A revision run must never display the dossier from its prior V1 view."""

    context = base_context()
    context["selectedCaseId"] = "CASE-002"
    context["selectedRunId"] = "RUN-OTHER-001"
    context["rawDraft"] = {"case_submission_id": "CASE-001"}
    context["rawConfirmedIntake"] = {"case_submission_id": "CASE-001"}
    context["dashboardPayload"]["meta"]["case_id"] = "CASE-001"

    html = render_room(context)

    assert '<option value="CASE-002" data-run-id="RUN-OTHER-001" selected>' in html
    assert '<option value="CASE-001" data-run-id="RUN-LIVE-001" selected>' not in html


def test_backend_gate_nodes_use_a_friendly_business_view_without_terminal_or_technical_filters() -> None:
    evidence_context = base_context()
    evidence_context["selectedWorkflowNode"] = "evidence_gate"
    evidence_html = render_room(evidence_context)

    assert "workflow-console__gate-view" in evidence_html
    assert "Kiểm tra hồ sơ đầu vào" in evidence_html
    assert "agent-terminal" not in evidence_html
    assert "workflow-console__filters" not in evidence_html
    assert "CASE PACKAGE BUILT" not in evidence_html

    approval_context = base_context()
    approval_context["selectedWorkflowNode"] = "approval"
    approval_html = render_room(approval_context)

    assert "workflow-console__gate-view" in approval_html
    assert "Quyết định của Founder" in approval_html
    assert "agent-terminal" not in approval_html
    assert "workflow-console__filters" not in approval_html
    assert "APPROVAL NOT REQUIRED" not in approval_html


def test_pending_founder_gate_does_not_claim_a_decision_was_already_recorded() -> None:
    context = base_context("approval_pending")
    context["selectedWorkflowNode"] = "approval"
    context["dashboardPayload"]["zone_decision_dashboard"]["approval_panel"] = {
        "approval_status": "pending_founder_approval",
        "requires_human_approval": True,
    }
    context["runtimeEvents"].extend(
        [
            runtime_event(
                11,
                "decision_report_finalized",
                "decision_card",
                "completed",
                "Decision Report v2 finalized.",
            ),
            runtime_event(
                12,
                "founder_approval_requested",
                "approval",
                "pending",
                "Decision Report v2 is ready for Founder review.",
            ),
        ]
    )

    html = render_room(context)

    assert "Báo cáo quyết định đã sẵn sàng" in html
    assert "Chờ Founder xem xét" in html
    assert "Đã ghi nhận quyết định" not in html


def runtime_event(
    sequence: int,
    event_type: str,
    stage: str,
    status: str,
    summary: str,
    **extra: object,
) -> dict:
    return {
        "run_id": "RUN-LIVE-001",
        "trace_id": "TRACE-MASKED",
        "span_id": f"SPAN-{sequence}",
        "sequence_no": sequence,
        "timestamp": f"2026-07-19T10:00:{sequence:02d}+07:00",
        "event_type": event_type,
        "stage": stage,
        "node_name": stage,
        "label": event_type.replace("_", " ").title(),
        "status": status,
        "summary": summary,
        **extra,
    }


def base_context(status: str = "decision_ready") -> dict:
    return {
        "currentUser": {"role": "admin"},
        "selectedCaseId": "CASE-001",
        "selectedRunId": "RUN-LIVE-001",
        "workflowRuns": [
            {
                "run_id": "RUN-LIVE-001",
                "run_status": status,
                "started_at": "2026-07-19T10:00:01+07:00",
                "finished_at": "2026-07-19T10:00:10+07:00",
            },
            {
                "run_id": "RUN-HISTORY-001",
                "run_status": "need_more_data",
                "started_at": "2026-07-18T10:00:01+07:00",
            },
        ],
        "cases": [
            {
                "case_id": "CASE-001",
                "case_title": "Hồ sơ hiện tại",
                "latest_run": {"run_id": "RUN-LIVE-001"},
            },
            {
                "case_id": "CASE-002",
                "case_title": "Hồ sơ khác",
                "latest_run": {"run_id": "RUN-OTHER-001"},
            },
        ],
        "selectedWorkflowNode": "all",
        "runtimeEventFilter": "all",
        "runtimeEventSearch": "",
        "runtimeConnectionStatus": "replay",
        "runtimeHasLiveEvent": False,
        "runtimeAutoScroll": True,
        "runtimeRunning": False,
        "dashboardPayload": {
            "meta": {"case_id": "CASE-001"},
            "status": {
                "dashboard_status": status,
                "terminal_state": status,
                "readiness_status": "decision_ready",
            },
            "zone_input_data": {"data_health": {"missing_evidence": []}},
            "zone_agent_workflow": {
                "agents": [
                    {
                        "agent_name": "data_finance_agent",
                        "status": "completed",
                        "summary": "Finance completed safely.",
                        "reasoning_summary": {
                            "objective": "Evaluate cashflow capacity",
                            "evidence_reviewed": ["EVD-MASKED-1"],
                            "checks_performed": ["reserve gap"],
                            "key_findings": ["Funding buffer is limited"],
                            "limitations": ["No September forecast"],
                            "result_status": "completed",
                            "next_route": "risk",
                        },
                    },
                    {"agent_name": "risk_compliance_agent", "status": "completed", "summary": "Risk completed."},
                    {"agent_name": "decision_partner_agent", "status": "completed", "summary": "Decision completed."},
                ],
            },
            "zone_decision_dashboard": {
                "approval_panel": {"approval_status": "not_required", "requires_human_approval": False}
            },
        },
        "runtimeEvents": [
            runtime_event(1, "evidence_gate_started", "evidence_gate", "running", "Evidence gate started."),
            runtime_event(2, "case_package_built", "evidence_gate", "completed", "CasePackage persisted.", output_reference="CasePackage"),
            runtime_event(3, "finance_started", "finance", "running", "Finance received CasePackage.", input_reference="CasePackage"),
            runtime_event(4, "openai_call_completed", "finance", "completed", "Structured finance analysis completed.", openai_used=True, model_route="standard_analysis"),
            runtime_event(5, "finance_completed", "finance", "completed", "Finance output saved.", output_reference="FinanceAgentOutput", masked_fields=["customer_id"]),
            runtime_event(6, "risk_started", "risk", "running", "Risk received FinanceAgentOutput.", input_reference="CasePackage+FinanceAgentOutput"),
            runtime_event(7, "risk_completed", "risk", "completed", "Risk output saved."),
            runtime_event(8, "decision_started", "decision", "running", "Decision received upstream outputs.", input_reference="FinanceAgentOutput+RiskAgentOutput"),
            runtime_event(9, "decision_completed", "decision", "completed", "Decision output saved."),
            runtime_event(10, "approval_not_required", "approval", "completed", "Founder approval is not required."),
        ],
        "actions": {},
    }


def test_pipeline_states_and_connectors_follow_observed_events() -> None:
    html = render_room(base_context())
    labels = [
        "Evidence Gate",
        "Data &amp; Finance Agent",
        "Risk &amp; Compliance Agent",
        "Decision &amp; Partner Agent",
        "Founder Approval Gate",
    ]
    positions = [html.index(label) for label in labels]
    assert positions == sorted(positions)
    assert html.count("workflow-console__node is-completed") == 4
    assert "workflow-console__node is-not_required" in html
    # Founder Gate is explicitly not required, so there is no observed handoff into it.
    assert html.count("workflow-console__connector is-complete") == 3


def test_selective_revision_presents_reused_finance_as_inherited_not_executed() -> None:
    context = base_context("approval_pending")
    context["selectedWorkflowNode"] = "finance"
    context["runtimeEvents"] = [
        runtime_event(
            1,
            "evidence_gate_revision_reused",
            "evidence_gate",
            "completed",
            "Evidence Gate retained its validated parent scope.",
        ),
        runtime_event(
            2,
            "finance_revision_reused",
            "finance",
            "completed",
            "Finance retained its validated parent artifact.",
            execution_mode="reused",
            artifact_kind="finance_assessment",
            rerun_starting_stage="risk",
        ),
        runtime_event(
            3,
            "risk_revision_completed",
            "risk",
            "completed",
            "Risk completed for revision 2.",
            execution_mode="executed",
        ),
        runtime_event(
            4,
            "decision_revision_completed",
            "decision",
            "completed",
            "Decision completed for revision 2.",
            execution_mode="executed",
        ),
        runtime_event(
            5,
            "founder_approval_requested",
            "approval",
            "pending",
            "Decision Report v2 is ready for Founder review.",
        ),
    ]

    html = render_room(context)

    assert "workflow-console__node is-reused is-selected" in html
    assert "Kế thừa kết quả" in html
    assert "Không chạy lại trong phiên bản này" in html
    assert "Kế thừa Finance Assessment" in html
    assert "Thay đổi lần này bắt đầu từ Risk Agent" in html
    assert "Chưa có hoạt động terminal cho node này." not in html
    assert "Quan sát agent đang làm việc" not in html
    assert "Kế thừa kết quả · 0 ms" not in html


def test_real_handoff_lights_connector_without_rendering_artifact_chips() -> None:
    context = base_context()
    context["runtimeEvents"].extend([
        runtime_event(13, "approval_gate_started", "approval", "running", "Founder Gate received DecisionAgentOutput.", input_reference="CasePackage+AgentOutputs"),
        runtime_event(14, "decision_card_finalized", "decision_card", "completed", "Decision Card persisted.", output_reference="DecisionCard", evidence_refs=["EVD-1"]),
        runtime_event(15, "approval_not_required", "approval", "completed", "Approval recorded.", output_reference="ApprovalDecision"),
    ])
    html = render_room(context)

    assert html.count("workflow-console__connector is-complete") == 4
    assert "workflow-console__handoff-artifact" not in html
    assert "DecisionCard + ApprovalDecision" not in html


def test_waiting_node_has_no_sample_activity_or_lit_connector() -> None:
    context = base_context("need_more_data")
    context["dashboardPayload"]["zone_agent_workflow"]["agents"] = []
    context["dashboardPayload"]["zone_input_data"]["data_health"]["missing_evidence"] = ["contract_scan"]
    context["runtimeEvents"] = [
        runtime_event(1, "evidence_gate_started", "evidence_gate", "running", "Gate started."),
        runtime_event(2, "evidence_gate_blocked", "evidence_gate", "blocked", "Contract scan is missing."),
    ]
    html = render_room(context)
    assert "Giai đoạn này chưa bắt đầu" in html
    assert "workflow-console__connector is-complete" not in html
    assert "MỞ INPUT DATA" in html


def test_safe_stop_translates_financial_rule_into_founder_action() -> None:
    context = base_context("need_more_data")
    context["dashboardPayload"]["zone_input_data"]["data_health"]["missing_evidence"] = ["RR-005"]
    html = render_room(context)

    assert "Chưa thể chốt nhu cầu phê duyệt tài chính" in html
    assert "BỔ SUNG DỮ LIỆU TÀI CHÍNH" in html
    assert "Cần bổ sung: RR-005" not in html


def test_semantic_transcript_deduplicates_activity_and_ignores_other_nodes() -> None:
    context = base_context()
    context["selectedWorkflowNode"] = "finance"
    context["runtimeEvents"] = [
        {
            **runtime_event(1, "finance_activity", "finance", "running", "ignored"),
            "semantic_activity": {
                "activity_id": "finance.assessment",
                "phase": "assessment",
                "status": "running",
                "title": "Old activity copy",
                "summary": "DUPLICATE MUST NOT RENDER",
            },
        },
        {
            **runtime_event(2, "risk_activity", "risk", "completed", "ignored"),
            "semantic_activity": {
                "activity_id": "risk.rules",
                "phase": "rules",
                "status": "completed",
                "title": "Risk-only activity",
                "summary": "Must stay outside the Finance transcript.",
            },
        },
        {
            **runtime_event(3, "finance_activity", "finance", "completed", "ignored"),
            "semantic_activity": {
                "activity_id": "finance.assessment",
                "phase": "assessment",
                "status": "completed",
                "title": "Finance Assessment ready",
                "summary": "Validated artifact is ready for handoff.",
            },
        },
    ]
    html = render_room(context)
    assert "Finance Assessment ready" in html
    assert "Validated artifact is ready for handoff." in html
    assert "Risk-only activity" not in html
    assert "DUPLICATE MUST NOT RENDER" not in html


def test_live_badge_requires_real_connected_event_and_history_is_replay() -> None:
    context = base_context("running")
    context.update(runtimeRunning=True, runtimeConnectionStatus="live", runtimeHasLiveEvent=True)
    live_html = render_room(context)
    assert ">LIVE<" in live_html

    context.update(runtimeRunning=False, runtimeConnectionStatus="replay", runtimeHasLiveEvent=False)
    replay_html = render_room(context)
    assert "XEM LẠI" in replay_html
    assert ">LIVE<" not in replay_html


def test_default_view_uses_latest_agent_transcript_without_technical_event_table() -> None:
    context = base_context()
    context["runtimeEvents"].append({
        **runtime_event(11, "decision_activity", "decision", "completed", "ignored"),
        "semantic_activity": {
            "activity_id": "decision.report",
            "phase": "artifact",
            "status": "completed",
            "title": "Decision report completed",
            "summary": "Rationale and citations are ready for Founder review.",
        },
    })
    html = render_room(context)
    assert "EXECUTION TRANSCRIPT · DECISION & PARTNER AGENT" in html
    assert "Decision report completed" in html
    assert "TRACE-MASKED" not in html
    assert "Tool/API" not in html
    assert 'data-action="search-events"' not in html
    assert "API_KEY_SHOULD_NEVER_APPEAR" not in html


def test_finance_node_renders_same_run_semantic_activity_without_raw_tool_trace() -> None:
    context = base_context()
    context["selectedWorkflowNode"] = "finance"
    context["runtimeEvents"] = [{
        **runtime_event(1, "finance_activity", "finance", "completed", "ignored generic summary"),
        "tool_calls": [{"tool_name": "run_project_cashflow"}],
        "semantic_activity": {
            "activity_id": "finance.cashflow_calculation",
            "phase": "calculation",
            "status": "completed",
            "title": "Cashflow calculation",
            "summary": "Deterministic simulation completed.",
            "evidence_refs": ["09_CASHFLOW"],
            "result": {"peak_funding_gap": 1426000000, "worst_month": "2026-08"},
        },
    }]

    html = render_room(context)

    assert 'class="workflow-console__activity-room"' in html
    assert "Mục tiêu hiện tại" in html
    assert "EXECUTION TRANSCRIPT" in html
    assert "Cashflow calculation" in html
    assert "1,426,000,000" in html
    assert "Dòng tiền trong Team Pack" in html
    assert "TECHNICAL TRACE" in html
    assert "run_project_cashflow" not in html
    assert "ignored generic summary" not in html


def test_business_transcript_hides_machine_ids_and_opens_exact_finance_assessment() -> None:
    context = base_context()
    context["selectedWorkflowNode"] = "finance"
    context["dashboardPayload"]["zone_agent_workflow"]["workbench"] = {
        "steps": [],
        "artifacts": {
            "finance_assessment": {
                "artifact_id": "INTAKE-8FAD0647:finance:v1",
                "kind": "finance_assessment",
                "produced_by": "finance",
                "evidence_refs": ["EVD-CA83FCF3A6C4-0001", "09_CASHFLOW:2026-08"],
                "summary": "Dòng tiền cần được kiểm soát.",
                "payload": {"funding_position": "gap"},
                "calculation": {
                    "peak_funding_gap": 420000000,
                    "worst_month": "2026-08",
                },
            }
        },
    }
    context["runtimeEvents"] = [
        {
            **runtime_event(1, "finance_activity", "finance", "completed", "ignored"),
            "semantic_activity": {
                "activity_id": "finance.evidence_review:DOC-APPENDIX",
                "phase": "evidence",
                "status": "completed",
                "title": "03_contract_appendix.docx",
                "summary": "Đã đọc và đưa vào phạm vi đối chiếu.",
                "evidence_refs": ["EVD-CA83FCF3A6C4-0001"],
            },
        },
        {
            **runtime_event(2, "finance_activity", "finance", "completed", "ignored"),
            "semantic_activity": {
                "activity_id": "finance.team_pack_context:09_CASHFLOW",
                "phase": "team_pack",
                "status": "completed",
                "title": "09_CASHFLOW",
                "summary": "Đã đối chiếu.",
                "evidence_refs": ["09_CASHFLOW:2026-08"],
            },
        },
        {
            **runtime_event(3, "finance_activity", "finance", "completed", "ignored"),
            "semantic_activity": {
                "activity_id": "finance.assessment",
                "phase": "assessment",
                "status": "completed",
                "title": "Tạo Finance Assessment",
                "summary": "Sẵn sàng bàn giao.",
                "result": {"artifact_id": "INTAKE-8FAD0647:finance:v1"},
            },
        },
    ]

    html = render_room(context)

    assert "03_contract_appendix.docx" in html
    assert "Dòng tiền tháng 2026-08 trong Team Pack" in html
    assert "Xem Finance Assessment" in html
    assert "420,000,000" in html
    assert "Dòng tiền cần được kiểm soát." in html
    assert "EVD-" not in html
    assert "INTAKE-" not in html
    assert "evidence_ref" not in html


def test_risk_node_renders_same_run_semantic_activity_without_raw_tool_trace() -> None:
    context = base_context()
    context["selectedWorkflowNode"] = "risk"
    context["runtimeEvents"] = [{
        **runtime_event(1, "risk_activity", "risk", "completed", "ignored generic summary"),
        "semantic_activity": {
            "activity_id": "risk.controls",
            "phase": "controls",
            "status": "completed",
            "title": "Evaluate risk controls",
            "summary": "Deterministic controls completed.",
            "evidence_refs": ["13_RISK_RULES", "14_ALERTS"],
            "result": {"risk_level": "high", "rule_codes": ["CASH_RESERVE_BREACH"], "alert_count": 2},
        },
    }]

    html = render_room(context)

    assert 'class="workflow-console__activity-room"' in html
    assert "COMPLIANCE AGENT" in html
    assert "Evaluate risk controls" in html
    assert "CASH_RESERVE_BREACH" in html
    assert "Quy tắc rủi ro trong Team Pack" in html
    assert "ignored generic summary" not in html


def test_decision_node_renders_same_run_semantic_activity_without_raw_tool_trace() -> None:
    context = base_context()
    context["selectedWorkflowNode"] = "decision"
    context["runtimeEvents"] = [{
        **runtime_event(1, "decision_activity", "decision", "completed", "ignored generic summary"),
        "semantic_activity": {
            "activity_id": "decision.controls",
            "phase": "decision",
            "status": "completed",
            "title": "Run decision controls",
            "summary": "Deterministic Decision Draft created.",
            "evidence_refs": ["PARTNER_CATALOG", "13_RISK_RULES"],
            "result": {"recommendation": "accept_with_conditions", "required_action_count": 2},
        },
    }]

    html = render_room(context)

    assert 'class="workflow-console__activity-room"' in html
    assert "DECISION & PARTNER AGENT" in html
    assert "Run decision controls" in html
    assert "Nguồn nghiệp vụ trong Team Pack" in html
    assert "ignored generic summary" not in html


@pytest.mark.parametrize(
    ("status", "expected_action", "expected_focus"),
    [
        ("decision_ready", "XEM KẾT QUẢ PHÂN TÍCH", 'data-focus="decision-board"'),
        ("approval_pending", "XEM VÀ PHÊ DUYỆT", 'data-focus="founder-gate"'),
        ("need_more_data", "MỞ INPUT DATA", 'data-room="input"'),
        ("not_matched", "KIỂM TRA THÔNG TIN HỒ SƠ", 'data-room="input"'),
    ],
)
def test_completion_routes_follow_real_terminal_state(status: str, expected_action: str, expected_focus: str) -> None:
    context = base_context(status)
    if status == "approval_pending":
        context["dashboardPayload"]["zone_decision_dashboard"]["approval_panel"] = {
            "approval_status": "pending_founder_approval",
            "requires_human_approval": True,
        }
    html = render_room(context)
    assert f'data-completion-state="{status}"' in html
    assert expected_action in html
    assert expected_focus in html
    if status == "not_matched":
        assert "Phân tích đã hoàn tất" not in html


def test_failed_run_never_retries_automatically_and_role_controls_mutation() -> None:
    context = base_context()
    context["dashboardPayload"] = None
    context["runtimeEvents"] = [runtime_event(1, "finance_failed", "finance", "failed", "Finance failed safely.")]
    admin_html = render_room(context)
    assert "THỬ LẠI" in admin_html
    assert 'data-action="retry-run"' in admin_html
    assert "XUẤT LOG LỖI" in admin_html

    context["currentUser"] = {"role": "judge_viewer"}
    judge_html = render_room(context)
    assert 'data-action="retry-run"' not in judge_html
    assert "XUẤT LOG LỖI" in judge_html


def test_agent_workflow_removes_legacy_event_toolbar_and_keeps_audit_route() -> None:
    controller = (ROOT / "frontend" / "app" / "controllers" / "runtime-controller.js").read_text(encoding="utf-8")
    context_source = (ROOT / "frontend" / "app" / "room-context.js").read_text(encoding="utf-8")
    context = base_context()
    context["selectedWorkflowNode"] = "finance"
    context["runtimeEvents"].append({
        **runtime_event(11, "finance_activity", "finance", "completed", "ignored"),
        "semantic_activity": {
            "activity_id": "finance.assessment",
            "phase": "assessment",
            "status": "completed",
            "title": "Finance Assessment ready",
            "summary": "Ready for Risk Agent.",
        },
    })
    html = render_room(context)

    for label in (">Tất cả<", ">OpenAI<", ">Tool/API<", ">Gate/Handoff<", ">Cảnh báo &amp; lỗi<"):
        assert label not in html
    assert "workflow-console__filters" not in html
    assert 'data-action="search-events"' not in html
    assert "Auto-scroll: Bật" not in html
    assert "MỞ TECHNICAL TRACE" in html
    assert 'data-room="audit"' in html
    assert "RUN-HISTORY-001" in html
    assert "after_sequence=${liveState.runtimeLastSequence" in controller
    assert "mergeRuntimeEvents" in controller
    assert "runtimeConnectionStatus = \"reconnecting\"" in controller
    assert "authenticatedFetch" in context_source
    assert 'format === "json" ? "runtime-log" : "runtime-log.txt"' in context_source
    assert "runtime-log.txt" in context_source


def test_workflow_header_uses_shell_title_and_supports_case_and_run_selection() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    html = render_room(base_context())

    assert "ROOM 03" not in html
    assert "workflow-console__title" not in html
    assert 'data-action="select-workflow-case"' in html
    assert "Hồ sơ đang xem" in html
    assert "Hồ sơ khác · CASE-002" in html
    assert 'data-action="select-run"' in html
    assert "selectWorkflowCase" in source


def test_console_css_declares_equal_height_split_and_stacks_below_desktop() -> None:
    css = ROOM_CSS.read_text(encoding="utf-8")
    assert ".workflow-console__activity-split" in css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in css
    assert "height: clamp(38rem, 70vh, 50rem)" in css
    assert ".agent-terminal__viewport" in css
    assert "overflow-y: auto" in css
    assert ".workflow-console__console" in css
    assert ".workflow-console__viewport" in css
    assert "@media (max-width: 1279px)" in css
    assert "@media (max-width: 1023px)" in css
    assert "grid-template-columns: minmax(0, 1fr)" in css
    assert "@media (max-width: 899px)" in css
    assert "@media (max-width: 560px)" in css
    assert "prefers-reduced-motion" in css
    assert len(css.splitlines()) < 800


def test_terminal_uses_the_product_teal_and_amber_palette() -> None:
    css = ROOM_CSS.read_text(encoding="utf-8")
    terminal_rules = css[css.index(".agent-terminal {"):css.index("@keyframes agent-terminal-blink")]

    assert "#082f33" in terminal_rules
    assert "#eee9dc" in terminal_rules
    assert "#e8b564" in terminal_rules
    assert "#0f172a" not in terminal_rules
    assert "#111b2e" not in terminal_rules


def test_linked_console_has_no_right_column_rule_panel_or_inline_handlers() -> None:
    html_shell = (ROOT / "frontend" / "founder_decision_workspace.html").read_text(encoding="utf-8")
    source = ROOM_JS.read_text(encoding="utf-8")
    terminal_position = html_shell.index("/static/rooms/agent-terminal.js")
    console_position = html_shell.index("/static/rooms/agent-workflow-console.js")
    assert terminal_position < console_position
    assert "/static/rooms/agent-workflow-console.js" in html_shell
    assert "/static/styles/rooms/agent-workflow-console.css" in html_shell
    assert "agents-room-side" not in source
    assert "Quy tắc liên quan" not in source
    assert "Dòng sự kiện" not in source
    assert "onclick=" not in source
    assert "onchange=" not in source
    assert "oninput=" not in source


def test_nonactive_agent_modules_do_not_register_agents_room() -> None:
    workbench = (ROOT / "frontend" / "rooms" / "agent-workbench-room.js").read_text(encoding="utf-8")
    console = ROOM_JS.read_text(encoding="utf-8")

    assert "rooms.agents =" in console
    assert "rooms.agents =" not in workbench
    assert "rooms.decisionWorkbench =" in workbench


def test_app_shell_render_does_not_require_a_dashboard_payload() -> None:
    source = (ROOT / "frontend" / "app" / "app.js").read_text(encoding="utf-8")
    assert "payload.meta.case_id" not in source
    assert "window.OPCMISRooms?.[currentRoom]?.render(ctx)" in source
