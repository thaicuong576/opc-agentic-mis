import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.api.dependencies import load_repository, source_workbook_name, workbook_path
from opc_mis.access_control import require_admin, require_viewer
from opc_mis.configuration import active_governance_configuration, financial_partner_configuration
from opc_mis.audit import audit_event
from opc_mis.governance import ALLOWED_FIELDS, ALLOWED_OPERATORS, ALLOWED_OWNERS, ALLOWED_SEVERITIES, GovernanceVersionConflict, now_iso, rules_sha256, validate_rules
from opc_mis.persistence import get_persistence_store


router = APIRouter()


class GovernanceRulesValidateRequest(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)


class GovernanceRulesPublishRequest(GovernanceRulesValidateRequest):
    base_version: int
    change_note: str = Field(min_length=3, max_length=500)


@router.get("/configuration/governance-rules")
def governance_rules(principal=Depends(require_viewer)) -> dict[str, Any]:
    configuration = active_governance_configuration(get_persistence_store(), load_repository(), workbook_path())
    return {**configuration, "source_workbook": source_workbook_name(), "source_sheet": "13_RISK_RULES", "field_registry": sorted(ALLOWED_FIELDS), "operator_registry": sorted(ALLOWED_OPERATORS), "owner_registry": sorted(ALLOWED_OWNERS), "severity_registry": sorted(ALLOWED_SEVERITIES), "permissions": {"can_edit": principal.role == "admin", "read_only": principal.role != "admin"}}


@router.post("/configuration/governance-rules/validate")
def validate_governance_rules(request: GovernanceRulesValidateRequest, _principal=Depends(require_admin)) -> dict[str, Any]:
    return validate_rules(request.rules)


@router.put("/configuration/governance-rules")
def publish_governance_rules(request: GovernanceRulesPublishRequest, principal=Depends(require_admin)) -> dict[str, Any]:
    store = get_persistence_store()
    active = active_governance_configuration(store, load_repository(), workbook_path())
    validation = validate_rules(request.rules)
    if not validation["valid"]:
        raise HTTPException(status_code=422, detail={"error_code": "GOVERNANCE_RULES_INVALID", "user_safe_message": "Enabled Governance Rules must be valid before publication.", "errors": validation["errors"]})
    timestamp = now_iso()
    version = int(active["version"]) + 1
    record = {"id": f"GRS-{uuid.uuid4().hex[:12].upper()}", "version": version, "status": "active", "rules_payload": validation["rules"], "source_workbook_sha256": active["source_workbook_sha256"], "rules_sha256": rules_sha256(validation["rules"]), "created_by": principal.subject, "created_at": timestamp, "published_by": principal.subject, "published_at": timestamp, "change_note": request.change_note.strip()}
    publication_audit = audit_event(actor_id=principal.subject, actor_role=principal.role, action="governance_rule_set_published", resource_type="governance_rule_set", resource_id=record["id"], summary=f"Published Governance Rules version {version}.", metadata={"base_version": request.base_version, "version": version, "rules_sha256": record["rules_sha256"], "change_note": record["change_note"]})
    try:
        store.publish_governance_rule_set(record, base_version=request.base_version, audit_event=publication_audit)
    except GovernanceVersionConflict as error:
        raise HTTPException(status_code=409, detail={"error_code": "GOVERNANCE_VERSION_CONFLICT", "user_safe_message": "Governance Rules changed after this form was loaded. Reload before publishing."}) from error
    return {**record, "lifecycle_event": {"event_type": "governance_rule_set_published", "status": "completed", "summary": f"Governance Rules version {version} is active for future runs."}}


@router.get("/configuration/governance-rules/versions")
def governance_rule_versions(_principal=Depends(require_viewer)) -> dict[str, Any]:
    return {"items": [{key: value for key, value in item.items() if key != "rules_payload"} for item in get_persistence_store().governance_rule_set_versions()]}


@router.get("/configuration/financial-partners")
def financial_partners(principal=Depends(require_viewer)) -> dict[str, Any]:
    return {**financial_partner_configuration(load_repository(), workbook_path()), "permissions": {"can_edit": False, "read_only": True, "role": principal.role}}
