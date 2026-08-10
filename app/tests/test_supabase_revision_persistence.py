from __future__ import annotations

from typing import Any

from opc_mis.supabase_persistence import SupabasePersistenceStore


class RecordingSupabaseStore(SupabasePersistenceStore):
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.rows: dict[str, list[dict[str, Any]]] = {}

    def _insert(self, table: str, payload: dict | list[dict]) -> None:
        self.calls.append(("insert", table, payload))

    def _select(
        self,
        table: str,
        *,
        filters: dict[str, str] | None = None,
        order: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append(
            (
                "select",
                table,
                {"filters": filters or {}, "order": order, "limit": limit},
            )
        )
        return list(self.rows.get(table, []))

    def _rpc(self, function: str, payload: dict[str, Any]) -> Any:
        self.calls.append(("rpc", function, payload))
        return None


def test_supabase_revision_write_uses_append_only_table_and_shape() -> None:
    store = RecordingSupabaseStore()

    store.create_case_revision(
        {
            "revision_id": "REV-002",
            "case_id": "CASE-001",
            "revision_number": 2,
            "parent_revision_id": "REV-001",
            "source": "founder_revision",
            "status": "confirmed",
            "created_by": "admin",
            "created_at": "2026-07-30T09:02:00+07:00",
            "confirmed_at": "2026-07-30T09:02:30+07:00",
        }
    )

    assert store.calls == [
        (
            "insert",
            "case_revisions",
            {
                "id": "REV-002",
                "case_id": "CASE-001",
                "revision_number": 2,
                "parent_revision_id": "REV-001",
                "source": "founder_revision",
                "status": "confirmed",
                "created_by": "admin",
                "created_at": "2026-07-30T09:02:00+07:00",
                "confirmed_at": "2026-07-30T09:02:30+07:00",
            },
        )
    ]


def test_supabase_fact_delta_write_preserves_typed_values_and_ordinal() -> None:
    store = RecordingSupabaseStore()

    store.save_fact_deltas(
        "CASE-001",
        "REV-002",
        [
            {
                "change_type": "payment_change",
                "field": "payment_terms",
                "before": "Net 30",
                "after": "Net 60",
                "unit": "text",
                "source_refs": ["CRISIS-001"],
            }
        ],
        created_at="2026-07-30T09:02:30+07:00",
    )

    assert store.calls[0] == (
        "insert",
        "case_fact_deltas",
        [
            {
                "case_id": "CASE-001",
                "revision_id": "REV-002",
                "ordinal": 1,
                "change_type": "payment_change",
                "field_name": "payment_terms",
                "before_payload": "Net 30",
                "after_payload": "Net 60",
                "unit": "text",
                "source_refs": ["CRISIS-001"],
                "created_at": "2026-07-30T09:02:30+07:00",
            }
        ],
    )


def test_supabase_report_read_uses_case_and_decision_version_filters() -> None:
    store = RecordingSupabaseStore()
    store.rows["decision_reports"] = [
        {
            "report_id": "REPORT-002",
            "case_id": "CASE-001",
            "revision_id": "REV-002",
            "decision_version": 2,
            "report_payload": {"recommendation": "accept_with_conditions"},
        }
    ]

    report = store.decision_report_by_version("CASE-001", 2)

    assert report["report_id"] == "REPORT-002"
    assert store.calls == [
        (
            "select",
            "decision_reports",
            {
                "filters": {
                    "case_id": "eq.CASE-001",
                    "decision_version": "eq.2",
                },
                "order": None,
                "limit": 1,
            },
        )
    ]


def test_supabase_confirmed_revision_uses_one_transactional_rpc() -> None:
    store = RecordingSupabaseStore()
    revision = {
        "revision_id": "REV-002",
        "case_id": "CASE-001",
        "revision_number": 2,
        "parent_revision_id": "REV-001",
        "source": "founder_revision",
        "status": "confirmed",
        "created_by": "founder",
        "created_at": "2026-07-30T09:02:00+07:00",
        "confirmed_at": "2026-07-30T09:02:00+07:00",
    }
    delta = {
        "change_type": "payment_change",
        "field": "payment_terms",
        "before": "Net 30",
        "after": "Net 60",
        "unit": "text",
        "source_refs": ["CRISIS-001"],
    }

    store.append_confirmed_revision(
        revision=revision,
        facts={"payment_terms": "Net 60"},
        evidence_map={"payment_terms": ["CRISIS-001"]},
        deltas=[delta],
        created_at=revision["created_at"],
        candidate_intake_id="INTAKE-UPLOAD-002",
    )

    assert store.calls == [
        (
            "rpc",
            "append_confirmed_case_revision",
            {
                "p_revision": revision,
                "p_facts": {"payment_terms": "Net 60"},
                "p_evidence_map": {"payment_terms": ["CRISIS-001"]},
                "p_deltas": [delta],
                "p_created_at": revision["created_at"],
                "p_candidate_intake_id": "INTAKE-UPLOAD-002",
            },
        )
    ]


def test_supabase_no_material_upload_promotion_uses_transactional_rpc() -> None:
    store = RecordingSupabaseStore()

    store.promote_candidate_intake("CASE-001", "INTAKE-UPLOAD-002")

    assert store.calls == [
        (
            "rpc",
            "promote_upload_candidate_intake",
            {
                "p_case_id": "CASE-001",
                "p_candidate_intake_id": "INTAKE-UPLOAD-002",
            },
        )
    ]


def test_supabase_revision_run_claim_uses_database_lease_rpc() -> None:
    store = RecordingSupabaseStore()
    record = {
        "run_id": "RUN-002",
        "case_id": "CASE-001",
        "trace_id": "TRACE-002",
        "run_status": "running",
        "revision_id": "REV-002",
        "started_at": "2026-07-30T09:02:00+07:00",
    }

    persisted, claimed = store.claim_revision_run(record)

    assert claimed is True
    assert persisted == record
    assert store.calls == [
        ("rpc", "claim_case_revision_run", {"p_run": record})
    ]
