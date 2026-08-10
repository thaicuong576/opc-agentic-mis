"""
Tests for the modularized founder_decision_workspace.html and its associated ES modules.
After modularization, the HTML is a thin shell (<250 lines). Business logic lives in:
  - frontend/app/app.js                         (bootstrap, auth, renderRoom)
  - frontend/app/room-context.js                (OPCMISRoomContext bridge)
  - frontend/app/controllers/input-controller.js
  - frontend/app/controllers/runtime-controller.js
  - frontend/app/controllers/approval-controller.js
  - frontend/app/state.js                       (liveState)
  - frontend/rooms/overview-room.js
  - frontend/rooms/input-data-room.js
  - frontend/rooms/agent-workflow-console.js
"""

from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
WORKSPACE_PATH = FRONTEND / "founder_decision_workspace.html"
APP_JS = FRONTEND / "app" / "app.js"
STATE_JS = FRONTEND / "app" / "state.js"
ROOM_CONTEXT_JS = FRONTEND / "app" / "room-context.js"
INPUT_CTRL_JS = FRONTEND / "app" / "controllers" / "input-controller.js"
RUNTIME_CTRL_JS = FRONTEND / "app" / "controllers" / "runtime-controller.js"
APPROVAL_CTRL_JS = FRONTEND / "app" / "controllers" / "approval-controller.js"
OVERVIEW_ROOM_JS = FRONTEND / "rooms" / "overview-room.js"
INPUT_ROOM_JS = FRONTEND / "rooms" / "input-data-room.js"
AGENT_ROOM_JS = FRONTEND / "rooms" / "agent-workflow-console.js"

EXPECTED_TITLE = "OPC Agentic MIS | MIS Talent 2026 | Team Roblox"
EXPECTED_SECONDARY_BRAND = "MIS Talent 2026 - Team Roblox"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# HTML shell tests
# ---------------------------------------------------------------------------

def test_workspace_has_documentation_room_in_founder_navigation():
    html = read(WORKSPACE_PATH)

    assert WORKSPACE_PATH.exists()
    assert f"<title>{EXPECTED_TITLE}</title>" in html
    assert "<strong>OPC Agentic MIS</strong>" in html
    assert f"<small>{EXPECTED_SECONDARY_BRAND}</small>" in html
    assert "<strong>MIS TALENT</strong>" not in html

    for room in ["overview", "input", "agents", "governance", "partners", "audit", "docs"]:
        assert f'data-room="{room}"' in html
    for removed_room in ["live", "decision"]:
        assert f'data-room="{removed_room}"' not in html

    for label in ["Tổng quan hồ sơ", "Input Data", "Agent Workflow", "Governance Rules", "Financial Partners", "Audit Log", "Tài liệu"]:
        assert label in html
    assert "Live Run" not in html
    assert 'id="room-navigation"' in html
    assert 'id="focus-panel"' in html


def test_html_shell_is_under_250_lines():
    """The monolith is replaced by a thin shell: target <250 lines."""
    html = read(WORKSPACE_PATH)
    line_count = len(html.splitlines())
    assert line_count < 250, f"HTML shell has {line_count} lines, expected < 250"


def test_html_loads_room_modules_and_app_entry():
    html = read(WORKSPACE_PATH)
    for module in [
        "/static/rooms/overview-room.js",
        "/static/rooms/input-data-room.js",
        "/static/rooms/agent-workflow-console.js",
        "/static/rooms/product-docs-room.js",
    ]:
        assert module in html
    assert 'src="/static/app/app.js' in html
    assert 'type="module"' in html


def test_docs_route_is_cache_busted_with_the_app_shell() -> None:
    html = read(WORKSPACE_PATH)
    app = read(APP_JS)
    shell_css = read(FRONTEND / "styles" / "shell.css")

    assert '/static/app/app.js?v=90' in html
    assert 'href="#docs"' in html
    assert "OPCMISNavigateToRoom('docs')" in html
    # Navigation controllers and app shell must share one router singleton.
    assert 'from "./router.js"' in app
    assert 'from "./router.js?' not in app
    assert "window.OPCMISNavigateToRoom" in app
    assert "syncRoomFromLocationHash" in app
    assert "scrollbar-gutter: stable" in shell_css


