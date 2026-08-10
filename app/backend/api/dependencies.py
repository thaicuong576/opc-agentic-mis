import os
from pathlib import Path

from fastapi import HTTPException

from backend.api.paths import DEFAULT_WORKBOOK_PATH
from opc_mis.repository import WorkbookRepository


def workbook_path() -> Path:
    configured = os.getenv("OPC_WORKBOOK_PATH")
    return Path(configured) if configured else DEFAULT_WORKBOOK_PATH


def source_workbook_name() -> str:
    return workbook_path().name


def load_repository() -> WorkbookRepository:
    path = workbook_path()
    if not path.exists():
        raise HTTPException(status_code=500, detail={"error_code": "WORKBOOK_LOAD_FAILED", "message": f"Workbook not found: {path}"})
    return WorkbookRepository.from_excel(path)
