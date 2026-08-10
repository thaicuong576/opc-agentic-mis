import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ROOM_JS = ROOT / "frontend" / "rooms" / "overview-room.js"
ROOM_CSS = ROOT / "frontend" / "styles" / "rooms" / "overview-room.css"


def test_overview_room_isolated_surface_has_no_mockup_data_or_api_client():
    source = ROOM_JS.read_text(encoding="utf-8")
    styles = ROOM_CSS.read_text(encoding="utf-8")

    assert "window.OPCMISRoomContext" not in source
    assert "fetch(" not in source
    assert "renderOverviewRoomLegacy" not in source
    assert "CASE-2026-018" not in source
    assert "HTX Nông sản An Phú" not in source
    assert ".overview-room-root" in styles
    assert ".sidebar" not in styles
    assert ".rail" not in styles


def test_overview_room_uses_the_shell_heading_instead_of_repeating_it() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")

    assert "overview-room-heading" not in source
    assert "<h2>Tổng quan hồ sơ</h2>" not in source


def test_decision_report_detail_uses_one_compact_header() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")

    assert '<span class="overview-eyebrow">Decision detail</span>' not in source
    assert "Bản đánh giá đã tổng hợp từ Finance Assessment" not in source
    detail_header = source.split('const detailHeader = detailMode', 1)[1].split(
        'const body = detailMode', 1
    )[0]
    assert '<span class="overview-eyebrow">Decision Report</span>' in detail_header
    assert 'statusLabelFor(selected.record)' in detail_header


def test_overview_room_contract_covers_real_data_states_and_actions():
    source = ROOM_JS.read_text(encoding="utf-8")

    for marker in [
        "rooms.overview = { render, bindInteractions }",
        "context.cases",
        "context?.dashboardPayload",
        "context?.currentUser",
        "context.actions.selectCase",
        "context.actions.setRoom",
        "context.actions.selectWorkflowCase",
        "data-overview-search",
        "data-overview-filter",
        "data-overview-row",
        "data-overview-retry",
        "data-overview-approval",
        "renderLoading",
        "renderEmpty",
        "renderError",
        "slice(0, 3)",
        "slice(0, 2)",
    ]:
        assert marker in source


def test_overview_workflow_actions_carry_the_case_and_latest_run() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")

    assert 'data-overview-room="agents"' in source
    assert 'data-run-id="${escapeHtml(record?.latest_run?.run_id, "")}"' in source
    assert "context.actions.selectWorkflowCase(caseId, runId)" in source


def test_shared_case_navigation_does_not_truncate_persisted_cases() -> None:
    context_source = (
        ROOT / "frontend" / "app" / "room-context.js"
    ).read_text(encoding="utf-8")

    assert "liveState.overviewRecords = records;" in context_source
    assert "liveState.overviewRecords = records.slice" not in context_source


def test_overview_founder_actions_submit_the_run_shown_on_the_decision_board() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    context_source = (ROOT / "frontend" / "app" / "room-context.js").read_text(encoding="utf-8")
    controller_source = (
        ROOT / "frontend" / "app" / "controllers" / "approval-controller.js"
    ).read_text(encoding="utf-8")

    assert 'const approvalRunAttribute = `data-overview-approval-run-id="${escapeHtml(runIdFor(selected.record, context), "")}"`' in source
    assert "event.currentTarget.dataset.overviewApprovalRunId" in source
    assert "context?.actions?.confirmFounderApprovalAction?.(runId)" in source
    assert "context.actions.beginFounderApprovalAction(button.dataset.overviewApproval)" in source
    assert "submitFounderApproval(action, runId = \"\")" in context_source
    assert "submitFounderApproval(action, requestedRunId = \"\", actionNote = null)" in controller_source
    assert "requestedRunId || liveState.selectedWorkflowRunId || activeRunId(liveState.events)" in controller_source
    assert "liveState.activeWorkflowCaseId" in controller_source
    assert controller_source.index("liveState.activeWorkflowCaseId") < controller_source.index(
        "liveState.selectedCase"
    )
    assert "liveState.payload?.meta?.case_id" not in controller_source.split(
        "export function confirmFounderApprovalAction", 1
    )[1].split("export async function submitFounderApproval", 1)[0]

    revision_source = (
        ROOT / "frontend" / "app" / "controllers" / "revision-controller.js"
    ).read_text(encoding="utf-8")
    start_flow = revision_source.split(
        "export async function startRevisionConversation", 1
    )[1].split("export function restoreRevisionConversation", 1)[0]
    assert start_flow.index("/revision-conversations") < start_flow.index(
        "/founder-approval"
    )
    assert "preserveApproval = false" in start_flow
    assert "if (!preserveApproval)" in start_flow