def test_product_docs_room_covers_operating_model_without_raw_data_exposure() -> None:
    room = read(FRONTEND / "rooms" / "product-docs-room.js")
    stylesheet = read(FRONTEND / "styles" / "rooms" / "product-docs-room.css")

    for label in [
        "Ba Agent & Harness",
        "Data Masking & Safe Normalization",
        "Case Memory & Team Pack Retrieval",
        "Decision Model & Ownership",
        "Crisis, Revision & Founder Gate",
        "Implementation Map",
        "Tài liệu sản phẩm và các đặc tả kỹ thuật",
        "markdownToHtml",
        "/static/whitepapers/",
    ]:
        assert label in room
    for document in [
        "01-agent-harness.md",
        "02-data-masking-safe-normalization.md",
        "03-case-memory-and-retrieval.md",
        "04-decision-model-and-ownership.md",
        "05-crisis-revision-and-governance.md",
        "06-technical-defense-qa.md",
        "07-implementation-map.md",
    ]:
        assert (FRONTEND / "whitepapers" / document).exists()
    assert "docs-library-button" in stylesheet
    assert "docs-markdown-table" in stylesheet
    assert "docs-flowchart" in stylesheet
    decision_doc = read(FRONTEND / "whitepapers" / "04-decision-model-and-ownership.md")
    masking_doc = read(FRONTEND / "whitepapers" / "02-data-masking-safe-normalization.md")
    assert "RR-001" in decision_doc and "RR-007" in decision_doc
    assert "SafeBusinessContext" in masking_doc


def test_agents_room_has_one_active_renderer() -> None:
    html = read(WORKSPACE_PATH)

    assert "/static/rooms/agent-workflow-console.js" in html
    assert "/static/rooms/agent-workbench-room.js" not in html
    assert "/static/styles/rooms/agent-workbench-room.css" not in html


def test_global_right_rail_is_removed():
    html = read(WORKSPACE_PATH)
    assert '<aside class="rail"' not in html
    for rail_id in [
        "snapshot-list",
        "snapshot-callout",
        "snapshot-action",
        "process-flow-list",
        "quick-facts-list",
    ]:
        assert rail_id not in html


# ---------------------------------------------------------------------------
# Overview room module tests
# ---------------------------------------------------------------------------

def test_workspace_overview_embeds_decision_board_and_case_list():
    src = read(OVERVIEW_ROOM_JS)

    # overview-room.js uses an anonymous `render` function registered as rooms.overview.render
    for helper in [
        "recordsFromContext",
        "payloadFor",
        "rooms.overview = { render, bindInteractions }",
    ]:
        assert helper in src

    for marker in [
        "decision-board",
        "Decision Board",
        "Ba căn cứ chính",
        "Điều kiện bảo vệ",
        "case-row",
    ]:
        assert marker in src

    assert "selectCase(" in src or "onclick" in src


# ---------------------------------------------------------------------------
# Input data room module tests
# ---------------------------------------------------------------------------

def test_input_data_uses_three_step_evidence_first_layout():
    # The modern input-data-room.js uses its own BEM class namespace
    room_src = read(INPUT_ROOM_JS)
    ctrl_src = read(INPUT_CTRL_JS)
    combined = room_src + ctrl_src

    for helper in [
        # Room-level structural markers
        "rooms.input = { render",
        "renderStepper",
        "renderDocumentsColumn",
        "renderExtractedColumn",
        "renderNormalizedColumn",
    ]:
        assert helper in combined

    for marker in [
        "input-data-room__columns",
        "T\u00e0i li\u1ec7u h\u1ed3 s\u01a1",
        "Nh\u1eadp intake",
        "T\u1ea3i file",
        "H\u1ed3 s\u01a1 m\u1eabu",
    ]:
        assert marker in combined

    assert "Ch\u1ecdn m\u1ed9t demo case" not in combined


