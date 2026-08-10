import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ROOM = ROOT / "frontend" / "rooms" / "agent-workbench-room.js"


def render_room(context: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for room renderer tests")
    script = """
const fs = require('fs'); const vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const window = { OPCMISRooms: {} };
vm.runInNewContext(source, { window, Intl, Set, Map, Number, String });
process.stdout.write(window.OPCMISRooms.decisionWorkbench.render(JSON.parse(process.argv[2])));
"""
    result = subprocess.run(
        [node, "-e", script, str(ROOM), json.dumps(context)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_workbench_renders_business_steps_and_artifact_handoff_without_telemetry():
    markup = render_room({
        "dashboardPayload": {
            "meta": {"case_id": "CASE-001"},
            "zone_agent_workflow": {"workbench": {
                "steps": [
                    {"stage": "finance", "step_type": "read_evidence", "title": "Read contract", "status": "completed", "evidence_refs": ["04_CONTRACTS:CON-004"]},
                    {"stage": "finance", "step_type": "run_calculation", "title": "Calculate cash exposure", "status": "completed", "result_summary": "Peak gap 420m"},
                    {"stage": "finance", "step_type": "handoff", "title": "Handoff to Risk", "status": "completed", "artifact_ref": "FinanceAssessment"},
                ],
                "artifacts": {"finance_assessment": {"kind": "finance_assessment", "summary": "Finance assessment complete."}},
            }},
        },
    })

    for label in ("Câu hỏi", "Bằng chứng", "Đã kiểm tra", "Kết quả", "Bàn giao"):
        assert label in markup
    assert "Finance Assessment" in markup
    assert "Technical Trace" in markup
    assert "data-open-technical-trace" in ROOM.read_text(encoding="utf-8")
    assert "[data-room='audit']" in ROOM.read_text(encoding="utf-8")
    assert "trace_id" not in markup
    assert "openai_call_started" not in markup
