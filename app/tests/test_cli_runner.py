import subprocess
import sys
from pathlib import Path

from opc_mis.run_case import render_output


def test_run_case_module_help_executes_from_app_root():
    app_root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        [sys.executable, "-m", "opc_mis.run_case", "--help"],
        cwd=app_root,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()


def test_render_output_escapes_unicode_for_windows_safe_cli():
    rendered = render_output({"summary": "flow A → flow B"})

    assert "\\u2192" in rendered
