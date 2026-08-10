from __future__ import annotations

from pathlib import Path

import pytest

from opc_mis.governance import (
    GovernanceVersionConflict,
    evaluate_rule,
    normalize_rules,
    parse_trigger_condition,
    rules_sha256,
)
from opc_mis.persistence import SQLitePersistenceStore
from opc_mis.repository import WorkbookRepository
from opc_mis.configuration import financial_partner_configuration
from opc_mis.supabase_persistence import SupabasePersistenceStore


WORKBOOK = Path(__file__).parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def test_team_pack_seeds_all_seven_structured_rules() -> None:
    repository = WorkbookRepository.from_excel(WORKBOOK)

    rules, errors = normalize_rules(repository.risk_rules())

    assert errors == []
    assert [rule["rule_id"] for rule in rules] == [f"RR-{index:03d}" for index in range(1, 8)]
    assert next(rule for rule in rules if rule["rule_id"] == "RR-005")["right_operand"] == 300000000
    assert all(rule["owner_agent"] in {
        "Data & Finance Agent",
        "Risk & Compliance Agent",
        "Decision & Partner Agent",
        "System Governance Gate",
    } for rule in rules)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("requested_amount > 300000000", ("requested_amount", ">", "literal", 300000000)),
        ("document_sent_to_partner = true", ("document_sent_to_partner", "=", "literal", True)),
        ("closing_cash < cash_reserve_minimum", ("closing_cash", "<", "field", "cash_reserve_minimum")),
    ],
)
def test_parser_supports_literal_boolean_and_field_operands(expression: str, expected: tuple) -> None:
    parsed = parse_trigger_condition(expression)
    assert (
        parsed["left_operand"],
        parsed["operator"],
        parsed["right_operand_type"],
        parsed["right_operand"],
    ) == expected


def test_parser_rejects_unknown_fields_operators_and_dynamic_code() -> None:
    for expression in (
        "unknown_field > 1",
        "requested_amount in [1, 2]",
        "__import__('os').system('whoami')",
    ):
        with pytest.raises(ValueError):
            parse_trigger_condition(expression)


def test_not_evaluable_is_not_treated_as_passed() -> None:
    rule = parse_trigger_condition("gross_margin < 0.28")
    result = evaluate_rule({"rule_id": "RR-003", **rule}, {})
    assert result["status"] == "not_evaluable"
    assert result["passed"] is False


def test_sqlite_governance_versions_are_immutable_and_optimistic(tmp_path: Path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    rules, _ = normalize_rules(WorkbookRepository.from_excel(WORKBOOK).risk_rules())
    first = {
        "id": "GRS-001",
        "version": 1,
        "status": "active",
        "rules_payload": rules,
        "source_workbook_sha256": "workbook-v1",
        "rules_sha256": rules_sha256(rules),
        "created_by": "system",
        "created_at": "2026-07-19T10:00:00+07:00",
        "published_by": "system",
        "published_at": "2026-07-19T10:00:00+07:00",
        "change_note": "Seed from Team Pack",
    }
    store.publish_governance_rule_set(first, base_version=None)
    changed = [dict(rule) for rule in rules]
    next(rule for rule in changed if rule["rule_id"] == "RR-005")["right_operand"] = 500000000
    second = {**first, "id": "GRS-002", "version": 2, "rules_payload": changed, "rules_sha256": rules_sha256(changed)}

    store.publish_governance_rule_set(second, base_version=1)

    versions = store.governance_rule_set_versions()
    assert store.active_governance_rule_set()["version"] == 2
    assert next(item for item in versions if item["version"] == 1)["rules_payload"] == rules
    with pytest.raises(GovernanceVersionConflict):
        store.publish_governance_rule_set({**second, "id": "GRS-003", "version": 3}, base_version=1)


def test_audit_events_are_append_only_filterable_and_masked(tmp_path: Path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    event = {
        "audit_event_id": "AUD-001",
        "occurred_at": "2026-07-19T10:00:00+07:00",
        "actor_id": "admin",
        "actor_role": "admin",
        "action": "case_created",
        "resource_type": "case",
        "resource_id": "CASE-001",
        "case_id": "CASE-001",
        "run_id": None,
        "trace_id": None,
        "summary": "Created case",
        "metadata": {"customer_id": "CUS-SECRET"},
        "masked_fields": ["customer_id"],
    }
    store.append_audit_event(event)

    page = store.list_audit_events(case_id="CASE-001", page=1, page_size=20)
    assert page["total"] == 1
    assert page["items"][0]["audit_event_id"] == "AUD-001"
    assert page["items"][0]["metadata"]["customer_id"] != "CUS-SECRET"
    assert not hasattr(store, "update_audit_event")
    assert not hasattr(store, "delete_audit_event")


def test_partner_configuration_reflects_source_changes(tmp_path: Path) -> None:
    class Repository:
        products = [{"bank_product_id": "P-1", "bank": "Bank A", "minimum_amount": 10}]
        def bank_products(self):
            return self.products

    workbook = tmp_path / "workbook.xlsx"
    workbook.write_bytes(b"version-one")
    repository = Repository()
    first = financial_partner_configuration(repository, workbook)
    repository.products = [{"bank_product_id": "P-1", "bank": "Bank A", "minimum_amount": 20}]
    workbook.write_bytes(b"version-two")
    second = financial_partner_configuration(repository, workbook)

    assert first["products"][0]["minimum_amount"] == 10
    assert second["products"][0]["minimum_amount"] == 20
    assert first["partner_catalog_sha256"] != second["partner_catalog_sha256"]
    assert first["source_workbook_sha256"] != second["source_workbook_sha256"]


def test_supabase_publication_uses_single_transactional_rpc() -> None:
    calls = []
    class Client:
        def request(self, method, path, **kwargs):
            calls.append((method, path, kwargs))
            return None

    store = SupabasePersistenceStore.__new__(SupabasePersistenceStore)
    store.client = Client()
    store.publish_governance_rule_set(
        {"id": "GRS-2", "version": 2, "rules_payload": [], "rules_sha256": "new"},
        base_version=1,
        audit_event={
            "audit_event_id": "AUD-2", "occurred_at": "2026-07-19T10:00:00+07:00",
            "actor_id": "admin", "actor_role": "admin", "action": "published",
            "resource_type": "governance_rule_set", "resource_id": "GRS-2",
            "summary": "Published", "metadata": {}, "masked_fields": [],
        },
    )

    assert len(calls) == 1
    assert calls[0][1] == "/rest/v1/rpc/publish_governance_rule_set"
    assert calls[0][2]["payload"]["p_base_version"] == 1


def test_sqlite_and_supabase_migrations_have_governance_audit_parity() -> None:
    sqlite_schema = (Path(__file__).parents[1] / "backend" / "core" / "opc_mis" / "persistence.py").read_text(encoding="utf-8")
    supabase_schema = (Path(__file__).parents[1] / "infra" / "supabase" / "migrations" / "001_opc_mis_runtime.sql").read_text(encoding="utf-8")
    for table in ("governance_rule_sets", "audit_events"):
        assert table in sqlite_schema and table in supabase_schema
    for column in (
        "rules_payload", "source_workbook_sha256", "rules_sha256", "change_note",
        "audit_event_id", "actor_id", "actor_role", "resource_type", "case_id",
        "run_id", "trace_id", "metadata", "masked_fields",
    ):
        assert column in sqlite_schema and column in supabase_schema
    assert "rpc/publish_governance_rule_set" in (Path(__file__).parents[1] / "backend" / "core" / "opc_mis" / "supabase_persistence.py").read_text(encoding="utf-8")

