"""HTTP boundaries for live workflow execution and SSE replay."""

import time
from threading import Thread
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from backend.api.services.workflow_execution import (
    RunCaseRequest, RunCaseResponse, confirmed_case_run_arguments, execute_run,
    new_run_id, providers, stream_case_response,
)
from backend.api.services.streaming import sse_message
from backend.api.services.runtime_state import RUN_TRACE_IDS
from opc_mis.access_control import require_admin, require_viewer


router = APIRouter()


@router.post("/run-case", response_model=RunCaseResponse)
def run_case_route(request: RunCaseRequest, principal=Depends(require_admin)) -> RunCaseResponse:
    return execute_run(request, actor_id=principal.subject, actor_role=principal.role)


@router.post("/run-case/stream")
def run_intake_stream(request: RunCaseRequest, principal=Depends(require_admin)) -> StreamingResponse:
    return stream_case_response(request, actor_id=principal.subject, actor_role=principal.role)


@router.post("/cases/{case_id}/run", status_code=202)
def run_confirmed_case(case_id: str, principal=Depends(require_admin)) -> dict[str, str]:
    arguments = confirmed_case_run_arguments(case_id, principal)
    run_id, trace_id = new_run_id(), providers.new_trace(); RUN_TRACE_IDS[run_id] = trace_id
    def worker() -> None:
        try:
            execute_run(run_id=run_id, trace_id=trace_id, **arguments)
        except Exception:
            return
    Thread(target=worker, name=f"opc-mis-{run_id}", daemon=True).start()
    return {"run_id": run_id, "trace_id": trace_id, "case_id": case_id}


@router.post("/cases/{case_id}/run/stream")
def run_confirmed_case_stream(case_id: str, principal=Depends(require_admin)) -> StreamingResponse:
    arguments = confirmed_case_run_arguments(case_id, principal)
    request = arguments.pop("request")
    return stream_case_response(request, **arguments)


@router.get("/runs/{run_id}/stream")
def reconnect_run_stream(run_id: str, after_sequence: int = Query(default=0, ge=0), last_event_id: str | None = Header(default=None, alias="Last-Event-ID"), _principal=Depends(require_viewer)) -> StreamingResponse:
    try:
        resume_after = max(after_sequence, int(last_event_id or 0))
    except ValueError:
        resume_after = after_sequence
    def replay():
        cursor = resume_after; idle_polls = 0
        while True:
            store = providers.store(); events = store.events_for_run(run_id)
            pending = [item for item in events if item.get("sequence_no", 0) > cursor]
            for item in pending:
                cursor = item.get("sequence_no", cursor); yield sse_message(item["event_type"], item, event_id=cursor)
            run = store.get_run(run_id)
            if run is None:
                yield sse_message("stream_error", {"error_code": "RUN_NOT_FOUND", "run_id": run_id}); return
            if run["run_status"] != "running" and not pending:
                return
            idle_polls += 1
            if not pending and idle_polls % 4 == 0:
                yield ": heartbeat\n\n"
            time.sleep(0.25)
    return StreamingResponse(replay(), media_type="text/event-stream")
