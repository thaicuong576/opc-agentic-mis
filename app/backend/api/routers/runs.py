from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response

from backend.api.services.audit import append_audit
from backend.api.services.runtime_exports import build_runtime_log_export
from backend.api.services.runtime_state import RUN_EVENTS
from opc_mis.access_control import require_viewer
from opc_mis.persistence import get_persistence_store
from opc_mis.runtime_trace import RuntimeLogExport


router = APIRouter()


@router.get("/runs/{run_id}/runtime-log", response_model=RuntimeLogExport)
def runtime_log(run_id: str, principal=Depends(require_viewer)) -> RuntimeLogExport:
    exported = build_runtime_log_export(run_id)
    store = get_persistence_store()
    if hasattr(store, "store_binary"):
        store.store_binary("runtime-exports", f"{run_id}.json", exported.model_dump_json(indent=2).encode("utf-8"), "application/json")
    append_audit(principal, action="runtime_log_exported", resource_type="workflow_run", resource_id=run_id,
        case_id=exported.run_meta.get("case_id"), run_id=run_id, trace_id=exported.run_meta.get("trace_id"),
        summary=f"Exported masked runtime log for {run_id} as JSON.", metadata={"format": "json"})
    return exported


@router.get("/runs/{run_id}/runtime-log.txt", response_class=PlainTextResponse)
def runtime_log_text(run_id: str, principal=Depends(require_viewer)) -> Response:
    exported = build_runtime_log_export(run_id)
    store = get_persistence_store()
    lines = [
        "OPC AGENTIC MIS - NHẬT KÝ RUNTIME AN TOÀN", f"Run: {exported.run_meta['run_id']}",
        f"Trace: {exported.run_meta['trace_id']}", f"Provider: {exported.run_meta.get('provider')}",
        f"Trạng thái kết thúc: {exported.run_meta.get('terminal_state')}",
        f"Phiên bản Decision Card: {exported.run_meta.get('decision_card_version')}",
        f"Human approval: {exported.run_meta.get('human_approval_id') or 'chưa có'}", "", "TRACE",
    ]
    lines.extend(f"[{item['timestamp']}] {item['stage']} / {item['event_type']} / {item['status']}: {item['summary']}" for item in exported.trace)
    lines.extend(["", "API CALLS"])
    lines.extend(f"[{item['timestamp']}] {item['provider']} {item['purpose']} -> {item['status']} ({item.get('model_route')})" for item in exported.api_calls)
    lines.extend(["", "MASKED_FIELDS", f"Tổng vùng đã che: {exported.masking_summary['masked_field_count']}",
        f"Loại dữ liệu: {', '.join(exported.masking_summary['masked_field_types']) or 'không có'}",
        f"Policy: {exported.masking_summary['masking_policy_version']}", f"Method: {exported.masking_summary['masking_method']}",
        "Raw document text, token mapping và secrets đã được loại khỏi export."])
    append_audit(principal, action="runtime_log_exported", resource_type="workflow_run", resource_id=run_id,
        case_id=exported.run_meta.get("case_id"), run_id=run_id, trace_id=exported.run_meta.get("trace_id"),
        summary=f"Exported masked runtime log for {run_id} as TXT.", metadata={"format": "txt"})
    content = "\ufeff" + "\n".join(lines)
    if hasattr(store, "store_binary"):
        store.store_binary("runtime-exports", f"{run_id}.txt", content.encode("utf-8"), "text/plain; charset=utf-8")
    return Response(content=content.encode("utf-8"), media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{run_id}-runtime-log.txt"'})


@router.get("/runs/{run_id}/events")
def run_events(
    run_id: str,
    after_sequence: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    _principal=Depends(require_viewer),
) -> dict[str, list[dict[str, Any]]]:
    items = [event.model_dump() for event in RUN_EVENTS.get(run_id, [])]
    if not items:
        items = get_persistence_store().events_for_run(run_id)
    if not items:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    try:
        resume_after = max(after_sequence, int(last_event_id or 0))
    except ValueError:
        resume_after = after_sequence
    return {"items": [item for item in items if item.get("sequence_no", 0) > resume_after]}


@router.get("/runs/{run_id}")
def persisted_run(run_id: str, _principal=Depends(require_viewer)) -> dict[str, Any]:
    store = get_persistence_store()
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return {
        "run_id": run_id,
        "trace_id": run["trace_id"],
        "case_id": run["case_id"],
        "run_status": run["run_status"],
        "started_at": run["started_at"],
        "finished_at": run.get("finished_at"),
        "payload": run["result_payload"],
        "events": store.events_for_run(run_id),
    }
