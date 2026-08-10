"""Write a read-only Team Pack inventory for decision benchmark authors."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_ROOT.parent
CORE_ROOT = APP_ROOT / "backend" / "core"
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

from opc_mis.benchmark import audit_team_pack


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workbook",
        type=Path,
        default=REPO_ROOT / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    inventory = audit_team_pack(args.workbook)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

