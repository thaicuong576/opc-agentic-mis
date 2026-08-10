from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse

from backend.api.services.audit import append_audit
from opc_mis.access_control import require_viewer
from opc_mis.persistence import get_persistence_store


router = APIRouter()


def audit_filters(*, actor: str | None, action: str | None, resource_type: str | None, case_id: str | None, run_id: str | None, trace_id: str | None, date_from: str | None, date_to: str | None, page: int, page_size: int) -> dict[str, Any]:
    return {"actor": actor, "action": action, "resource_type": resource_type, "case_id": case_id, "run_id": run_id, "trace_id": trace_id, "date_from": date_from, "date_to": date_to, "page": page, "page_size": page_size}


@router.get("/audit-events")
def list_audit_events(actor: str | None = None, action: str | None = None, resource_type: str | None = None, case_id: str | None = None, run_id: str | None = None, trace_id: str | None = None, date_from: str | None = None, date_to: str | None = None, page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200), _principal=Depends(require_viewer)) -> dict[str, Any]:
    return get_persistence_store().list_audit_events(**audit_filters(actor=actor, action=action, resource_type=resource_type, case_id=case_id, run_id=run_id, trace_id=trace_id, date_from=date_from, date_to=date_to, page=page, page_size=page_size))


@router.get("/audit-events/export")
def export_audit_events(format: str = Query(default="json", pattern="^(json|txt)$"), actor: str | None = None, action: str | None = None, resource_type: str | None = None, case_id: str | None = None, run_id: str | None = None, trace_id: str | None = None, date_from: str | None = None, date_to: str | None = None, principal=Depends(require_viewer)):
    result = get_persistence_store().list_audit_events(**audit_filters(actor=actor, action=action, resource_type=resource_type, case_id=case_id, run_id=run_id, trace_id=trace_id, date_from=date_from, date_to=date_to, page=1, page_size=200))
    append_audit(principal, action="audit_log_exported", resource_type="audit_log", resource_id="filtered-audit-events", summary=f"Exported {result['total']} masked audit events as {format}.", metadata={"format": format, "filters": {"actor": actor, "action": action, "resource_type": resource_type, "case_id": case_id, "run_id": run_id, "trace_id": trace_id}})
    if format == "json":
        return result
    lines = ["OPC AGENTIC MIS - AUDIT LOG", f"Events: {result['total']}", ""]
    lines.extend(f"[{item['occurred_at']}] {item['actor_id']} | {item['action']} | {item['resource_type']}:{item['resource_id']} | {item['summary']}" for item in result["items"])
    return PlainTextResponse("\n".join(lines), headers={"Content-Disposition": 'attachment; filename="opc-mis-audit-log.txt"'})


@router.get("/audit-events/{audit_event_id}")
def audit_event_detail(audit_event_id: str, _principal=Depends(require_viewer)) -> dict[str, Any]:
    item = get_persistence_store().get_audit_event(audit_event_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Audit event not found: {audit_event_id}")
    return item
