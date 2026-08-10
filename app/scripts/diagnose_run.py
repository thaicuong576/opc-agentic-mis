"""Explain the first technical failure in one persisted workflow run."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence


ROOT = Path(__file__).resolve().parents[1]
CORE_ROOT = ROOT / "backend" / "core"
sys.path.insert(0, str(CORE_ROOT))

from opc_mis.diagnostics import diagnose_persisted_run, render_run_diagnosis
from opc_mis.persistence import get_persistence_store, reset_persistence_store


def main(argv: Sequence[str] | None = None, *, store: Any | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", help="Persisted RUN-* identifier")
    parser.add_argument(
        "--database",
        help="SQLite database path. Defaults to OPC_RUNTIME_DB_PATH/runtime default.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    if args.database and store is None:
        os.environ["PERSISTENCE_BACKEND"] = "sqlite"
        os.environ["OPC_RUNTIME_DB_PATH"] = str(Path(args.database).resolve())
        reset_persistence_store()
    active_store = store or get_persistence_store()
    try:
        diagnosis = diagnose_persisted_run(active_store, args.run_id)
    except KeyError as error:
        print(str(error), file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(diagnosis.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        print(render_run_diagnosis(diagnosis))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
