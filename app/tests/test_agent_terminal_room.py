import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
TERMINAL_JS = ROOT / "frontend" / "rooms" / "agent-terminal.js"


def terminal_event(sequence: int, event_type: str, **extra: object) -> dict:
    return {
        "run_id": "RUN-TERMINAL-1",
        "trace_id": "TRACE-1",
        "span_id": f"SPAN-{sequence}",
        "sequence_no": sequence,
        "timestamp": f"2026-07-30T10:00:{sequence:02d}+07:00",
        "event_type": event_type,
        "stage": "finance",
        "node_name": "finance",
        "status": "running",
        "summary": "",
        **extra,
    }


def render_terminal(events: list[dict], selected_key: str = "finance") -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for terminal renderer tests")
    script = r"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const events = JSON.parse(process.argv[2]);
const selectedKey = process.argv[3];
const window = {};
vm.runInNewContext(source, { window, Intl, Date, Set, Map, Number, String });
const context = {
  selectedRunId: "RUN-TERMINAL-1",
  runtimeRunning: true,
  runtimeConnectionStatus: "live",
  runtimeHasLiveEvent: true
};
process.stdout.write(window.OPCMISAgentTerminal.render(context, events, selectedKey));
"""
    result = subprocess.run(
        [node, "-e", script, str(TERMINAL_JS), json.dumps(events, ensure_ascii=False), selected_key],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_terminal_uses_completed_message_as_authoritative_replay_text() -> None:
    events = [
        terminal_event(
            1,
            "terminal_message_delta",
            message_id="MSG-1",
            terminal_category="agent",
            terminal_delta="Đang đối chiếu ",
            transient=True,
        ),
        terminal_event(
            1,
            "terminal_message_delta",
            message_id="MSG-1",
            terminal_category="agent",
            terminal_delta="DUPLICATE",
            transient=True,
        ),
        terminal_event(
            2,
            "terminal_message_delta",
            message_id="MSG-1",
            terminal_category="agent",
            terminal_delta="dòng tiền.",
            transient=True,
        ),
        terminal_event(
            3,
            "terminal_message_completed",
            message_id="MSG-1",
            terminal_category="agent",
            terminal_kind="plan",
            terminal_text="Đang đối chiếu dòng tiền.",
            status="completed",
        ),
    ]

    html = render_terminal(events)

    assert html.count("Đang đối chiếu dòng tiền.") == 1
    assert "DUPLICATE" not in html
    assert 'data-message-id="MSG-1"' in html


def test_terminal_renders_structured_categories_and_escapes_event_text() -> None:
    events = [
        terminal_event(
            1,
            "terminal_message_completed",
            message_id="MSG-PLAN",
            terminal_category="reasoning",
            terminal_kind="plan",
            terminal_text="Kiểm tra <script>alert(1)</script>",
            evidence_refs=["EVD-RAW-0001"],
            status="completed",
        ),
        terminal_event(
            2,
            "tool_call_started",
            message_id="read_team_pack",
            terminal_category="tool",
            terminal_text="read_team_pack",
            tool_calls=[
                {
                    "tool_name": "read_team_pack",
                    "sheet": "09_CASHFLOW",
                    "evidence_id": "EVD-RAW-0002",
                    "document_id": "DOC-RAW-0002",
                    "artifact_id": "INTAKE-RAW:finance:v1",
                    "document_label": "cashflow_submission.xlsx",
                }
            ],
        ),
        terminal_event(
            3,
            "tool_call_completed",
            message_id="read_team_pack",
            terminal_category="result",
            terminal_text="7 authorized records retrieved",
            status="completed",
        ),
        terminal_event(
            4,
            "handoff_completed",
            message_id="FinanceAssessment",
            terminal_category="handoff",
            terminal_text="Finance Assessment → Risk Agent",
            status="completed",
        ),
    ]

    html = render_terminal(events)

    for label in ("REASONING", "TOOL", "RESULT", "HANDOFF"):
        assert label in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>" not in html
    assert "09_CASHFLOW" in html
    assert "cashflow_submission.xlsx" in html
    assert "1 nguồn bằng chứng" in html
    assert "EVD-RAW-0001" not in html
    assert "EVD-RAW-0002" not in html
    assert "DOC-RAW-0002" not in html
    assert "INTAKE-RAW:finance:v1" not in html
    assert "<i>tool_name</i>" not in html


def test_terminal_filters_to_selected_agent_and_has_accessible_live_log() -> None:
    events = [
        terminal_event(
            1,
            "terminal_message_completed",
            message_id="MSG-FIN",
            terminal_category="reasoning",
            terminal_text="Finance narration",
            status="completed",
        ),
        {
            **terminal_event(
                2,
                "terminal_message_completed",
                message_id="MSG-RISK",
                terminal_category="reasoning",
                terminal_text="Risk narration",
                status="completed",
            ),
            "stage": "risk",
            "node_name": "risk",
        },
    ]

    html = render_terminal(events, "finance")

    assert "Finance narration" in html
    assert "Risk narration" not in html
    assert 'role="log"' in html
    assert 'aria-live="polite"' in html
    assert "AGENT LIVE TERMINAL" in html


def test_terminal_empty_state_never_invents_sample_activity() -> None:
    html = render_terminal([])

    assert "Chưa có hoạt động terminal cho node này." in html
    assert "sample" not in html.lower()


def test_only_the_latest_running_terminal_row_has_a_cursor() -> None:
    html = render_terminal(
        [
            terminal_event(
                1,
                "tool_call_started",
                message_id="MSG-OLD",
                terminal_category="tool",
                terminal_text="Old running activity",
            ),
            terminal_event(
                2,
                "terminal_message_delta",
                message_id="MSG-LATEST",
                terminal_category="reasoning",
                terminal_delta="Latest running activity",
            ),
        ]
    )

    assert html.count("agent-terminal__cursor") == 1
    assert html.index("Latest running activity") < html.index("agent-terminal__cursor")


def test_terminal_does_not_guess_public_reasoning_from_legacy_runtime_events() -> None:
    html = render_terminal(
        [
            terminal_event(
                1,
                "governance_rule_not_evaluable",
                status="blocked",
                summary="Legacy technical event must stay in the transcript.",
                evidence_refs=["EVD-LEGACY-0001"],
            )
        ]
    )

    assert "Chưa có hoạt động terminal cho node này." in html
    assert "Legacy technical event" not in html
    assert "EVD-LEGACY-0001" not in html