def test_report_history_loads_for_the_initial_persisted_case() -> None:
    """The case list can render a report before liveState.dashboardPayload is hydrated."""
    source = ROOM_JS.read_text(encoding="utf-8")

    assert (
        "selectedPayload?.zone_decision_dashboard?.decision_report"
        in source
    )


def test_approval_validation_error_stays_inside_founder_gate() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    context_source = (ROOT / "frontend" / "app" / "room-context.js").read_text(encoding="utf-8")

    assert "approvalError: liveState.approvalError || \"\"" in context_source
    assert "technicalError || liveState.inputError || liveState.rawError || \"\"" in context_source
    assert "context?.approvalError" in source
    assert "overview-approval-error" in source


def test_overview_case_catalog_exposes_the_shared_new_case_action() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    context_source = (ROOT / "frontend" / "app" / "room-context.js").read_text(
        encoding="utf-8"
    )

    assert 'data-overview-new-case' in source
    assert 'data-overview-root data-overview-state="empty"' in source
    assert "context.actions.startNewCase()" in source
    assert "canCreateCase(context)" in source
    assert "hideCreateCaseActions" in source
    start_flow = context_source.split(
        "export function startNewCaseFlow()",
        1,
    )[1].split("export function OPCMISRoomContext()", 1)[0]
    assert start_flow.index("resetRawFlow();") < start_flow.index(
        'setCurrentRoom("input");'
    )
    assert start_flow.index('setCurrentRoom("input");') < start_flow.index(
        'if (typeof window.renderRoom === "function") window.renderRoom();'
    )
    assert 'liveState.activeWorkflowCaseId = "";' in start_flow
    assert "alreadyInInputRoom" not in start_flow


def test_overview_room_renders_context_payload_and_role_gate():
    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync({json.dumps(str(ROOM_JS))}, 'utf8');
const window = {{ OPCMISRooms: {{}} }};
vm.runInNewContext(source, {{ window, queueMicrotask: () => {{}} }});

function payload(caseId, status, approvalStatus, requiresApproval) {{
  return {{
    meta: {{ case_id: caseId }},
    status: {{ dashboard_status: status, terminal_state: status, approval_status: approvalStatus, recommended_decision: 'accept_with_conditions' }},
    zone_input_data: {{
      matched_entities: {{ customer: {{ customer_name: 'Customer from runtime' }}, contract: {{ contract_id: 'CON-RUNTIME' }} }},
      data_health: {{ evidence_gate_result: {{ completeness_score: 0.82 }}, missing_evidence: [] }},
    }},
    zone_agent_workflow: {{
      current_outcome_summary: 'Summary from runtime payload',
      agents: [{{ agent_name: 'risk_compliance_agent', funding_need: 125000, risk_level: 'medium', risk_flags: ['Runtime condition'] }}],
    }},
    zone_decision_dashboard: {{
      decision_card: {{ confidence: 'high', top_reasons: ['Reason A', 'Reason B', 'Reason C', 'Reason D'], required_actions: ['Protective condition'] }},
      partner_options: [{{ product_name: 'Option A', partner_name: 'Partner A' }}, {{ product_name: 'Option B', partner_name: 'Partner B' }}, {{ product_name: 'Option C', partner_name: 'Partner C' }}],
      approval_panel: {{ requires_human_approval: requiresApproval, approval_status: approvalStatus, approval_reason_codes: ['Review runtime evidence'], approval_conditions: ['Protective condition'], allowed_actions: ['approve_with_conditions', 'reject', 'request_revision'] }},
    }},
  }};
}}

