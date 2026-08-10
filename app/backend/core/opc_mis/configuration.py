from __future__ import annotations

from pathlib import Path
from typing import Any

from opc_mis.audit import audit_event
from opc_mis.governance import (
    GovernanceConfigurationError,
    file_sha256,
    normalize_rules,
    normalized_partner_catalog,
    seed_rule_set_record,
    canonical_sha256,
)
from opc_mis.repository import WorkbookRepository


def active_governance_configuration(
    store,
    repository: WorkbookRepository,
    workbook: str | Path,
    *,
    actor: str = "system",
) -> dict[str, Any]:
    active = store.active_governance_rule_set()
    if active:
        return {**active, "source_mode": "persistence", "persisted": True}
    rules, errors = normalize_rules(repository.risk_rules())
    if errors or not rules:
        raise GovernanceConfigurationError(
            f"Team Pack governance rules are unavailable or invalid: {errors}"
        )
    record = seed_rule_set_record(
        rules,
        workbook_sha256=file_sha256(workbook),
        actor=actor,
    )
    store.publish_governance_rule_set(
        record,
        base_version=None,
        audit_event=audit_event(
            actor_id=actor,
            actor_role="system",
            action="governance_rule_set_published",
            resource_type="governance_rule_set",
            resource_id=record["id"],
            summary="Seeded Governance Rules version 1 from Team Pack.",
            metadata={"version": 1, "rules_sha256": record["rules_sha256"]},
        ),
    )
    return {**record, "source_mode": "team_pack_seed", "persisted": True}


def financial_partner_configuration(
    repository: WorkbookRepository,
    workbook: str | Path,
) -> dict[str, Any]:
    products = normalized_partner_catalog(repository.bank_products())
    workbook_path = Path(workbook)
    return {
        "source_workbook": workbook_path.name,
        "source_workbook_sha256": file_sha256(workbook_path),
        "partner_catalog_sha256": canonical_sha256(products),
        "record_count": len(products),
        "source_sheet": "11_BANK_PRODUCTS",
        "products": products,
        "read_only": True,
    }


def runtime_configuration_snapshot(
    store,
    repository: WorkbookRepository,
    workbook: str | Path,
) -> dict[str, Any]:
    governance = active_governance_configuration(store, repository, workbook)
    partners = financial_partner_configuration(repository, workbook)
    api_catalog = normalized_partner_catalog(repository.api_catalog())
    api_handling_rules = normalized_partner_catalog(repository.api_handling_rules())
    return {
        "governance": governance,
        "partners": partners,
        "api_governance": {
            "api_catalog_source_sheet": "12_API_CATALOG",
            "api_handling_source_sheet": "22_API_HANDLING_RULES",
            "api_catalog_sha256": canonical_sha256(api_catalog),
            "api_handling_rules_sha256": canonical_sha256(api_handling_rules),
            "api_catalog": api_catalog,
            "api_handling_rules": api_handling_rules,
            "mode": "reference_metadata_only",
        },
        "route_metadata": {
            "governance_rule_set_id": governance["id"],
            "governance_rule_version": governance["version"],
            "governance_rules_sha256": governance["rules_sha256"],
            "partner_catalog_sha256": partners["partner_catalog_sha256"],
            "source_workbook_sha256": partners["source_workbook_sha256"],
            "api_catalog_sha256": canonical_sha256(api_catalog),
            "api_handling_rules_sha256": canonical_sha256(api_handling_rules),
        },
    }
