import hashlib
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend.api.paths import LEGACY_RUNTIME_ROOT, APP_ROOT, RUNTIME_ROOT
from opc_mis.audit import audit_event


def document_storage_root() -> Path:
    configured = os.getenv("OPC_DOCUMENT_STORAGE_PATH")
    if configured:
        configured_path = Path(configured)
        return configured_path if configured_path.is_absolute() else APP_ROOT / configured_path
    current = RUNTIME_ROOT / "documents" / "case-documents"
    legacy = LEGACY_RUNTIME_ROOT / "case-documents"
    return legacy if legacy.exists() and not current.exists() else current


def case_deletion_audit(principal: Any, case_id: str) -> dict[str, Any]:
    case_reference = hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:16]
    return audit_event(
        actor_id=principal.subject,
        actor_role=principal.role,
        action="case_deleted",
        resource_type="case_cleanup",
        resource_id=f"deleted-case:{case_reference}",
        summary="Deleted a case and its dependent runtime artifacts.",
        metadata={"case_reference": case_reference},
    )


def stage_local_case_documents(case_id: str) -> tuple[Path | None, Path | None]:
    if os.getenv("PERSISTENCE_BACKEND", "sqlite").strip().lower() == "supabase":
        return None, None
    storage_root = document_storage_root()
    source = storage_root / case_id
    if not source.exists():
        return None, None
    if source.resolve().parent != storage_root.resolve():
        raise HTTPException(status_code=500, detail="Case document storage path is invalid.")
    staging_root = storage_root / ".deleting"
    staging_root.mkdir(parents=True, exist_ok=True)
    staged = staging_root / f"{case_id}-{uuid.uuid4().hex}"
    source.replace(staged)
    return source, staged


def restore_staged_case_documents(source: Path | None, staged: Path | None) -> None:
    if source is not None and staged is not None and staged.exists() and not source.exists():
        staged.replace(source)
