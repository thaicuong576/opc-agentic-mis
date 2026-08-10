"""Read-model assembly for a persisted case and its workflow history."""

from datetime import datetime
from typing import Any

from fastapi import HTTPException

from backend.api.services.approval_operations import pending_founder_revision_composer
from backend.api.services.intake_operations import draft_with_readiness
from backend.api.services.workflow_execution import persisted_upload_revision_candidate
from opc_mis.contracts import RawCaseSubmission
from opc_mis.persistence import get_persistence_store


def load_raw_case(case_id: str) -> RawCaseSubmission:
    record = get_persistence_store().get_case(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return RawCaseSubmission.model_validate(record)


def get_case_history(case_id: str, *, role: str) -> dict[str, Any]:
    store = get_persistence_store()
    case = load_raw_case(case_id)
    documents = store.documents_for_case(case_id)
    if role == "judge_viewer":
        for item in documents:
            item["blocks"] = [
                {**block, "content": block.get("masked_preview", "")}
                for block in item.get("blocks", [])
            ]
    latest_draft = store.latest_draft(case_id)
    confirmed = store.latest_confirmed_intake(case_id)
    runs = store.runs_for_case(case_id)
    latest_run = runs[0] if runs else None
    latest_payload = (latest_run or {}).get("result_payload") or {}
    blocked_for_evidence = (
        latest_payload.get("status", {}).get("dashboard_status") == "need_more_data"
    )
    blocked_at = str((latest_run or {}).get("finished_at") or "")

    def persisted_after_block(value: Any) -> bool:
        if not blocked_at or not value:
            return False
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")) > datetime.fromisoformat(
                blocked_at.replace("Z", "+00:00")
            )
        except (TypeError, ValueError):
            return str(value) > blocked_at

    supplement_received = blocked_for_evidence and (
        any(persisted_after_block(item.get("uploaded_at")) for item in documents)
        or persisted_after_block((confirmed or {}).get("confirmed_at"))
        or case.current_status
        in {
            "documents_uploaded",
            "security_review_required",
            "security_review_confirmed",
            "intake_review_required",
            "revision_preview_ready",
            "revision_confirmed",
        }
    )
    requires_renormalization = case.current_status in {
        "documents_uploaded",
        "security_review_required",
        "security_review_confirmed",
    }
    return {
        "case": case.model_dump(mode="json"),
        "documents": documents,
        "latest_draft": draft_with_readiness(latest_draft, documents).model_dump(mode="json") if latest_draft else None,
        "confirmed_intake": confirmed,
        "candidate_intake": store.latest_candidate_intake(case_id),
        "runs": runs,
        "intake_workflow": {
            "resume_available": blocked_for_evidence,
            "blocked_run_id": (latest_run or {}).get("run_id") if blocked_for_evidence else None,
            "supplement_received": supplement_received,
            "requires_renormalization": requires_renormalization,
            "resume_from": "evidence_gate" if blocked_for_evidence else None,
        },
        "revision_candidate": persisted_upload_revision_candidate(
            store,
            case_id,
            confirmed,
        ),
        "revision_composer": pending_founder_revision_composer(store, case_id),
        "revision_conversation": store.latest_open_revision_conversation(case_id),
    }