def test_security_review_confirmation_has_one_clear_owner():
    room_src = read(INPUT_ROOM_JS)

    # Confirmation is rendered inside the Security Review card. The persistent
    # footer may recover navigation from the extraction viewer, but must not
    # render a second identical confirmation action.
    assert room_src.count("XÁC NHẬN BẢN AN TOÀN") == 1
    assert "TIẾP TỤC RÀ SOÁT BẢN AN TOÀN" in room_src


# ---------------------------------------------------------------------------
# Agent workflow room module tests
# ---------------------------------------------------------------------------

def test_agent_workflow_uses_pipeline_activity_and_event_stream():
    src = read(AGENT_ROOM_JS)

    for helper in [
        "renderConsole",
        "renderRoom",
        "renderCompletionBanner",
        "observedHandoff",
    ]:
        assert helper in src

    for label in [
        "Evidence Gate",
        "HOẠT ĐỘNG AI VÀ HỆ THỐNG · REALTIME",
        "Execution transcript theo thứ tự thực thi",
        # stateLabel() maps status codes to display strings — check the key values
        "need_more_data",
        "failed",
        "Founder Approval Gate",
    ]:
        assert label in src

    assert "heartbeat" not in src.lower()


# ---------------------------------------------------------------------------
# App.js – bootstrap & auth tests
# ---------------------------------------------------------------------------

def test_dashboard_is_authenticated_and_role_gated():
    app_src = read(APP_JS)

    for marker in [
        "bootstrapAuthenticatedApp",
        "redirectToLogin",
        "logoutApp",
        "renderRoom",
        "/auth/me",        # used in template literal `${apiBase}/auth/me`
        'Judge Viewer · Chỉ xem',
        'id="logout-button"',
    ]:
        assert marker in app_src

    # These legacy functions must NOT appear in app.js
    for removed in [
        "function renderAccessLogin",
        "function loginLegacy",
        "function renderJudgeViewerPanel",
    ]:
        assert removed not in app_src

    # auth-session module must export requireAdminAction
    auth_src = read(FRONTEND / "app" / "auth-session.js")
    assert "requireAdminAction" in auth_src
    assert "authenticatedFetch" in read(FRONTEND / "app" / "api-client.js")


def test_account_controls_live_at_the_bottom_of_the_sidebar() -> None:
    shell = read(WORKSPACE_PATH)
    app_src = read(APP_JS)

    assert 'id="sidebar-account"' in shell
    assert shell.index('id="sidebar-account"') < shell.index("</aside>")
    assert 'document.querySelector("#sidebar-account")' in app_src
    assert 'id="logout-button"' in app_src


def test_sidebar_provider_label_uses_the_runtime_model_from_health() -> None:
    shell = read(WORKSPACE_PATH)
    app_src = read(APP_JS)
    state_src = read(FRONTEND / "app" / "state.js")
    room_context_src = read(FRONTEND / "app" / "room-context.js")
    runtime_controller_src = read(FRONTEND / "app" / "controllers" / "runtime-controller.js")

    assert "OpenAI GPT-4o" not in app_src
    assert '/static/app/app.js?v=90' in shell
    assert 'runtime-controller.js?v=71' in app_src
    assert 'runtime-controller.js?v=71' in room_context_src
    assert "providerModel" in state_src
    assert "liveState.providerModel = health.model" in runtime_controller_src
    assert "liveState.providerModel" in app_src


def test_shell_header_does_not_repeat_dashboard_status_signals() -> None:
    shell = read(WORKSPACE_PATH)

    for removed_id in (
        'id="case-chip"',
        'id="state-banner"',
        'id="topbar-recommendation"',
        'id="topbar-founder-gate"',
    ):
        assert removed_id not in shell
    assert shell.index('id="state-switcher"') < shell.index("</aside>")
    assert "/static/rooms/overview-room.js" in shell


