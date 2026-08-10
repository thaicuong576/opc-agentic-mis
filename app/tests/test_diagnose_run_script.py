import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "diagnose_run.py"


def load_script_module():
    spec = importlib.util.spec_from_file_location("diagnose_run_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeStore:
    @staticmethod
    def get_run(run_id):
        if run_id == "RUN-MISSING":
            return None
        return {
            "run_id": run_id,
            "case_id": "CASE-001",
            "trace_id": "TRACE-001",
            "run_status": "failed",
        }

    @staticmethod
    def events_for_run(_run_id):
        return [{
            "sequence_no": 1,
            "stage": "risk",
            "event_type": "terminal_error",
            "status": "blocked",
            "error_id": "ERR-001",
            "error_code": "RISK_PROVIDER_REQUEST_FAILED",
            "diagnostic_ref": "server-log:ERR-001",
            "attempt": 2,
            "summary": "Risk provider request failed.",
        }]

    @staticmethod
    def api_calls_for_run(_run_id):
        return [{"purpose": "risk_analysis", "status": "failed"}]


def test_diagnose_run_cli_prints_causal_summary(capsys):
    module = load_script_module()

    exit_code = module.main(["RUN-001"], store=FakeStore())

    output = capsys.readouterr()
    assert exit_code == 0
    assert "Failed stage: risk" in output.out
    assert "Error: RISK_PROVIDER_REQUEST_FAILED" in output.out
    assert "Diagnostic: server-log:ERR-001" in output.out
    assert "Inspect: opc_mis.agents.risk" in output.out


def test_diagnose_run_cli_returns_two_for_unknown_run(capsys):
    module = load_script_module()

    exit_code = module.main(["RUN-MISSING"], store=FakeStore())

    output = capsys.readouterr()
    assert exit_code == 2
    assert "RUN-MISSING" in output.err
