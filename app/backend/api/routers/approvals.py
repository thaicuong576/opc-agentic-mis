"""Founder approval HTTP boundary."""

from fastapi import APIRouter, Depends

from backend.api.services.approval_operations import FounderApprovalRequest, founder_approval as founder_approval_operation
from opc_mis.access_control import require_admin


router = APIRouter()


@router.post("/founder-approval")
def founder_approval(request: FounderApprovalRequest, principal=Depends(require_admin)):
    return founder_approval_operation(request, principal)
