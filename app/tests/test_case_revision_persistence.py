from __future__ import annotations

import sqlite3

import pytest

from opc_mis.persistence import SQLitePersistenceStore


def _create_case(store: SQLitePersistenceStore, case_id: str = "CASE-001") -> None:
    store.create_case(
        {
            "case_submission_id": case_id,
            "case_title": "An Phu opportunity",
            "request_type": "commercial_assessment",
            "requested_action": "assess_opportunity",
            "customer_hint": "An Phu",
            "created_by": "admin",
            "created_at": "2026-07-30T09:00:00+07:00",
            "current_status": "decision_ready",
        }
    )


def _revision(
    revision_id: str,
    number: int,
    *,
    parent: str | None = None,
    source: str = "initial_upload",
) -> dict:
    return {
        "revision_id": revision_id,
        "case_id": "CASE-001",
        "revision_number": number,
        "parent_revision_id": parent,
        "source": source,
        "status": "confirmed",
        "created_by": "admin",
        "created_at": f"2026-07-30T09:0{number}:00+07:00",
        "confirmed_at": f"2026-07-30T09:0{number}:30+07:00",
    }


def test_initialization_migrates_legacy_database_idempotently(tmp_path) -> None:
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE cases (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            request_type TEXT NOT NULL,
            requested_action TEXT NOT NULL,
            customer_hint TEXT NOT NULL,
            operator_note TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            current_status TEXT NOT NULL
        );
        CREATE TABLE workflow_runs (
            id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL,
            intake_id TEXT,
            trace_id TEXT NOT NULL UNIQUE,
            run_status TEXT NOT NULL,
            provider TEXT,
            model_route TEXT,
            reasoning_tier TEXT,
            estimated_complexity TEXT,
            estimated_risk_level TEXT,
            route_metadata TEXT NOT NULL DEFAULT '{}',
            result_payload TEXT,
            started_at TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE TABLE approval_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            action TEXT NOT NULL,
            note TEXT,
            acted_by TEXT NOT NULL,
            acted_at TEXT NOT NULL
        );
        """
    )
    connection.close()

    SQLitePersistenceStore(path)
    SQLitePersistenceStore(path)

    connection = sqlite3.connect(path)
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    run_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(workflow_runs)").fetchall()
    }
    approval_columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(approval_actions)").fetchall()
    }
    connection.close()

    assert {
        "case_revisions",
        "case_fact_snapshots",
        "case_fact_deltas",
        "agent_artifacts",
        "decision_reports",
    } <= tables
    assert {"revision_id", "parent_run_id", "rerun_reason", "starting_stage"} <= run_columns
    assert "decision_version" in approval_columns


def test_revision_history_is_append_only_and_survives_restart(tmp_path) -> None:
    path = tmp_path / "runtime.db"
    store = SQLitePersistenceStore(path)
    _create_case(store)
    store.create_case_revision(_revision("REV-001", 1))
    store.save_fact_snapshot(
        {
            "revision_id": "REV-001",
            "case_id": "CASE-001",
            "facts": {"payment_terms": "Net 30", "estimated_cost": 900_000_000},
            "evidence_map": {"payment_terms": ["EVD-001"]},
            "created_at": "2026-07-30T09:01:00+07:00",
        }
    )
    original = store.revision_for_case("CASE-001", "REV-001")

    store.create_case_revision(
        _revision("REV-002", 2, parent="REV-001", source="founder_revision")
    )
    store.save_fact_snapshot(
        {
            "revision_id": "REV-002",
            "case_id": "CASE-001",
            "facts": {"payment_terms": "Net 60", "estimated_cost": 900_000_000},
            "evidence_map": {"payment_terms": ["CRISIS-001"]},
            "created_at": "2026-07-30T09:02:00+07:00",
        }
    )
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
        created_at="2026-07-30T09:02:00+07:00",
    )

    restarted = SQLitePersistenceStore(path)

    assert restarted.revision_for_case("CASE-001", "REV-001") == original
    assert [item["revision_id"] for item in restarted.revisions_for_case("CASE-001")] == [
        "REV-002",
        "REV-001",
    ]
    assert restarted.fact_snapshot("CASE-001", "REV-001")["facts"]["payment_terms"] == "Net 30"
    assert restarted.fact_snapshot("CASE-001", "REV-002")["facts"]["payment_terms"] == "Net 60"
    assert restarted.fact_deltas("CASE-001", "REV-002")[0]["after"] == "Net 60"


def test_revision_invariants_reject_duplicate_and_bad_parent_but_allow_many_deltas(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _create_case(store)
    store.create_case_revision(_revision("REV-001", 1))

    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        store.create_case_revision(_revision("REV-001", 1))

    with pytest.raises(ValueError, match="parent"):
        store.create_case_revision(
            _revision("REV-002", 2, parent="REV-MISSING", source="crisis_card")
        )

    store.create_case_revision(
        _revision("REV-002", 2, parent="REV-001", source="crisis_card")
    )
    store.save_fact_deltas(
        "CASE-001",
        "REV-002",
        [
            {
                "change_type": "payment_change",
                "field": f"payment_terms_{index}",
                "before": "Net 30",
                "after": "Net 60",
                "unit": "text",
                "source_refs": ["CRISIS-001"],
            }
            for index in range(3)
        ],
        created_at="2026-07-30T09:02:00+07:00",
    )
    assert len(store.fact_deltas("CASE-001", "REV-002")) == 3


def test_artifacts_and_decision_reports_are_versioned_per_revision(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _create_case(store)
    store.create_case_revision(_revision("REV-001", 1))
    store.save_agent_artifact(
        {
            "artifact_id": "CASE-001:finance:v1",
            "case_id": "CASE-001",
            "revision_id": "REV-001",
            "run_id": "RUN-001",
            "kind": "finance_assessment",
            "produced_by": "finance_agent",
            "version": 1,
            "supersedes_artifact_id": None,
            "evidence_refs": ["09_CASHFLOW"],
            "artifact_payload": {"peak_funding_gap": 1_000_000_000},
            "created_at": "2026-07-30T09:03:00+07:00",
        }
    )
    store.save_decision_report(
        {
            "report_id": "REPORT-001",
            "case_id": "CASE-001",
            "revision_id": "REV-001",
            "run_id": "RUN-001",
            "decision_version": 1,
            "report_payload": {
                "report_id": "REPORT-001",
                "recommendation": "accept_with_conditions",
            },
            "created_at": "2026-07-30T09:04:00+07:00",
        }
    )

    assert store.artifacts_for_revision("CASE-001", "REV-001")[0]["artifact_payload"][
        "peak_funding_gap"
    ] == 1_000_000_000
    assert store.decision_report_by_version("CASE-001", 1)["report_payload"][
        "recommendation"
    ] == "accept_with_conditions"


def test_append_confirmed_revision_is_atomic_when_delta_is_invalid(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _create_case(store)
    store.create_case_revision(_revision("REV-001", 1))
    store.save_fact_snapshot(
        {
            "revision_id": "REV-001",
            "case_id": "CASE-001",
            "facts": {"payment_terms": "Net 30"},
            "evidence_map": {"payment_terms": ["EVD-001"]},
            "created_at": "2026-07-30T09:01:00+07:00",
        }
    )

    with pytest.raises(ValueError, match="at least one"):
        store.append_confirmed_revision(
            revision=_revision(
                "REV-002",
                2,
                parent="REV-001",
                source="founder_revision",
            ),
            facts={"payment_terms": "Net 60"},
            evidence_map={"payment_terms": ["CRISIS-001"]},
            deltas=[],
            created_at="2026-07-30T09:02:00+07:00",
        )

    assert store.revision_for_case("CASE-001", "REV-002") is None
    assert store.fact_snapshot("CASE-001", "REV-002") is None


def test_append_revision_and_candidate_promotion_are_one_transaction(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _create_case(store)
    store.create_case_revision(_revision("REV-001", 1))
    store.save_fact_snapshot(
        {
            "revision_id": "REV-001",
            "case_id": "CASE-001",
            "facts": {"payment_terms": "Net 30"},
            "evidence_map": {"payment_terms": ["EVD-001"]},
            "created_at": "2026-07-30T09:01:00+07:00",
        }
    )

    with pytest.raises(ValueError, match="candidate intake"):
        store.append_confirmed_revision(
            revision=_revision(
                "REV-002",
                2,
                parent="REV-001",
                source="new_document",
            ),
            facts={"payment_terms": "Net 60"},
            evidence_map={"payment_terms": ["EVD-002"]},
            deltas=[
                {
                    "change_type": "payment_change",
                    "field": "payment_terms",
                    "before": "Net 30",
                    "after": "Net 60",
                    "unit": "text",
                    "source_refs": ["EVD-002"],
                }
            ],
            created_at="2026-07-30T09:02:00+07:00",
            candidate_intake_id="INTAKE-MISSING",
        )

    assert store.revision_for_case("CASE-001", "REV-002") is None
    assert store.fact_snapshot("CASE-001", "REV-002") is None
