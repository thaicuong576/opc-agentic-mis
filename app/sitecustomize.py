from pathlib import Path
import sys

CORE_PATH = Path(__file__).resolve().parent / "backend" / "core"
if str(CORE_PATH) not in sys.path:
    sys.path.insert(0, str(CORE_PATH))
