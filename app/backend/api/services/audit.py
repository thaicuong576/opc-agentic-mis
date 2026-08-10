from typing import Any

from opc_mis.audit import audit_event
from opc_mis.persistence import get_persistence_store


def append_audit(principal: Any, *, action: str, resource_type: str, resource_id: str, summary: str, case_id: str | None = None, run_id: str | None = None, trace_id: str | None = None, metadata: dict[str, Any] | None = None, masked_fields: list[str] | None = None) -> dict[str, Any]:
    record = audit_event(actor_id=principal.subject, actor_role=principal.role, action=action, resource_type=resource_type, resource_id=resource_id, summary=summary, case_id=case_id, run_id=run_id, trace_id=trace_id, metadata=metadata, masked_fields=masked_fields)
    get_persistence_store().append_audit_event(record)
    return record