function context(role, selectedCaseId, dashboardPayload) {{
  return {{
    currentUser: {{ role }},
    selectedCaseId,
    selectedRunId: 'RUN-RUNTIME',
    cases: [{{ case_id: 'CASE-RUNTIME-001', case_title: 'Runtime case', current_status: 'decision_ready', latest_run: {{ run_id: 'RUN-RUNTIME', result_payload: dashboardPayload }} }}, {{ case_id: 'CASE-RUNTIME-002', case_title: 'Second case', current_status: 'need_more_data' }}],
    dashboardPayload,
    runtimeEvents: [],
    overviewMode: 'detail',
    loading: false,
    error: '',
    actions: {{ selectCase() {{}}, setRoom() {{}} }},
  }};
}}

const ready = payload('CASE-RUNTIME-001', 'decision_ready', 'not_required', false);
const readyHtml = window.OPCMISRooms.overview.render(context('admin', 'CASE-RUNTIME-001', ready));
if (!readyHtml.includes('CASE-RUNTIME-001') || !readyHtml.includes('Customer from runtime')) throw new Error('payload data did not render');
if ((readyHtml.match(/<li>/g) || []).length < 3) throw new Error('reasons did not render');
if ((readyHtml.match(/data-overview-approval=/g) || []).length !== 0) throw new Error('approval gate rendered when not required');
if ((readyHtml.match(/Partner [ABC]/g) || []).length !== 2) throw new Error('partner limit was not applied');

const revised = payload('DEMO-004', 'approval_pending', 'pending_founder_approval', true);
revised.zone_decision_dashboard.decision_report = {{
  case_id: 'DEMO-004',
  decision_version: 6,
  executive_rationale: 'Revision rationale',
  recommendation: 'accept_with_conditions',
}};
const revisedContext = context('admin', 'CASE-RUNTIME-001', revised);
revisedContext.selectedRunId = 'RUN-REVISION-006';
revisedContext.cases[0].latest_run = {{
  run_id: 'RUN-BASELINE-001',
  result_payload: ready,
}};
revisedContext.overviewMode = 'detail';
const revisedHtml = window.OPCMISRooms.overview.render(revisedContext);
if (!revisedHtml.includes('CASE-RUNTIME-001')) throw new Error('persistent case key was lost after revision');
if (revisedHtml.includes('<h2 id="overview-decision-title">DEMO-004</h2>')) throw new Error('logical intake id replaced persistent case key');

const pending = payload('CASE-RUNTIME-001', 'approval_pending', 'pending_founder_approval', true);
const adminHtml = window.OPCMISRooms.overview.render(context('admin', 'CASE-RUNTIME-001', pending));
const judgeHtml = window.OPCMISRooms.overview.render(context('judge_viewer', 'CASE-RUNTIME-001', pending));
if ((adminHtml.match(/data-overview-approval=/g) || []).length !== 3) throw new Error('admin approval actions missing');
if (judgeHtml.includes('data-overview-approval=')) throw new Error('judge approval action leaked');
for (const marker of ['Decision Draft', 'Mandatory conditions', 'Risk rules', 'Founder actions', 'approve_with_conditions', 'request_revision']) {{
  if (!adminHtml.includes(marker)) throw new Error(`Founder approval brief missing: ${{marker}}`);
}}