def test_desktop_sidebar_stays_in_the_viewport_and_scrolls_only_navigation() -> None:
    shell_css = read(FRONTEND / "styles" / "shell.css")
    shell = read(WORKSPACE_PATH)

    assert "height: 100dvh" in shell_css
    assert "position: sticky" in shell_css
    assert "overflow-x: clip" in shell_css
    assert ".nav-group" in shell_css
    assert "overflow-y: auto" in shell_css
    assert "height: auto" in shell_css
    assert "@media (min-width: 1181px) and (max-height: 600px)" in shell_css
    assert "/static/styles/shell.css?v=52" in shell


def test_sidebar_can_collapse_reveal_and_resize_without_a_second_state_store() -> None:
    shell = read(WORKSPACE_PATH)
    shell_css = read(FRONTEND / "styles" / "shell.css")
    controller = read(FRONTEND / "app" / "controllers" / "sidebar-controller.js")
    app_src = read(APP_JS)

    for marker in (
        'id="sidebar-toggle"',
        'id="sidebar-resize-handle"',
        'role="separator"',
        'aria-controls="workspace-sidebar"',
    ):
        assert marker in shell
    for marker in (
        "--sidebar-width",
        ".is-sidebar-collapsed",
        ".sidebar-edge-zone",
        ".sidebar-resize-handle",
        "cursor: col-resize",
    ):
        assert marker in shell_css
    for marker in (
        "initializeSidebarControls",
        "pointerdown",
        "setPointerCapture",
        "localStorage",
        "ArrowLeft",
        "ArrowRight",
    ):
        assert marker in controller
    assert "initializeSidebarControls();" in app_src


def test_global_right_rail_callouts_remain_in_approval_controller():
    approval_src = read(APPROVAL_CTRL_JS)
    assert "rail-callout" in approval_src
    assert "Judge Viewer có thể xem đầy đủ lý do" in approval_src
    assert "Ghi chú Founder" in approval_src


# ---------------------------------------------------------------------------
# Input controller module tests
# ---------------------------------------------------------------------------

def test_input_modes_and_runtime_provider_are_preserved():
    input_src = read(INPUT_CTRL_JS)
    runtime_src = read(RUNTIME_CTRL_JS)

    for helper in [
        "renderRawCaseControls",
        "createRawCase",
        "uploadRawDocuments",
        "normalizeRawCase",
        "confirmRawIntake",
        "renderManualIntakeControls",
        "renderFileUploadControls",
        "buildRunCaseRequestFromMode",
        "validateIntake",
    ]:
        assert helper in input_src or helper in runtime_src, f"Missing: {helper}"

    for field in [
        "manual-case-id",
        "manual-request-type",
        "manual-requested-action",
        "manual-customer-id",
        "manual-submission-channel",
        "manual-contract-id",
        "manual-opportunity-id",
    ]:
        assert field in input_src

    assert 'accept=".json,application/json"' in input_src
    assert "JSON.parse(await file.text())" in input_src

    # Runtime controller must have streaming logic
    assert "new EventSource" in runtime_src
    assert "response.body.getReader()" in runtime_src
    assert "applyRuntimeStreamMessage" in runtime_src

    # Runtime status must reflect whichever configured provider reports health.
    assert "liveState.providerReady = Boolean(health.provider_ready)" in runtime_src
    assert "MiniMax" not in input_src
    assert "MiniMax" not in runtime_src


def test_normalization_handoff_and_live_run_open_the_correct_room_before_events():
    input_src = read(INPUT_CTRL_JS)
    runtime_src = read(RUNTIME_CTRL_JS)

    assert 'window.OPCMISRooms?.input?.dispatch?.("switchScreen", 3)' in input_src
    assert "data.confirmed_intake?.draft_id === data.latest_draft?.draft_id" in input_src
    assert 'import { setCurrentRoom } from "../router.js";' in runtime_src
    assert 'setCurrentRoom("agents");' in runtime_src
    assert "const liveCaseId = runConfig.rawCaseId" in runtime_src


