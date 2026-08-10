from typing import Any
from datetime import datetime, timezone
from pathlib import Path
import shutil
import uuid

from fastapi import APIRouter, Depends, HTTPException

from backend.api.services.audit import append_audit
from backend.api.services.case_storage import (
    case_deletion_audit,
    restore_staged_case_documents,
    stage_local_case_documents,
)
from backend.api.services.case_history import get_case_history
from backend.api.services.runtime_state import RUN_EVENTS, RUN_TRACE_IDS
from opc_mis.access_control import require_viewer
from opc_mis.access_control import require_admin
from opc_mis.contracts import RawCaseSubmission, RawCaseSubmissionCreate
from opc_mis.persistence import CaseDeletionBlocked, get_persistence_store


router = APIRouter()


@router.get("/cases")
def list_cases(_principal=Depends(require_viewer)) -> dict[str, list[dict[str, Any]]]:
    store = get_persistence_store()
    return {
        "items": [
            {
                **case,
                "latest_run": store.latest_run_for_case(case["case_submission_id"]),
            }
            for case in store.list_cases()
        ]
    }


@router.get("/cases/{case_id}")
def case_history(case_id: str, principal=Depends(require_viewer)) -> dict[str, Any]:
    return get_case_history(case_id, role=principal.role)


@router.post("/cases", response_model=RawCaseSubmission)
def create_case(
    request: RawCaseSubmissionCreate,
    principal=Depends(require_admin),
) -> RawCaseSubmission:
    case_data = request.model_dump()
    case_data["created_by"] = request.created_by or principal.subject
    record = RawCaseSubmission(
        **case_data,
        case_submission_id=f"CASE-{uuid.uuid4().hex[:12].upper()}",
        created_at=datetime.now(timezone.utc).astimezone(),
        current_status="created",
    )
    get_persistence_store().create_case(record.model_dump())
    append_audit(
        principal,
        action="case_created",
        resource_type="case",
        resource_id=record.case_submission_id,
        case_id=record.case_submission_id,
        summary=f"Created case {record.case_submission_id}.",
        metadata={"case_title": record.case_title},
    )
    return record


@router.delete("/cases/{case_id}")
def delete_case(case_id: str, principal=Depends(require_admin)) -> dict[str, Any]:
    store = get_persistence_store()
    if store.get_case(case_id) is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    source: Path | None = None
    staged: Path | None = None
    try:
        source, staged = stage_local_case_documents(case_id)
        deleted = store.delete_case_with_dependents(
            case_id,
            deletion_audit=case_deletion_audit(principal, case_id),
        )
    except CaseDeletionBlocked as error:
        restore_staged_case_documents(source, staged)
        raise HTTPException(status_code=409, detail="Không thể xóa khi workflow đang chạy.") from error
    except Exception as error:
        restore_staged_case_documents(source, staged)
        raise HTTPException(status_code=500, detail="Không thể xóa hồ sơ an toàn. Vui lòng thử lại.") from error
    if deleted is None:
        restore_staged_case_documents(source, staged)
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    try:
        if staged is not None and staged.exists():
            shutil.rmtree(staged)
    except OSError as error:
        raise HTTPException(status_code=500, detail="Hồ sơ đã được xóa nhưng dọn file đang chờ xử lý.") from error
    for run_id in deleted.get("run_ids", []):
        RUN_EVENTS.pop(run_id, None)
        RUN_TRACE_IDS.pop(run_id, None)
    return {"case_id": case_id, "deleted": True}
