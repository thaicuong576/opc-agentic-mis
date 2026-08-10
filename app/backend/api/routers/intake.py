"""Intake API route adapters."""

from typing import Any

from fastapi import APIRouter, Depends

from opc_mis.access_control import require_admin, require_viewer
from opc_mis.contracts import ConfirmIntakeRequest
from backend.api.services.intake_operations import (
    ConflictResolutionRequest,
    confirm_case_intake as confirm_case_intake_operation,
    EntityResolutionSelection,
    IntakeReadinessRequest,
    confirm_entity_resolution as confirm_entity_resolution_operation,
    entity_resolution,
    evidence_gate,
    get_readiness,
    latest_draft,
    preview_readiness,
    resolve_conflict,
)
from backend.api.services.normalization_operations import (
    normalize_case as normalize_case_operation,
    retry_case_normalization as retry_case_normalization_operation,
)


router = APIRouter()


@router.get("/cases/{case_id}/drafts/latest")
def latest_case_draft(case_id: str, _principal=Depends(require_viewer)):
    return latest_draft(case_id)


@router.get("/cases/{case_id}/readiness")
def case_intake_readiness(case_id: str, principal=Depends(require_viewer)):
    return get_readiness(case_id)


@router.post("/cases/{case_id}/intake/conflicts/resolve")
def resolve_intake_conflict(case_id: str, request: ConflictResolutionRequest, principal=Depends(require_admin)):
    return resolve_conflict(case_id, request, principal)


@router.post("/cases/{case_id}/readiness")
def preview_case_intake_readiness(case_id: str, request: IntakeReadinessRequest, principal=Depends(require_admin)):
    return preview_readiness(case_id, request)


@router.post("/cases/{case_id}/normalize")
def normalize_case(case_id: str, principal=Depends(require_admin)):
    return normalize_case_operation(case_id, principal)


@router.post("/cases/{case_id}/normalize/retry")
def retry_case_normalization(case_id: str, principal=Depends(require_admin)):
    return retry_case_normalization_operation(case_id, principal)


@router.post("/cases/{case_id}/confirm-intake")
def confirm_case_intake(case_id: str, request: ConfirmIntakeRequest, principal=Depends(require_admin)):
    return confirm_case_intake_operation(case_id, request, principal)


@router.get("/cases/{case_id}/entity-resolution")
def case_entity_resolution(case_id: str, _principal=Depends(require_viewer)):
    return entity_resolution(case_id)


@router.post("/cases/{case_id}/entity-resolution")
def confirm_entity_resolution(
    case_id: str,
    request: EntityResolutionSelection,
    _principal=Depends(require_admin),
):
    return confirm_entity_resolution_operation(case_id, request)


@router.post("/cases/{case_id}/evidence-gate")
def run_evidence_gate(case_id: str, _principal=Depends(require_admin)):
    return evidence_gate(case_id)