window.OPCMISDecisionReport = {{
  render(report, comparison, options) {{
    return `<article data-report>${{report.executive_rationale}}</article>${{options.actionsMarkup}}`;
  }}
}};
const revisionRequested = payload('CASE-RUNTIME-001', 'approval_pending', 'revision_requested', true);
revisionRequested.zone_decision_dashboard.decision_report = {{
  executive_rationale: 'Readable rationale',
  recommendation: 'accept_with_conditions',
}};
revisionRequested.zone_decision_dashboard.approval_panel.approval_reason_codes = ['RR-005'];
revisionRequested.zone_decision_dashboard.approval_panel.human_approval_id = 'HUMAN-APPROVAL-42';
const revisionHtml = window.OPCMISRooms.overview.render(context('admin', 'CASE-RUNTIME-001', revisionRequested));
if (!revisionHtml.includes('Đang đánh giá lại theo yêu cầu')) throw new Error('revision-requested state missing');
if (revisionHtml.includes('data-overview-approval=')) throw new Error('revision-requested state exposed duplicate Founder actions');
if ((revisionHtml.match(/id="overview-decision-title"/g) || []).length !== 1) throw new Error('decision report header rendered more than once');
if (revisionHtml.includes('Decision detail')) throw new Error('legacy decision detail label still rendered');
if (revisionHtml.includes('Bản đánh giá đã tổng hợp từ Finance Assessment')) throw new Error('duplicated decision report description still rendered');
for (const technicalMarker of ['RR-005', 'HUMAN-APPROVAL-42', 'approve_with_conditions', 'Decision Draft', 'Founder actions']) {{
  if (revisionHtml.includes(technicalMarker)) throw new Error(`structured report leaked technical metadata: ${{technicalMarker}}`);
}}

const approved = payload('CASE-RUNTIME-001', 'decision_ready', 'approved_with_conditions', false);
approved.zone_decision_dashboard.approval_panel.founder_action = 'approve_with_conditions';
approved.zone_decision_dashboard.approval_panel.approval_reason_codes = ['RR-005'];
approved.zone_decision_dashboard.approval_panel.human_approval_id = 'HUMAN-APPROVAL-42';
const approvedHtml = window.OPCMISRooms.overview.render(context('admin', 'CASE-RUNTIME-001', approved));
if (!approvedHtml.includes('Founder đã phê duyệt quyết định. Decision Card đã được cập nhật.')) throw new Error('approved Founder header missing');
if (!approvedHtml.includes('Founder đã phê duyệt')) throw new Error('completed Founder Gate label missing');
if (!approvedHtml.includes('RR-005') || !approvedHtml.includes('HUMAN-APPROVAL-42')) throw new Error('approval provenance missing');
if (approvedHtml.includes('Không yêu cầu phê duyệt')) throw new Error('completed gate was mapped as never required');
if (approvedHtml.includes('data-overview-approval=')) throw new Error('completed gate exposed pending actions');
if ((approvedHtml.match(/data-overview-post-approval-revision/g) || []).length !== 1) throw new Error('latest approved report did not expose one revision action');

const approvedJudgeHtml = window.OPCMISRooms.overview.render(context('judge_viewer', 'CASE-RUNTIME-001', approved));
if (approvedJudgeHtml.includes('data-overview-post-approval-revision')) throw new Error('Judge Viewer received a post-approval write action');

if (!judgeHtml.includes('Judge Viewer chỉ có quyền xem')) throw new Error('judge read-only state missing');

if (!window.OPCMISRooms.overview.render({{ loading: true }}).includes('aria-busy="true"')) throw new Error('loading state missing');
if (!window.OPCMISRooms.overview.render({{ cases: [] }}).includes('data-overview-state="empty"')) throw new Error('empty state missing');
if (!window.OPCMISRooms.overview.render({{ error: 'runtime unavailable' }}).includes('data-overview-state="error"')) throw new Error('error state missing');

const manyCases = Array.from({{ length: 10 }}, (_, index) => ({{
  case_id: `CASE-LIST-${{String(index + 1).padStart(3, '0')}}`,
  case_title: `Hồ sơ ${{index + 1}}`,
  current_status: 'created',
}}));
const manyHtml = window.OPCMISRooms.overview.render({{
  currentUser: {{ role: 'admin' }},
  selectedCaseId: 'CASE-LIST-001',
  cases: manyCases,
  actions: {{ selectCase() {{}}, setRoom() {{}} }},
}});
if (!manyHtml.includes('CASE-LIST-010')) throw new Error('overview truncated cases after the eighth record');
if (!manyHtml.includes('10 hồ sơ')) throw new Error('overview count does not include the full case list');
if (manyHtml.includes('Tối đa tám hồ sơ')) throw new Error('legacy eight-case copy still rendered');
"""
    result = subprocess.run(
        ["node", "-e", node_script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
