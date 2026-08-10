from __future__ import annotations

from typing import Any

from opc_mis.contracts import CasePackage
from opc_mis.runtime_events import current_runtime_emitter


class EvidenceAccessError(ValueError):
    pass


def read_evidence(
    case_package: CasePackage,
    evidence_id: str,
    requested_scope: str,
    *,
    max_characters: int = 4000,
) -> dict[str, Any]:
    if not evidence_id or not requested_scope:
        raise EvidenceAccessError("Evidence ID and requested scope are required.")
    emitter = current_runtime_emitter()
    if emitter:
        emitter.emit(
            "evidence_tool_started",
            stage="evidence_access",
            status="running",
            summary=f"Reading controlled evidence reference {evidence_id}.",
            input_reference=f"evidence:{evidence_id}",
            tool_calls=[{"tool": "read_evidence", "scope": requested_scope}],
            evidence_refs=[evidence_id],
            masked_fields=case_package.masked_fields,
        )
    for document in case_package.source_documents:
        for block in document.get("blocks", []):
            if block.get("evidence_id") != evidence_id:
                continue
            masked_content = str(block.get("masked_preview") or "")[:max_characters]
            result = {
                "evidence_id": evidence_id,
                "document_id": document.get("document_id"),
                "requested_scope": requested_scope,
                "content": masked_content,
                "source_location": block.get("source_location", {}),
                "truncated": len(str(block.get("masked_preview") or "")) > max_characters,
            }
            if emitter:
                emitter.emit(
                    "evidence_tool_completed",
                    stage="evidence_access",
                    status="completed",
                    summary=f"Controlled evidence reference {evidence_id} was returned with masking.",
                    input_reference=f"evidence:{evidence_id}",
                    output_reference=f"masked-evidence:{evidence_id}",
                    tool_calls=[{"tool": "read_evidence", "scope": requested_scope, "status": "completed"}],
                    evidence_refs=[evidence_id],
                    masked_fields=case_package.masked_fields,
                )
            return result
    if emitter:
        emitter.emit(
            "evidence_tool_failed",
            stage="evidence_access",
            status="failed",
            summary=f"Evidence reference {evidence_id} was outside the current case scope.",
            input_reference=f"evidence:{evidence_id}",
            evidence_refs=[evidence_id],
        )
    raise EvidenceAccessError("Evidence does not belong to the current case package.")
