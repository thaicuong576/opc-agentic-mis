from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any


def audit_event(
    *,
    actor_id: str,
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: str,
    summary: str,
    case_id: str | None = None,
    run_id: str | None = None,
    trace_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    masked_fields: list[str] | None = None,
    occurred_at: str | None = None,
) -> dict[str, Any]:
    return {
        "audit_event_id": f"AUD-{uuid.uuid4().hex[:16].upper()}",
        "occurred_at": occurred_at or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "actor_id": actor_id,
        "actor_role": actor_role,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "case_id": case_id,
        "run_id": run_id,
        "trace_id": trace_id,
        "summary": summary,
        "metadata": metadata or {},
        "masked_fields": masked_fields or [],
    }
