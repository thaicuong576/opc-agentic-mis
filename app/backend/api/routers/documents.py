"""Case document upload, review, and original-file routes."""

import os
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from backend.api.services.audit import append_audit
from backend.api.services.case_storage import document_storage_root
from opc_mis.access_control import require_admin, require_viewer
from opc_mis.contracts import CaseDocument, RawCaseSubmission
from opc_mis.intake_normalization import reextract_document, store_document
from opc_mis.persistence import get_persistence_store


router = APIRouter()


def _load_case(case_id: str) -> RawCaseSubmission:
    record = get_persistence_store().get_case(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return RawCaseSubmission.model_validate(record)


@router.post("/cases/{case_id}/documents", response_model=CaseDocument)
async def upload_case_document(
    case_id: str,
    file: UploadFile = File(...),
    document_role: str = Form("other"),
    uploaded_by: str = Form("operator"),
    principal=Depends(require_admin),
) -> CaseDocument:
    case = _load_case(case_id)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded document is empty.")
    if len(content) > int(os.getenv("OPC_MAX_DOCUMENT_BYTES", "10485760")):
        raise HTTPException(status_code=413, detail="Document exceeds the configured size limit.")
    try:
        document = store_document(
            case=case,
            filename=file.filename or "document",
            mime_type=file.content_type or "application/octet-stream",
            content=content,
            document_role=document_role,
            uploaded_by=uploaded_by,
            storage_root=document_storage_root(),
            store=get_persistence_store(),
        )
        append_audit(
            principal,
            action="document_uploaded",
            resource_type="case_document",
            resource_id=document.document_id,
            case_id=case_id,
            summary=f"Uploaded and extracted document {document.filename}.",
            metadata={
                "filename": document.filename,
                "mime_type": document.mime_type,
                "extraction_status": document.extraction_status,
                "sha256": document.sha256,
            },
        )
        return document
    except OSError as error:
        raise HTTPException(status_code=500, detail="Document could not be stored.") from error


@router.get("/cases/{case_id}/documents")
def case_documents(
    case_id: str,
    principal=Depends(require_viewer),
) -> dict[str, list[dict[str, Any]]]:
    _load_case(case_id)
    items = get_persistence_store().documents_for_case(case_id)
    if principal.role == "judge_viewer":
        for item in items:
            for block in item.get("blocks", []):
                block["content"] = block.get("masked_preview", "")
    return {"items": items}


@router.get("/cases/{case_id}/documents/{document_id}/extraction")
def document_extraction(
    case_id: str,
    document_id: str,
    principal=Depends(require_viewer),
) -> dict[str, Any]:
    document = get_persistence_store().get_document(case_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document extraction was not found.")
    blocks = document.get("blocks", [])
    if principal.role == "judge_viewer":
        blocks = [
            {**block, "content": block.get("masked_preview", "")}
            for block in blocks
        ]
    return {
        "document_id": document_id,
        "extraction_status": document["extraction_status"],
        "extractor": document.get("extractor"),
        "sha256": document.get("sha256"),
        "blocks": blocks,
        "warnings": document.get("warnings", []),
    }


@router.get("/cases/{case_id}/documents/{document_id}/original")
def original_case_document(
    case_id: str,
    document_id: str,
    _principal=Depends(require_viewer),
) -> FileResponse:
    document = get_persistence_store().get_document(case_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document was not found.")

    storage_root = document_storage_root().resolve()
    source_path = (storage_root / str(document.get("storage_path", ""))).resolve()
    try:
        source_path.relative_to(storage_root)
    except ValueError as error:
        raise HTTPException(
            status_code=409,
            detail="Stored document path is outside the configured case storage.",
        ) from error
    if not source_path.is_file():
        raise HTTPException(status_code=404, detail="Stored document binary was not found.")

    return FileResponse(
        source_path,
        media_type=document.get("mime_type") or "application/octet-stream",
        filename=document.get("filename") or source_path.name,
        content_disposition_type="inline",
    )


@router.post(
    "/cases/{case_id}/documents/{document_id}/retry-extraction",
    response_model=CaseDocument,
)
def retry_document_extraction(
    case_id: str,
    document_id: str,
    _principal=Depends(require_admin),
) -> CaseDocument:
    store = get_persistence_store()
    document = store.get_document(case_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document was not found.")
    if not hasattr(store, "path"):
        raise HTTPException(
            status_code=501,
            detail="Retry extraction requires storage download support for this backend.",
        )
    source_path = document_storage_root() / document["storage_path"]
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="Stored document binary was not found.")
    return reextract_document(document, source_path.read_bytes(), store=store)
