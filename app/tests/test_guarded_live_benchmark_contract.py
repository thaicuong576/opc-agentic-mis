import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_guarded_live_benchmark.py"


def test_guarded_live_runner_requires_explicit_live_flag():
    result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)

    assert result.returncode == 2
    assert "--live" in result.stderr


def test_guarded_live_runner_uses_the_reviewed_benchmark_input():
    source = SCRIPT.read_text(encoding="utf-8")

    assert "load_benchmark_case_inputs" in source
    assert "case_inputs.json" in source
    assert "WorkbenchEmitter" in source
