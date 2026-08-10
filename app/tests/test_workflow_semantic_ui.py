from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
RUNTIME_CONTROLLER = ROOT / "frontend" / "app" / "controllers" / "runtime-controller.js"
ROOM_JS = ROOT / "frontend" / "rooms" / "agent-workflow-console.js"
TERMINAL_JS = ROOT / "frontend" / "rooms" / "agent-terminal.js"


def _node() -> str:
    executable = shutil.which("node")
    if not executable:
        pytest.skip("Node.js is required for frontend behavior tests")
    return executable


def test_runtime_events_batch_one_targeted_view_update_without_full_room_render() -> None:
    """Calling renderRoom for each token destroys terminal scroll and visible progress."""
    script = r"""
const fs = require("fs");
const vm = require("vm");
let source = fs.readFileSync(process.argv[1], "utf8");
source = source.replace(/^import[\s\S]*?;\r?\n/gm, "").replaceAll("export ", "");
const scheduled = [];
const dispatched = [];
const liveState = {
  events: [], runtimeLastSequence: 0, selectedWorkflowRunId: "",
  running: true, runtimeConnectionStatus: "idle", runtimeHasLiveEvent: false
};
const window = {
  renderRoom: () => { throw new Error("full room render is forbidden for runtime deltas"); },
  setTimeout: (callback, delay) => { scheduled.push({ callback, delay }); return scheduled.length; },
  dispatchEvent: (event) => dispatched.push(event)
};
function CustomEvent(name, init) { this.type = name; this.detail = init.detail; }
const sandbox = {
  liveState, window, CustomEvent, console, Date, Map, Set, Number, String,
  authenticatedFetch: () => {}, apiHeaders: () => ({}), apiErrorMessage: () => "",
  apiBase: "", requireAdminAction: () => true, setCurrentRoom: () => {},
  loadPersistedCase: () => {}, validateIntake: () => {},
  providerLabel: () => "", payloadHeadline: () => "", founderGateLabel: () => ""
};
vm.runInNewContext(source, sandbox);
for (let sequence = 1; sequence <= 3; sequence += 1) {
  sandbox.appendRuntimeEvent({
    event_id: `EVT-${sequence}`, run_id: "RUN-1", sequence_no: sequence,
    timestamp: `2026-07-30T10:00:0${sequence}+07:00`
  });
}
if (scheduled.length !== 1) throw new Error(`expected one timer, got ${scheduled.length}`);
if (scheduled[0].delay < 200 || scheduled[0].delay > 400) {
  throw new Error(`invalid batch delay ${scheduled[0].delay}`);
}
if (dispatched.length !== 0) throw new Error("batch flushed too early");
scheduled[0].callback();
process.stdout.write(JSON.stringify({
  eventCount: liveState.events.length,
  dispatched: dispatched.map((item) => ({ type: item.type, count: item.detail.events.length }))
}));
"""
    result = subprocess.run(
        [_node(), "-e", script, str(RUNTIME_CONTROLLER)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "eventCount": 3,
        "dispatched": [{"type": "opc:runtime-batch", "count": 3}],
    }


def test_evidence_and_founder_gates_never_render_an_agent_terminal() -> None:
    """Selecting backend-only gates must not imply an agent is thinking there."""
    script = r"""
const fs = require("fs");
const vm = require("vm");
const terminalSource = fs.readFileSync(process.argv[2], "utf8");
const roomSource = fs.readFileSync(process.argv[1], "utf8");
const selected = process.argv[3];
const window = { OPCMISRooms: {} };
vm.runInNewContext(terminalSource, { window, Intl, Date, Set, Map, Number, String });
vm.runInNewContext(roomSource, { window, Intl, Date, Set, Map, Number, String });
const event = {
  event_id: "EVT-1", run_id: "RUN-1", trace_id: "TRACE-1", sequence_no: 1,
  timestamp: "2026-07-30T10:00:01+07:00", event_type: "evidence_gate_started",
  stage: selected === "approval" ? "approval" : "evidence_gate",
  node_name: selected, status: "running", summary: "Gate check"
};
const html = window.OPCMISRooms.agents.render({
  selectedCaseId: "CASE-1", selectedRunId: "RUN-1", selectedWorkflowNode: selected,
  runtimeEvents: [event], runtimeRunning: true, runtimeConnectionStatus: "live",
  runtimeHasLiveEvent: true, runtimeAutoScroll: true, workflowRuns: [],
  currentUser: { role: "admin" }, actions: {}
});
process.stdout.write(html);
"""
    for selected in ("evidence_gate", "approval"):
        result = subprocess.run(
            [_node(), "-e", script, str(ROOM_JS), str(TERMINAL_JS), selected],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert "agent-terminal" not in result.stdout
        assert "workflow-console__gate-view" in result.stdout
        assert "workflow-console__filters" not in result.stdout


def test_runtime_batch_patches_terminal_and_progress_panels_independently() -> None:
    """A batch must update the two live surfaces without replacing the workflow room."""
    script = r"""
const fs = require("fs");
const vm = require("vm");
const terminalSource = fs.readFileSync(process.argv[2], "utf8");
const roomSource = fs.readFileSync(process.argv[1], "utf8");
const window = { OPCMISRooms: {} };
vm.runInNewContext(terminalSource, { window, Intl, Date, Set, Map, Number, String });
vm.runInNewContext(roomSource, { window, Intl, Date, Set, Map, Number, String });
const writes = { pipeline: 0, terminal: 0, progress: 0 };
const pipelinePanel = { set innerHTML(value) { writes.pipeline += 1; this.value = value; } };
const terminalPanel = { set innerHTML(value) { writes.terminal += 1; this.value = value; } };
const progressPanel = { set innerHTML(value) { writes.progress += 1; this.value = value; } };
const root = {
  querySelector(selector) {
    if (selector === "[data-runtime-pipeline-panel]") return pipelinePanel;
    if (selector === "[data-runtime-terminal-panel]") return terminalPanel;
    if (selector === "[data-runtime-progress-panel]") return progressPanel;
    return null;
  }
};
const context = {
  selectedCaseId: "CASE-1", selectedRunId: "RUN-1", selectedWorkflowNode: "finance",
  runtimeEvents: [], runtimeRunning: true, runtimeConnectionStatus: "live",
  runtimeHasLiveEvent: false, runtimeAutoScroll: true, workflowRuns: [], actions: {}
};
const event = {
  event_id: "EVT-1", run_id: "RUN-1", trace_id: "TRACE-1", sequence_no: 1,
  timestamp: "2026-07-30T10:00:01+07:00", event_type: "terminal_message_completed",
  stage: "finance", node_name: "finance", status: "completed",
  terminal_category: "agent", message_id: "MSG-1", terminal_text: "Public update"
};
window.OPCMISRooms.agents.applyRuntimeBatch(root, context, {
  events: [event], selectedRunId: "RUN-1", connectionStatus: "live",
  hasLiveEvent: true, running: true
});
const delta = {
  event_id: "EVT-2", run_id: "RUN-1", trace_id: "TRACE-1", sequence_no: 2,
  timestamp: "2026-07-30T10:00:02+07:00", event_type: "terminal_message_delta",
  stage: "finance", node_name: "finance", status: "running",
  terminal_category: "reasoning", message_id: "MSG-2", terminal_delta: "Streaming token"
};
window.OPCMISRooms.agents.applyRuntimeBatch(root, context, {
  events: [event, delta], selectedRunId: "RUN-1", connectionStatus: "live",
  hasLiveEvent: true, running: true
});
process.stdout.write(JSON.stringify({
  writes, eventCount: context.runtimeEvents.length,
  terminalContainsUpdate: terminalPanel.value.includes("Public update"),
  pipelineContainsFinance: pipelinePanel.value.includes('data-node="finance"'),
  pipelineContainsCompleted: pipelinePanel.value.includes("is-completed"),
  progressContainsConsole: progressPanel.value.includes("workflow-console__console")
}));
"""
    result = subprocess.run(
        [_node(), "-e", script, str(ROOM_JS), str(TERMINAL_JS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "writes": {"pipeline": 1, "terminal": 2, "progress": 1},
        "eventCount": 2,
        "terminalContainsUpdate": True,
        "pipelineContainsFinance": True,
        "pipelineContainsCompleted": True,
        "progressContainsConsole": True,
    }