def test_all_navigation_actions_share_the_single_router_instance():
    app_src = read(APP_JS)
    context_src = read(ROOM_CONTEXT_JS)
    runtime_src = read(RUNTIME_CTRL_JS)
    router_src = read(FRONTEND / "app" / "router.js")

    # A query suffix on only app.js' router import creates a separate ES-module
    # singleton. Then Dashboard/Input/Workflow actions update a route that the
    # visible shell never reads.
    assert 'from "./router.js"' in app_src
    assert 'from "./router.js?' not in app_src
    assert 'onRoomChange((roomName) => {' in app_src
    assert 'from "./router.js"' in context_src
    assert 'from "../router.js"' in runtime_src
    assert 'window.addEventListener("hashchange"' in router_src


def test_confirm_and_run_waits_for_a_successful_intake_confirmation():
    input_room = read(INPUT_ROOM_JS)
    context = read(ROOM_CONTEXT_JS)
    input_controller = read(INPUT_CTRL_JS)

    assert 'actionContext["confirmIntake"] || actionContext["confirmRawIntake"]' in input_room
    assert "confirmResult.then((confirmed) => {" in input_room
    assert "if (!confirmed || confirmed.revision_candidate) return;" in input_room
    assert "setTimeout(() => {" not in input_room
    assert "confirmRawIntake() {\n        return confirmRawIntake();" in context
    assert "return liveState.rawConfirmedIntake;" in input_controller
    assert "return null;" in input_controller


def test_raw_case_creation_only_asks_for_title_and_documents():
    input_src = read(INPUT_CTRL_JS)
    state_src = read(STATE_JS)

    assert 'id="raw-case-title"' in input_src
    assert 'id="raw-case-documents"' in input_src
    assert ".csv" in input_src
    assert "text/csv" in input_src
    assert "Tạo hồ sơ và tải lên" in input_src
    assert 'id="raw-operator-note"' not in input_src
    assert "rawDocumentRole" not in input_src
    assert "rawDocumentRole" not in state_src
    assert 'JSON.stringify({ case_title: caseTitle })' in input_src


def test_persisted_raw_case_is_hydrated_after_reload_and_selection():
    input_src = read(INPUT_CTRL_JS)
    runtime_src = read(RUNTIME_CTRL_JS)
    context_src = read(ROOM_CONTEXT_JS)
    app_src = read(APP_JS)

    assert "export async function loadPersistedCase" in input_src
    assert "caseLoadGeneration" in input_src
    assert "runLoadGeneration" in runtime_src
    assert "if (!isCurrent()) return null;" in input_src
    assert "liveState.rawCase = data.case" in input_src
    assert "liveState.rawDocuments = data.documents || []" in input_src
    assert "liveState.rawDraft = data.latest_draft || null" in input_src
    assert "liveState.rawConfirmedIntake = data.confirmed_intake?.draft_id === data.latest_draft?.draft_id" in input_src
    assert "persisted-document-summary" not in input_src
    assert "Hydration is deliberately deferred until Founder opens Input Data" in runtime_src
    assert "await loadPersistedCase(initialCaseId)" not in runtime_src
    assert "export function isPersistedRunHydrated" in runtime_src
    assert "if (!runId || isPersistedRunHydrated(runId)) return;" in context_src
    assert 'getCurrentRoom() === "agents"' in app_src
    assert "await loadPersistedRun(latestRun.run_id)" in app_src
    assert 'if (roomName === "agents")' in app_src
    assert "liveState.selectedWorkflowRunId" in app_src
    assert "await loadPersistedRun(selectedRunId)" in app_src
    assert "void loadPersistedCase(record.case_submission_id)" in context_src
    assert "hasPersistedRawCase" in context_src
    assert 'if (room === "input" && record?.case_submission_id)' in context_src
    assert context_src.index('if (room === "input" && record?.case_submission_id)') < context_src.index("if (runId && liveState.payload")


