from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parent
APP_ROOT = BACKEND_ROOT.parents[1]
REPO_ROOT = APP_ROOT.parent
FRONTEND_ROOT = APP_ROOT / "frontend"
RUNTIME_ROOT = APP_ROOT / "runtime"
LEGACY_RUNTIME_ROOT = APP_ROOT / "runtime_data"
DEFAULT_WORKBOOK_PATH = (
    REPO_ROOT / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"
)