def test_provider_workflow_and_stream_statuses_are_not_conflated():
    app_src = read(APP_JS)

    assert 'liveState.providerReady ? "Ready" : "Unavailable"' in app_src
    assert "Workflow ${workflowStatusLabel}" in app_src
    assert "Stream ${streamStatusLabel}" in app_src
    assert '"Offline"' not in app_src


def test_raw_intake_conflicts_require_explicit_human_resolution():
    input_src = read(INPUT_CTRL_JS)
    context_src = read(ROOM_CONTEXT_JS)

    assert "export function acceptRawConflict" in input_src
    assert "export function unresolvedRawConflicts" in input_src
    assert "conflict.requires_resolution !== false" in input_src
    assert input_src.count("unresolvedRawConflicts(") >= 3
    assert ".filter((conflict) => !liveState.rawCorrectionReasons[conflict.field])" not in input_src
    assert "raw-conflict-review" in input_src
    assert "unresolvedConflicts.length" in input_src
    assert "acceptRawConflict(field)" in context_src


def test_conflict_review_explains_difference_sources_and_recommendation():
    input_src = read(INPUT_CTRL_JS)
    normalization_src = read(FRONTEND.parent / "backend" / "core" / "opc_mis" / "intake_normalization.py")

    for marker in [
        "conflictCandidateValue",
        "conflictEvidenceSources",
        "Vì sao có chênh lệch",
        "Nguồn đối chiếu",
        "Giá trị OpenAI đề xuất",
        "Chấp nhận đề xuất",
        "requires_resolution",
    ]:
        assert marker in input_src

    for marker in [
        "conflict_type",
        "requires_resolution",
        "recommended_value",
        "recommendation",
        "Write note and recommendation in Vietnamese",
    ]:
        assert marker in normalization_src


# ---------------------------------------------------------------------------
# Room context module tests
# ---------------------------------------------------------------------------

def test_room_adapter_exposes_runtime_state_and_input_source_controls():
    ctx_src = read(ROOM_CONTEXT_JS)

    for marker in [
        "OPCMISRoomContext",
        "selectedWorkflowNode",
        "runtimeEventFilter",
        "inputModeControls",
        "inputSourceMarkup",
        "selectedCaseId",
        "documents",
        "setRoom",
        "handleIntakeFile",
        "startNewCase",
    ]:
        assert marker in ctx_src

    # Room modules must be referenced in the HTML shell
    html = read(WORKSPACE_PATH)
    for room_module in [
        "/static/rooms/overview-room.js",
        "/static/rooms/input-data-room.js",
        "/static/rooms/agent-workflow-console.js",
    ]:
        assert room_module in html

    app_src = read(APP_JS)
    assert "bindInteractions?.(ctx)" in app_src


# ---------------------------------------------------------------------------
# State module tests
# ---------------------------------------------------------------------------

def test_input_modes_are_gated_by_demo_mode():
    state_src = read(STATE_JS)
    # demoMode and devMode must default to false in the canonical state module
    assert "demoMode: false" in state_src
    assert "devMode: false" in state_src

    # Room context or input controller must gate preset on demoMode
    ctx_src = read(ROOM_CONTEXT_JS)
    input_src = read(INPUT_CTRL_JS)
    assert "demoMode" in ctx_src or "demoMode" in input_src
    assert "preset" in ctx_src or "preset" in input_src


def test_founder_copy_is_submission_ready():
    html = read(WORKSPACE_PATH)

    for expected in [
        "Tổng quan hồ sơ",
        "Runtime sẵn sàng",
    ]:
        assert expected in html
    for banned in [
        "Mục tiêu UX",
        "drill-down",
        "giảm tải nhận thức",
        "Founder Compass",
        "Primary CTA",
        "Room selected",
    ]:
        assert banned not in html
