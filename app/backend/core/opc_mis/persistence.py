from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

from opc_mis.case_revisions import FactChange
from opc_mis.governance import GovernanceVersionConflict
from opc_mis.masking import mask_sensitive_payload, sanitize_display_text


class CaseDeletionBlocked(RuntimeError):
    """Raised when an active workflow makes case cleanup unsafe."""


SQLITE_SCHEMA_VERSION = 6

SQLITE_REQUIRED_COLUMNS = {
    "cases": {"id", "current_status"},
    "case_documents": {
        "id",
        "case_id",
        "sha256",
        "extractor",
        "blocks_json",
        "warnings_json",
    },
    "intake_drafts": {
        "id",
        "case_id",
        "field_confidence",
        "conflicting_fields",
        "canonicalization_events",
        "field_source",
        "conflict_resolutions",
    },
    "confirmed_intakes": {
        "id",
        "case_id",
        "evidence_map",
        "corrections",
        "lifecycle_status",
    },
    "workflow_runs": {
        "id",
        "case_id",
        "revision_id",
        "parent_run_id",
        "rerun_reason",
        "starting_stage",
    },
    "workflow_events": {"id", "run_id", "sequence_no", "payload"},
    "approval_actions": {"id", "run_id", "decision_version"},
    "case_revisions": {
        "id",
        "case_id",
        "revision_number",
        "parent_revision_id",
    },
    "case_fact_snapshots": {"revision_id", "case_id", "facts_payload"},
    "case_fact_deltas": {"id", "case_id", "revision_id", "field_name"},
    "agent_artifacts": {
        "artifact_id",
        "case_id",
        "revision_id",
        "version",
    },
    "decision_reports": {
        "report_id",
        "case_id",
        "revision_id",
        "decision_version",
    },
    "revision_conversations": {
        "id",
        "case_id",
        "parent_revision_id",
        "confirmed_revision_id",
    },
    "revision_conversation_messages": {"id", "conversation_id", "role"},
    "audit_events": {"audit_event_id", "case_id", "run_id"},
    "security_redaction_versions": {"id", "case_id", "review_payload"},
}


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS cases (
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
CREATE TABLE IF NOT EXISTS case_documents (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    document_role TEXT NOT NULL,
    uploaded_by TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    extraction_status TEXT NOT NULL,
    extracted_text TEXT,
    extracted_text_summary TEXT,
    sha256 TEXT NOT NULL DEFAULT '',
    extractor TEXT NOT NULL DEFAULT 'pending',
    blocks_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS intake_drafts (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    draft_payload TEXT NOT NULL,
    evidence_map TEXT NOT NULL,
    missing_fields TEXT NOT NULL,
    confidence_flags TEXT NOT NULL,
    field_confidence TEXT NOT NULL DEFAULT '{}',
    conflicting_fields TEXT NOT NULL DEFAULT '[]',
    canonicalization_events TEXT NOT NULL DEFAULT '[]',
    extraction_notes TEXT NOT NULL,
    created_by_model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS confirmed_intakes (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    draft_id TEXT NOT NULL,
    intake_payload TEXT NOT NULL,
    evidence_map TEXT NOT NULL DEFAULT '{}',
    corrections TEXT NOT NULL DEFAULT '[]',
    lifecycle_status TEXT NOT NULL DEFAULT 'active',
    confirmed_by TEXT NOT NULL,
    confirmed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_runs (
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
CREATE TABLE IF NOT EXISTS finance_input_snapshots (
    case_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    snapshot_payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (case_id, run_id)
);
CREATE TABLE IF NOT EXISTS workflow_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    sequence_no INTEGER NOT NULL DEFAULT 0,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_calls (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    call_payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_outputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    output_payload TEXT NOT NULL,
    openai_used INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decision_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    recommended_decision TEXT NOT NULL,
    confidence TEXT NOT NULL,
    decision_payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approval_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    action TEXT NOT NULL,
    note TEXT,
    acted_by TEXT NOT NULL,
    acted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS case_revisions (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    revision_number INTEGER NOT NULL,
    parent_revision_id TEXT,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    confirmed_at TEXT,
    UNIQUE (case_id, revision_number)
);
CREATE TABLE IF NOT EXISTS case_fact_snapshots (
    revision_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    facts_payload TEXT NOT NULL,
    evidence_map TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS case_fact_deltas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    change_type TEXT NOT NULL,
    field_name TEXT NOT NULL,
    before_payload TEXT NOT NULL,
    after_payload TEXT NOT NULL,
    unit TEXT NOT NULL,
    source_refs TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (revision_id, ordinal),
    UNIQUE (revision_id, field_name)
);
CREATE TABLE IF NOT EXISTS agent_artifacts (
    artifact_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    run_id TEXT,
    kind TEXT NOT NULL,
    produced_by TEXT NOT NULL,
    version INTEGER NOT NULL,
    supersedes_artifact_id TEXT,
    evidence_refs TEXT NOT NULL DEFAULT '[]',
    artifact_payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (case_id, kind, version)
);
CREATE TABLE IF NOT EXISTS decision_reports (
    report_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    revision_id TEXT NOT NULL UNIQUE,
    run_id TEXT,
    decision_version INTEGER NOT NULL,
    report_payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (case_id, decision_version)
);
CREATE TABLE IF NOT EXISTS revision_conversations (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    parent_revision_id TEXT NOT NULL,
    run_id TEXT,
    status TEXT NOT NULL,
    interpretation_payload TEXT NOT NULL DEFAULT '{}',
    confirmed_revision_id TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revision_conversation_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    message_payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS governance_rule_sets (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK(status IN ('active', 'superseded')),
    rules_payload TEXT NOT NULL,
    source_workbook_sha256 TEXT NOT NULL,
    rules_sha256 TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    published_by TEXT NOT NULL,
    published_at TEXT NOT NULL,
    change_note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    audit_event_id TEXT PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    case_id TEXT,
    run_id TEXT,
    trace_id TEXT,
    summary TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    masked_fields TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS security_redaction_versions (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft', 'confirmed', 'security_review_required')),
    policy_source TEXT NOT NULL,
    document_sha256 TEXT NOT NULL,
    review_payload TEXT NOT NULL,
    token_mapping TEXT NOT NULL DEFAULT '{}',
    masked_fields TEXT NOT NULL DEFAULT '[]',
    detection_summary TEXT NOT NULL DEFAULT '{}',
    token_count INTEGER NOT NULL DEFAULT 0,
    redaction_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_documents_case_id ON case_documents(case_id);
CREATE INDEX IF NOT EXISTS idx_drafts_case_id ON intake_drafts(case_id, version);
CREATE INDEX IF NOT EXISTS idx_confirmed_case_id ON confirmed_intakes(case_id, confirmed_at);
CREATE INDEX IF NOT EXISTS idx_runs_case_id ON workflow_runs(case_id, started_at);
CREATE INDEX IF NOT EXISTS idx_finance_snapshots_case_id ON finance_input_snapshots(case_id, created_at);
CREATE INDEX IF NOT EXISTS idx_events_run_id ON workflow_events(run_id, id);
CREATE INDEX IF NOT EXISTS idx_api_calls_run_id ON api_calls(run_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_governance_one_active
ON governance_rule_sets(status) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_audit_events_time ON audit_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_events_case ON audit_events(case_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_events_run ON audit_events(run_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_security_redactions_case ON security_redaction_versions(case_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_case_revisions_case ON case_revisions(case_id, revision_number DESC);
CREATE INDEX IF NOT EXISTS idx_fact_deltas_revision ON case_fact_deltas(case_id, revision_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_agent_artifacts_revision ON agent_artifacts(case_id, revision_id, kind);
CREATE INDEX IF NOT EXISTS idx_decision_reports_case ON decision_reports(case_id, decision_version DESC);
CREATE INDEX IF NOT EXISTS idx_revision_conversations_case ON revision_conversations(case_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_revision_conversation_messages ON revision_conversation_messages(conversation_id, id);
"""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    return json.loads(value)


def inspect_sqlite_schema(path: str | Path) -> dict[str, Any]:
    """Inspect a runtime database without creating or migrating it."""

    database_path = Path(path).resolve()
    if not database_path.exists():
        return {
            "ready": False,
            "database_path": str(database_path),
            "schema_version": 0,
            "expected_schema_version": SQLITE_SCHEMA_VERSION,
            "integrity": "missing",
            "missing_tables": sorted(SQLITE_REQUIRED_COLUMNS),
            "missing_columns": {},
        }

    connection = sqlite3.connect(
        f"{database_path.as_uri()}?mode=ro",
        uri=True,
        timeout=30,
    )
    connection.row_factory = sqlite3.Row
    try:
        integrity_row = connection.execute("PRAGMA quick_check").fetchone()
        integrity = str(integrity_row[0] if integrity_row else "unknown")
        version_row = connection.execute("PRAGMA user_version").fetchone()
        schema_version = int(version_row[0] if version_row else 0)
        tables = {
            str(row["name"])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        missing_tables = sorted(set(SQLITE_REQUIRED_COLUMNS) - tables)
        missing_columns: dict[str, list[str]] = {}
        for table, required_columns in SQLITE_REQUIRED_COLUMNS.items():
            if table not in tables:
                continue
            existing_columns = {
                str(row["name"])
                for row in connection.execute(
                    f"PRAGMA table_info({table})"
                ).fetchall()
            }
            missing = sorted(required_columns - existing_columns)
            if missing:
                missing_columns[table] = missing
    finally:
        connection.close()

    return {
        "ready": (
            integrity == "ok"
            and schema_version == SQLITE_SCHEMA_VERSION
            and not missing_tables
            and not missing_columns
        ),
        "database_path": str(database_path),
        "schema_version": schema_version,
        "expected_schema_version": SQLITE_SCHEMA_VERSION,
        "integrity": integrity,
        "missing_tables": missing_tables,
        "missing_columns": missing_columns,
    }


class SQLitePersistenceStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def initialize(self) -> None:
        with self._lock, self._connect() as connection:
            connection.executescript(SCHEMA_SQL)
            migrations = {
                "case_documents": {
                    "sha256": "TEXT NOT NULL DEFAULT ''",
                    "extractor": "TEXT NOT NULL DEFAULT 'pending'",
                    "blocks_json": "TEXT NOT NULL DEFAULT '[]'",
                    "warnings_json": "TEXT NOT NULL DEFAULT '[]'",
                },
                "intake_drafts": {
                    "field_confidence": "TEXT NOT NULL DEFAULT '{}'",
                    "conflicting_fields": "TEXT NOT NULL DEFAULT '[]'",
                    "canonicalization_events": "TEXT NOT NULL DEFAULT '[]'",
                    "field_source": "TEXT NOT NULL DEFAULT '{}'",
                    "conflict_resolutions": "TEXT NOT NULL DEFAULT '[]'",
                },
                "confirmed_intakes": {
                    "evidence_map": "TEXT NOT NULL DEFAULT '{}'",
                    "corrections": "TEXT NOT NULL DEFAULT '[]'",
                    "lifecycle_status": "TEXT NOT NULL DEFAULT 'active'",
                },
                "workflow_events": {
                    "sequence_no": "INTEGER NOT NULL DEFAULT 0",
                },
                "workflow_runs": {
                    "revision_id": "TEXT",
                    "parent_run_id": "TEXT",
                    "rerun_reason": "TEXT",
                    "starting_stage": "TEXT",
                },
                "approval_actions": {
                    "decision_version": "INTEGER",
                },
            }
            for table, columns in migrations.items():
                existing = {
                    row["name"]
                    for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
                }
                for column, definition in columns.items():
                    if column not in existing:
                        connection.execute(
                            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                        )
            connection.execute(f"PRAGMA user_version = {SQLITE_SCHEMA_VERSION}")

    def schema_status(self) -> dict[str, Any]:
        return inspect_sqlite_schema(self.path)

    def healthcheck(self) -> dict[str, Any]:
        try:
            with self._connect() as connection:
                version_row = connection.execute("PRAGMA user_version").fetchone()
                schema_version = int(version_row[0] if version_row else 0)
                connection.execute("SELECT 1 FROM cases LIMIT 1").fetchone()
        except sqlite3.Error:
            return {
                "ready": False,
                "backend": "sqlite",
                "schema_version": None,
            }
        return {
            "ready": schema_version == SQLITE_SCHEMA_VERSION,
            "backend": "sqlite",
            "schema_version": schema_version,
        }

    def create_case(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO cases
                (id, title, request_type, requested_action, customer_hint, operator_note,
                 created_by, created_at, current_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["case_submission_id"],
                    record["case_title"],
                    record["request_type"],
                    record["requested_action"],
                    record["customer_hint"],
                    record.get("operator_note"),
                    record["created_by"],
                    str(record["created_at"]),
                    record.get("current_status", "created"),
                ),
            )

    def update_case_status(self, case_id: str, status: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE cases SET current_status = ? WHERE id = ?",
                (status, case_id),
            )

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        if row is None:
            return None
        return {
            "case_submission_id": row["id"],
            "case_title": row["title"],
            "request_type": row["request_type"],
            "requested_action": row["requested_action"],
            "customer_hint": row["customer_hint"],
            "operator_note": row["operator_note"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "current_status": row["current_status"],
        }

    def list_cases(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, title, request_type, requested_action, customer_hint,
                       operator_note, created_by, created_at, current_status
                FROM cases
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [
            {
                "case_submission_id": row["id"],
                "case_title": row["title"],
                "request_type": row["request_type"],
                "requested_action": row["requested_action"],
                "customer_hint": row["customer_hint"],
                "operator_note": row["operator_note"],
                "created_by": row["created_by"],
                "created_at": row["created_at"],
                "current_status": row["current_status"],
            }
            for row in rows
        ]

    def add_document(self, record: dict[str, Any], extracted_text: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO case_documents
                (id, case_id, filename, mime_type, storage_path, document_role,
                 uploaded_by, uploaded_at, extraction_status, extracted_text,
                 extracted_text_summary, sha256, extractor, blocks_json, warnings_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["document_id"],
                    record["case_submission_id"],
                    record["filename"],
                    record["mime_type"],
                    record["storage_path"],
                    record["document_role"],
                    record["uploaded_by"],
                    str(record["uploaded_at"]),
                    record["extraction_status"],
                    extracted_text,
                    record.get("extracted_text_summary"),
                    record.get("sha256", ""),
                    record.get("extractor", "pending"),
                    _json(record.get("blocks", [])),
                    _json(record.get("warnings", [])),
                ),
            )

    @staticmethod
    def _finance_snapshot_is_safe(value: Any) -> bool:
        if isinstance(value, dict):
            forbidden = {"content", "raw_document_content", "token_mapping", "masked_preview"}
            if forbidden.intersection(value):
                return False
            return all(SQLitePersistenceStore._finance_snapshot_is_safe(item) for item in value.values())
        if isinstance(value, list):
            return all(SQLitePersistenceStore._finance_snapshot_is_safe(item) for item in value)
        return True

    def save_finance_input_snapshot(self, case_id: str, run_id: str, payload: dict[str, Any]) -> None:
        if not case_id or not run_id:
            raise ValueError("Finance input snapshots require case_id and run_id.")
        if not self._finance_snapshot_is_safe(payload):
            raise ValueError("Finance input snapshot cannot contain raw document content or token mappings.")
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO finance_input_snapshots
                (case_id, run_id, snapshot_payload, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (case_id, run_id, _json(payload), datetime.now(timezone.utc).isoformat()),
            )

    def get_finance_input_snapshot(self, case_id: str, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT snapshot_payload, created_at FROM finance_input_snapshots
                WHERE case_id = ? AND run_id = ?
                """,
                (case_id, run_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "case_id": case_id,
            "run_id": run_id,
            "created_at": row["created_at"],
            **_loads(row["snapshot_payload"], {}),
        }

    def documents_for_case(self, case_id: str, *, include_text: bool = False) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM case_documents WHERE case_id = ? ORDER BY uploaded_at",
                (case_id,),
            ).fetchall()
        documents = []
        for row in rows:
            item = {
                "document_id": row["id"],
                "case_submission_id": row["case_id"],
                "filename": row["filename"],
                "mime_type": row["mime_type"],
                "storage_path": row["storage_path"],
                "document_role": row["document_role"],
                "uploaded_by": row["uploaded_by"],
                "uploaded_at": row["uploaded_at"],
                "extraction_status": row["extraction_status"],
                "extracted_text_summary": row["extracted_text_summary"],
                "sha256": row["sha256"],
                "extractor": row["extractor"],
                "blocks": _loads(row["blocks_json"], []),
                "warnings": _loads(row["warnings_json"], []),
            }
            if include_text:
                item["extracted_text"] = row["extracted_text"] or ""
            documents.append(item)
        return documents

    def get_document(self, case_id: str, document_id: str, *, include_text: bool = False) -> dict[str, Any] | None:
        return next(
            (
                item
                for item in self.documents_for_case(case_id, include_text=include_text)
                if item["document_id"] == document_id
            ),
            None,
        )

    def save_security_redaction_version(self, record: dict[str, Any], *, token_mapping: dict[str, str]) -> None:
        """Persist internal mapping separately from the role-safe review payload."""
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO security_redaction_versions
                (id, case_id, status, policy_source, document_sha256, review_payload,
                 token_mapping, masked_fields, detection_summary, token_count,
                 redaction_count, created_at, approved_by, approved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["redaction_version_id"], record["case_id"], record["status"],
                    _json(record.get("policy_source", {})), _json(record.get("document_sha256", {})),
                    _json(record), _json(token_mapping), _json(record.get("masked_fields", [])),
                    _json(record.get("detection_summary", {})), int(record.get("token_count", 0)),
                    int(record.get("redaction_count", 0)), str(record["created_at"]),
                    record.get("approved_by"),
                    str(record["approved_at"]) if record.get("approved_at") else None,
                ),
            )

    def latest_security_redaction_version(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM security_redaction_versions WHERE case_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                (case_id,),
            ).fetchone()
        if row is None:
            return None
        record = _loads(row["review_payload"], {})
        return {
            **record,
            "status": row["status"],
            "approved_by": row["approved_by"],
            "approved_at": row["approved_at"],
            "token_mapping": _loads(row["token_mapping"], {}),
        }

    def confirm_security_redaction_version(self, redaction_version_id: str, *, approved_by: str, approved_at: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE security_redaction_versions SET status = 'confirmed', approved_by = ?, approved_at = ? WHERE id = ?",
                (approved_by, approved_at, redaction_version_id),
            )

    def next_draft_version(self, case_id: str) -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM intake_drafts WHERE case_id = ?",
                (case_id,),
            ).fetchone()
        return int(row["version"]) + 1

    def save_draft(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE intake_drafts SET status = 'superseded' WHERE case_id = ? AND status != 'confirmed'",
                (record["case_submission_id"],),
            )
            connection.execute(
                """
                INSERT INTO intake_drafts
                (id, case_id, version, draft_payload, evidence_map, missing_fields,
                 confidence_flags, field_confidence, conflicting_fields,
                 canonicalization_events, extraction_notes, created_by_model, created_at, status,
                 field_source, conflict_resolutions)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["draft_id"],
                    record["case_submission_id"],
                    record["version"],
                    _json(record["normalized_intake"]),
                    _json(record["evidence_map"]),
                    _json(record["missing_fields"]),
                    _json(record["confidence_flags"]),
                    _json(record.get("field_confidence", {})),
                    _json(record.get("conflicting_fields", [])),
                    _json(record.get("canonicalization_events", [])),
                    _json(record["extraction_notes"]),
                    record["created_by_model"],
                    str(record["created_at"]),
                    record["status"],
                    _json(record.get("field_source", {})),
                    _json(record.get("conflict_resolutions", [])),
                ),
            )

    def save_conflict_resolution(self, draft_id: str, resolutions: list[dict[str, Any]]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE intake_drafts SET conflict_resolutions = ? WHERE id = ?",
                (_json(resolutions), draft_id),
            )

    def latest_draft(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM intake_drafts WHERE case_id = ? ORDER BY version DESC LIMIT 1",
                (case_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "draft_id": row["id"],
            "case_submission_id": row["case_id"],
            "version": row["version"],
            "normalized_intake": _loads(row["draft_payload"], {}),
            "evidence_map": _loads(row["evidence_map"], {}),
            "missing_fields": _loads(row["missing_fields"], []),
            "confidence_flags": _loads(row["confidence_flags"], []),
            "field_confidence": _loads(row["field_confidence"], {}),
            "conflicting_fields": _loads(row["conflicting_fields"], []),
            "canonicalization_events": _loads(row["canonicalization_events"], []),
            "extraction_notes": _loads(row["extraction_notes"], []),
            "created_by_model": row["created_by_model"],
            "created_at": row["created_at"],
            "status": row["status"],
            "field_source": _loads(row["field_source"], {}),
            "conflict_resolutions": _loads(row["conflict_resolutions"], []),
        }

    def save_confirmed_intake(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            lifecycle_status = record.get("lifecycle_status", "active")
            if lifecycle_status == "active":
                connection.execute(
                    """
                    UPDATE confirmed_intakes
                    SET lifecycle_status = 'superseded'
                    WHERE case_id = ? AND lifecycle_status = 'active'
                      AND id != ?
                    """,
                    (
                        record["case_submission_id"],
                        record["confirmed_intake_id"],
                    ),
                )
            connection.execute(
                """
                INSERT OR REPLACE INTO confirmed_intakes
                (id, case_id, draft_id, intake_payload, evidence_map, corrections,
                 lifecycle_status, confirmed_by, confirmed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["confirmed_intake_id"],
                    record["case_submission_id"],
                    record["draft_id"],
                    _json(record["intake"]),
                    _json(record.get("evidence_map", {})),
                    _json(record.get("corrections", [])),
                    lifecycle_status,
                    record["confirmed_by"],
                    str(record["confirmed_at"]),
                ),
            )
            connection.execute(
                "UPDATE intake_drafts SET status = 'confirmed' WHERE id = ?",
                (record["draft_id"],),
            )

    def latest_confirmed_intake(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM confirmed_intakes
                WHERE case_id = ? AND lifecycle_status = 'active'
                ORDER BY confirmed_at DESC LIMIT 1
                """,
                (case_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "confirmed_intake_id": row["id"],
            "case_submission_id": row["case_id"],
            "draft_id": row["draft_id"],
            "intake": _loads(row["intake_payload"], {}),
            "evidence_map": _loads(row["evidence_map"], {}),
            "corrections": _loads(row["corrections"], []),
            "lifecycle_status": row["lifecycle_status"],
            "confirmed_by": row["confirmed_by"],
            "confirmed_at": row["confirmed_at"],
        }

    def latest_candidate_intake(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM confirmed_intakes
                WHERE case_id = ? AND lifecycle_status = 'candidate'
                ORDER BY confirmed_at DESC LIMIT 1
                """,
                (case_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "confirmed_intake_id": row["id"],
            "case_submission_id": row["case_id"],
            "draft_id": row["draft_id"],
            "intake": _loads(row["intake_payload"], {}),
            "evidence_map": _loads(row["evidence_map"], {}),
            "corrections": _loads(row["corrections"], []),
            "lifecycle_status": row["lifecycle_status"],
            "confirmed_by": row["confirmed_by"],
            "confirmed_at": row["confirmed_at"],
        }

    def promote_candidate_intake(
        self, case_id: str, confirmed_intake_id: str
    ) -> None:
        with self._lock, self._connect() as connection:
            candidate = connection.execute(
                """
                SELECT id FROM confirmed_intakes
                WHERE id = ? AND case_id = ? AND lifecycle_status = 'candidate'
                """,
                (confirmed_intake_id, case_id),
            ).fetchone()
            if candidate is None:
                raise ValueError("Upload candidate intake was not found.")
            connection.execute(
                """
                UPDATE confirmed_intakes
                SET lifecycle_status = 'superseded'
                WHERE case_id = ? AND lifecycle_status = 'active'
                """,
                (case_id,),
            )
            connection.execute(
                """
                UPDATE confirmed_intakes
                SET lifecycle_status = 'active'
                WHERE id = ? AND case_id = ?
                """,
                (confirmed_intake_id, case_id),
            )

    def create_run(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO workflow_runs
                (id, case_id, intake_id, trace_id, run_status, provider, model_route,
                 reasoning_tier, estimated_complexity, estimated_risk_level,
                 route_metadata, result_payload, started_at, finished_at, revision_id,
                 parent_run_id, rerun_reason, starting_stage)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["run_id"],
                    record["case_id"],
                    record.get("intake_id"),
                    record["trace_id"],
                    record.get("run_status", "running"),
                    record.get("provider"),
                    record.get("model_route"),
                    record.get("reasoning_tier"),
                    record.get("estimated_complexity"),
                    record.get("estimated_risk_level"),
                    _json(record.get("route_metadata", {})),
                    _json(record["result_payload"]) if record.get("result_payload") else None,
                    record["started_at"],
                    record.get("finished_at"),
                    record.get("revision_id"),
                    record.get("parent_run_id"),
                    record.get("rerun_reason"),
                    record.get("starting_stage"),
                ),
            )

    def claim_revision_run(
        self,
        record: dict[str, Any],
    ) -> tuple[dict[str, Any], bool]:
        """Atomically claim the permanent single attempt for a revision.

        Failed attempts are intentionally retained and reused. Retrying model
        work requires a newly confirmed dossier revision so immutable artifact
        and Decision Report versions cannot be overwritten.
        """

        revision_id = record.get("revision_id")
        if not revision_id:
            raise ValueError("Revision run claims require revision_id.")
        with self._lock, self._connect() as connection:
            existing = connection.execute(
                """
                SELECT id FROM workflow_runs
                WHERE case_id = ? AND revision_id = ?
                ORDER BY started_at ASC
                LIMIT 1
                """,
                (record["case_id"], revision_id),
            ).fetchone()
            if existing is not None:
                existing_id = existing["id"]
                claimed = False
            else:
                connection.execute(
                    """
                    INSERT INTO workflow_runs
                    (id, case_id, intake_id, trace_id, run_status, provider, model_route,
                     reasoning_tier, estimated_complexity, estimated_risk_level,
                     route_metadata, result_payload, started_at, finished_at, revision_id,
                     parent_run_id, rerun_reason, starting_stage)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record["run_id"],
                        record["case_id"],
                        record.get("intake_id"),
                        record["trace_id"],
                        record.get("run_status", "running"),
                        record.get("provider"),
                        record.get("model_route"),
                        record.get("reasoning_tier"),
                        record.get("estimated_complexity"),
                        record.get("estimated_risk_level"),
                        _json(record.get("route_metadata", {})),
                        (
                            _json(record["result_payload"])
                            if record.get("result_payload")
                            else None
                        ),
                        record["started_at"],
                        record.get("finished_at"),
                        revision_id,
                        record.get("parent_run_id"),
                        record.get("rerun_reason"),
                        record.get("starting_stage"),
                    ),
                )
                existing_id = record["run_id"]
                claimed = True
        persisted = self.get_run(existing_id)
        if persisted is None:
            raise RuntimeError("Claimed revision run could not be reloaded.")
        return persisted, claimed

    def create_case_revision(self, record: dict[str, Any]) -> None:
        revision_number = int(record["revision_number"])
        parent_revision_id = record.get("parent_revision_id")
        if revision_number == 1 and parent_revision_id:
            raise ValueError("Initial revision cannot have a parent.")
        if revision_number > 1 and not parent_revision_id:
            raise ValueError("A non-initial revision requires a parent.")
        with self._lock, self._connect() as connection:
            if revision_number > 1:
                parent = connection.execute(
                    """
                    SELECT revision_number FROM case_revisions
                    WHERE id = ? AND case_id = ?
                    """,
                    (parent_revision_id, record["case_id"]),
                ).fetchone()
                if parent is None:
                    raise ValueError("Revision parent does not exist for this case.")
                if int(parent["revision_number"]) != revision_number - 1:
                    raise ValueError("Revision parent must be the immediately previous revision.")
            connection.execute(
                """
                INSERT INTO case_revisions
                (id, case_id, revision_number, parent_revision_id, source, status,
                 created_by, created_at, confirmed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["revision_id"],
                    record["case_id"],
                    revision_number,
                    parent_revision_id,
                    record["source"],
                    record.get("status", "confirmed"),
                    record["created_by"],
                    record["created_at"],
                    record.get("confirmed_at"),
                ),
            )

    def append_confirmed_revision(
        self,
        *,
        revision: dict[str, Any],
        facts: dict[str, Any],
        evidence_map: dict[str, list[str]],
        deltas: list[dict[str, Any]],
        created_at: str,
        candidate_intake_id: str | None = None,
    ) -> None:
        """Atomically append a revision and optionally activate its upload intake."""

        if not deltas:
            raise ValueError("A revision requires at least one fact delta.")
        changes = [FactChange.model_validate(delta) for delta in deltas]
        revision_number = int(revision["revision_number"])
        parent_revision_id = revision.get("parent_revision_id")
        if revision_number <= 1 or not parent_revision_id:
            raise ValueError("A confirmed child revision requires a parent.")

        with self._lock, self._connect() as connection:
            parent = connection.execute(
                """
                SELECT revision_number FROM case_revisions
                WHERE id = ? AND case_id = ?
                """,
                (parent_revision_id, revision["case_id"]),
            ).fetchone()
            if parent is None:
                raise ValueError("Revision parent does not exist for this case.")
            if int(parent["revision_number"]) != revision_number - 1:
                raise ValueError(
                    "Revision parent must be the immediately previous revision."
                )
            if candidate_intake_id:
                candidate = connection.execute(
                    """
                    SELECT id FROM confirmed_intakes
                    WHERE id = ? AND case_id = ? AND lifecycle_status = 'candidate'
                    """,
                    (candidate_intake_id, revision["case_id"]),
                ).fetchone()
                if candidate is None:
                    raise ValueError("Upload candidate intake was not found.")
            connection.execute(
                """
                INSERT INTO case_revisions
                (id, case_id, revision_number, parent_revision_id, source, status,
                 created_by, created_at, confirmed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    revision["revision_id"],
                    revision["case_id"],
                    revision_number,
                    parent_revision_id,
                    revision["source"],
                    revision.get("status", "confirmed"),
                    revision["created_by"],
                    revision["created_at"],
                    revision.get("confirmed_at"),
                ),
            )
            connection.execute(
                """
                INSERT INTO case_fact_snapshots
                (revision_id, case_id, facts_payload, evidence_map, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    revision["revision_id"],
                    revision["case_id"],
                    _json(facts),
                    _json(evidence_map),
                    created_at,
                ),
            )
            connection.executemany(
                """
                INSERT INTO case_fact_deltas
                (case_id, revision_id, ordinal, change_type, field_name,
                 before_payload, after_payload, unit, source_refs, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        revision["case_id"],
                        revision["revision_id"],
                        ordinal,
                        change.change_type,
                        change.field,
                        _json(change.before),
                        _json(change.after),
                        change.unit,
                        _json(change.source_refs),
                        created_at,
                    )
                    for ordinal, change in enumerate(changes, start=1)
                ],
            )
            if candidate_intake_id:
                connection.execute(
                    """
                    UPDATE confirmed_intakes
                    SET lifecycle_status = 'superseded'
                    WHERE case_id = ? AND lifecycle_status = 'active'
                    """,
                    (revision["case_id"],),
                )
                connection.execute(
                    """
                    UPDATE confirmed_intakes
                    SET lifecycle_status = 'active'
                    WHERE id = ? AND case_id = ?
                    """,
                    (candidate_intake_id, revision["case_id"]),
                )

    @staticmethod
    def _revision_record(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        record = dict(row)
        record["revision_id"] = record.pop("id")
        return record

    def revision_for_case(self, case_id: str, revision_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM case_revisions WHERE case_id = ? AND id = ?",
                (case_id, revision_id),
            ).fetchone()
        return self._revision_record(row)

    def revisions_for_case(self, case_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM case_revisions
                WHERE case_id = ?
                ORDER BY revision_number DESC
                """,
                (case_id,),
            ).fetchall()
        return [record for row in rows if (record := self._revision_record(row))]

    def save_fact_snapshot(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO case_fact_snapshots
                (revision_id, case_id, facts_payload, evidence_map, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record["revision_id"],
                    record["case_id"],
                    _json(record["facts"]),
                    _json(record.get("evidence_map", {})),
                    record["created_at"],
                ),
            )

    def fact_snapshot(self, case_id: str, revision_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM case_fact_snapshots
                WHERE case_id = ? AND revision_id = ?
                """,
                (case_id, revision_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "revision_id": row["revision_id"],
            "case_id": row["case_id"],
            "facts": _loads(row["facts_payload"], {}),
            "evidence_map": _loads(row["evidence_map"], {}),
            "created_at": row["created_at"],
        }

    def save_fact_deltas(
        self,
        case_id: str,
        revision_id: str,
        deltas: list[dict[str, Any]],
        *,
        created_at: str,
    ) -> None:
        if not deltas:
            raise ValueError("A revision requires at least one fact delta.")
        changes = [FactChange.model_validate(delta) for delta in deltas]
        with self._lock, self._connect() as connection:
            connection.executemany(
                """
                INSERT INTO case_fact_deltas
                (case_id, revision_id, ordinal, change_type, field_name,
                 before_payload, after_payload, unit, source_refs, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        case_id,
                        revision_id,
                        ordinal,
                        change.change_type,
                        change.field,
                        _json(change.before),
                        _json(change.after),
                        change.unit,
                        _json(change.source_refs),
                        created_at,
                    )
                    for ordinal, change in enumerate(changes, start=1)
                ],
            )

    def fact_deltas(self, case_id: str, revision_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM case_fact_deltas
                WHERE case_id = ? AND revision_id = ?
                ORDER BY ordinal
                """,
                (case_id, revision_id),
            ).fetchall()
        return [
            {
                "change_type": row["change_type"],
                "field": row["field_name"],
                "before": _loads(row["before_payload"], None),
                "after": _loads(row["after_payload"], None),
                "unit": row["unit"],
                "source_refs": _loads(row["source_refs"], []),
            }
            for row in rows
        ]

    def save_agent_artifact(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_artifacts
                (artifact_id, case_id, revision_id, run_id, kind, produced_by,
                 version, supersedes_artifact_id, evidence_refs, artifact_payload,
                 created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["artifact_id"],
                    record["case_id"],
                    record["revision_id"],
                    record.get("run_id"),
                    record["kind"],
                    record["produced_by"],
                    record["version"],
                    record.get("supersedes_artifact_id"),
                    _json(record.get("evidence_refs", [])),
                    _json(record["artifact_payload"]),
                    record["created_at"],
                ),
            )

    def artifacts_for_revision(self, case_id: str, revision_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM agent_artifacts
                WHERE case_id = ? AND revision_id = ?
                ORDER BY version, artifact_id
                """,
                (case_id, revision_id),
            ).fetchall()
        records = []
        for row in rows:
            record = dict(row)
            record["evidence_refs"] = _loads(record["evidence_refs"], [])
            record["artifact_payload"] = _loads(record["artifact_payload"], {})
            records.append(record)
        return records

    def save_decision_report(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO decision_reports
                (report_id, case_id, revision_id, run_id, decision_version,
                 report_payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["report_id"],
                    record["case_id"],
                    record["revision_id"],
                    record.get("run_id"),
                    record["decision_version"],
                    _json(record["report_payload"]),
                    record["created_at"],
                ),
            )

    def decision_reports_for_case(self, case_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM decision_reports
                WHERE case_id = ?
                ORDER BY decision_version DESC
                """,
                (case_id,),
            ).fetchall()
        records = []
        for row in rows:
            record = dict(row)
            record["report_payload"] = _loads(record["report_payload"], {})
            records.append(record)
        return records

    def decision_report_by_version(
        self, case_id: str, decision_version: int
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM decision_reports
                WHERE case_id = ? AND decision_version = ?
                """,
                (case_id, decision_version),
            ).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["report_payload"] = _loads(record["report_payload"], {})
        return record

    def create_revision_conversation(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO revision_conversations
                (id, case_id, parent_revision_id, run_id, status,
                 interpretation_payload, confirmed_revision_id, created_by,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["conversation_id"],
                    record["case_id"],
                    record["parent_revision_id"],
                    record.get("run_id"),
                    record["status"],
                    _json(record.get("interpretation", {})),
                    record.get("confirmed_revision_id"),
                    record["created_by"],
                    record["created_at"],
                    record["updated_at"],
                ),
            )

    def update_revision_conversation(
        self,
        conversation_id: str,
        *,
        status: str,
        interpretation: dict[str, Any],
        updated_at: str,
        confirmed_revision_id: str | None = None,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                UPDATE revision_conversations
                SET status = ?, interpretation_payload = ?, updated_at = ?,
                    confirmed_revision_id = COALESCE(?, confirmed_revision_id)
                WHERE id = ?
                """,
                (
                    status,
                    _json(interpretation),
                    updated_at,
                    confirmed_revision_id,
                    conversation_id,
                ),
            )

    def append_revision_conversation_message(
        self, record: dict[str, Any]
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO revision_conversation_messages
                (conversation_id, role, content, message_payload, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record["conversation_id"],
                    record["role"],
                    record["content"],
                    _json(record.get("payload", {})),
                    record["created_at"],
                ),
            )

    def revision_conversation(
        self, case_id: str, conversation_id: str
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM revision_conversations
                WHERE case_id = ? AND id = ?
                """,
                (case_id, conversation_id),
            ).fetchone()
            if row is None:
                return None
            messages = connection.execute(
                """
                SELECT role, content, message_payload, created_at
                FROM revision_conversation_messages
                WHERE conversation_id = ?
                ORDER BY id
                """,
                (conversation_id,),
            ).fetchall()
        record = dict(row)
        record["conversation_id"] = record.pop("id")
        record["interpretation"] = _loads(
            record.pop("interpretation_payload"), {}
        )
        record["messages"] = [
            {
                "role": item["role"],
                "content": item["content"],
                "payload": _loads(item["message_payload"], {}),
                "created_at": item["created_at"],
            }
            for item in messages
        ]
        return record

    def latest_open_revision_conversation(
        self, case_id: str
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id FROM revision_conversations
                WHERE case_id = ? AND status != 'confirmed'
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (case_id,),
            ).fetchone()
        if row is None:
            return None
        return self.revision_conversation(case_id, row["id"])

    def finish_run(self, run_id: str, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                UPDATE workflow_runs
                SET run_status = ?, provider = ?, model_route = ?, reasoning_tier = ?,
                    estimated_complexity = ?, estimated_risk_level = ?, route_metadata = ?,
                    result_payload = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    record["run_status"],
                    record.get("provider"),
                    record.get("model_route"),
                    record.get("reasoning_tier"),
                    record.get("estimated_complexity"),
                    record.get("estimated_risk_level"),
                    _json(record.get("route_metadata", {})),
                    _json(record.get("result_payload", {})),
                    record.get("finished_at"),
                    run_id,
                ),
            )

    def update_run_result(
        self,
        run_id: str,
        *,
        run_status: str,
        result_payload: dict[str, Any],
        finished_at: str,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                UPDATE workflow_runs
                SET run_status = ?, result_payload = ?, finished_at = ?
                WHERE id = ?
                """,
                (run_status, _json(result_payload), finished_at, run_id),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["run_id"] = result.pop("id")
        result["route_metadata"] = _loads(result["route_metadata"], {})
        result["result_payload"] = _loads(result["result_payload"], None)
        return result

    def runs_for_case(self, case_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id FROM workflow_runs WHERE case_id = ? ORDER BY started_at DESC",
                (case_id,),
            ).fetchall()
        return [run for row in rows if (run := self.get_run(row["id"])) is not None]

    def latest_run_for_case(self, case_id: str) -> dict[str, Any] | None:
        """Read the one run needed for a portfolio row without hydrating history.

        `/cases` is called during application bootstrap.  Hydrating every run
        payload for every historical case made that small index request grow
        linearly with all past reruns, even though the caller used only the
        newest item.  Full history remains available from the case/run routes.
        """

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id
                FROM workflow_runs
                WHERE case_id = ?
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (case_id,),
            ).fetchone()
        return self.get_run(row["id"]) if row is not None else None

    def delete_case_with_dependents(
        self,
        case_id: str,
        *,
        deletion_audit: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Delete one case and every case-scoped database artifact atomically.

        SQLite's legacy schema intentionally has no foreign-key cascade for the
        runtime tables. Keep the cleanup list explicit so the operation cannot
        leave a security review, token mapping, run trace, or audit row behind.
        The caller owns document-object cleanup after this transaction succeeds.
        """
        with self._lock, self._connect() as connection:
            case = connection.execute(
                "SELECT id, current_status FROM cases WHERE id = ?", (case_id,)
            ).fetchone()
            if case is None:
                return None

            if str(case["current_status"]).lower() in {"running", "processing"}:
                raise CaseDeletionBlocked("Workflow is still running.")
            active = connection.execute(
                """
                SELECT 1 FROM workflow_runs
                WHERE case_id = ? AND lower(run_status) IN ('running', 'processing')
                LIMIT 1
                """,
                (case_id,),
            ).fetchone()
            if active is not None:
                raise CaseDeletionBlocked("Workflow is still running.")

            document_rows = connection.execute(
                "SELECT id, storage_path FROM case_documents WHERE case_id = ?", (case_id,)
            ).fetchall()
            document_paths = [row["storage_path"] for row in document_rows]
            artifact_ids = {case_id, *(row["id"] for row in document_rows)}
            for table in ("intake_drafts", "confirmed_intakes", "security_redaction_versions"):
                artifact_ids.update(
                    row["id"]
                    for row in connection.execute(
                        f"SELECT id FROM {table} WHERE case_id = ?", (case_id,)
                    ).fetchall()
                )
            run_ids = [
                row["id"]
                for row in connection.execute(
                    "SELECT id FROM workflow_runs WHERE case_id = ?", (case_id,)
                ).fetchall()
            ]

            # Preserve only a globally-scoped, tokenized deletion audit. It is
            # inserted inside the same transaction but does not retain case/run
            # identifiers, so the following case-scoped audit cleanup cannot
            # expose a deleted dossier through Audit Log.
            self._insert_audit_event(connection, deletion_audit)
            audit_clauses = ["case_id = ?"]
            audit_params: list[Any] = [case_id]
            if artifact_ids:
                artifact_placeholders = ", ".join("?" for _ in artifact_ids)
                audit_clauses.append(f"resource_id IN ({artifact_placeholders})")
                audit_params.extend(sorted(artifact_ids))
            connection.execute(
                f"DELETE FROM audit_events WHERE {' OR '.join(audit_clauses)}", audit_params
            )

            if run_ids:
                placeholders = ", ".join("?" for _ in run_ids)
                for table in (
                    "workflow_events",
                    "api_calls",
                    "agent_outputs",
                    "decision_cards",
                    "approval_actions",
                ):
                    connection.execute(
                        f"DELETE FROM {table} WHERE run_id IN ({placeholders})", run_ids
                    )
                connection.execute(
                    f"DELETE FROM audit_events WHERE run_id IN ({placeholders})", run_ids
                )
                connection.execute(
                    f"DELETE FROM workflow_runs WHERE id IN ({placeholders})", run_ids
                )

            conversation_rows = connection.execute(
                "SELECT id FROM revision_conversations WHERE case_id = ?",
                (case_id,),
            ).fetchall()
            conversation_ids = [row["id"] for row in conversation_rows]
            if conversation_ids:
                placeholders = ",".join("?" for _ in conversation_ids)
                connection.execute(
                    f"DELETE FROM revision_conversation_messages WHERE conversation_id IN ({placeholders})",
                    conversation_ids,
                )
            connection.execute(
                "DELETE FROM revision_conversations WHERE case_id = ?", (case_id,)
            )
            connection.execute("DELETE FROM decision_reports WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM agent_artifacts WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM case_fact_deltas WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM case_fact_snapshots WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM case_revisions WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM confirmed_intakes WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM intake_drafts WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM security_redaction_versions WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM case_documents WHERE case_id = ?", (case_id,))
            connection.execute("DELETE FROM cases WHERE id = ?", (case_id,))
            return {"case_id": case_id, "run_ids": run_ids, "document_paths": document_paths}

    def save_events(self, run_id: str, events: list[dict[str, Any]]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM workflow_events WHERE run_id = ?", (run_id,))
            connection.executemany(
                """
                INSERT INTO workflow_events
                (run_id, trace_id, stage, event_type, status, summary, sequence_no,
                 payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_id,
                        item["trace_id"],
                        item["stage"],
                        item["event_type"],
                        item["status"],
                        item["summary"],
                        item.get("sequence_no", 0),
                        _json(item),
                        item["timestamp"],
                    )
                    for item in events
                ],
            )

    def append_event(self, run_id: str, item: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO workflow_events
                (run_id, trace_id, stage, event_type, status, summary, sequence_no,
                 payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    item["trace_id"],
                    item["stage"],
                    item["event_type"],
                    item["status"],
                    item["summary"],
                    item.get("sequence_no", 0),
                    _json(item),
                    item["timestamp"],
                ),
            )

    def events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM workflow_events WHERE run_id = ? ORDER BY sequence_no, id",
                (run_id,),
            ).fetchall()
        return [_loads(row["payload"], {}) for row in rows]

    def approval_actions_for_run(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM approval_actions WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_api_calls(self, run_id: str, calls: list[dict[str, Any]]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM api_calls WHERE run_id = ?", (run_id,))
            connection.executemany(
                "INSERT INTO api_calls (id, run_id, trace_id, call_payload, created_at) VALUES (?, ?, ?, ?, ?)",
                [
                    (
                        call["call_id"],
                        run_id,
                        call["trace_id"],
                        _json(call),
                        call["timestamp"],
                    )
                    for call in calls
                ],
            )

    def api_calls_for_run(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT call_payload FROM api_calls WHERE run_id = ? ORDER BY created_at",
                (run_id,),
            ).fetchall()
        return [_loads(row["call_payload"], {}) for row in rows]

    def save_outputs(self, run_id: str, payload: dict[str, Any], created_at: str) -> None:
        workflow = payload.get("zone_agent_workflow", {})
        decision = payload.get("zone_decision_dashboard", {}).get("decision_card")
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM agent_outputs WHERE run_id = ?", (run_id,))
            connection.executemany(
                """
                INSERT INTO agent_outputs
                (run_id, agent_name, output_payload, openai_used, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (run_id, agent["agent_name"], _json(agent), 1, created_at)
                    for agent in workflow.get("agents", [])
                ],
            )
            if decision:
                connection.execute("DELETE FROM decision_cards WHERE run_id = ?", (run_id,))
                connection.execute(
                    """
                    INSERT INTO decision_cards
                    (run_id, recommended_decision, confidence, decision_payload, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        decision["recommended_decision"],
                        decision["confidence"],
                        _json(decision),
                        created_at,
                    ),
                )

    def save_approval_action(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO approval_actions
                (run_id, action, note, acted_by, acted_at, decision_version)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record["run_id"],
                    record["action"],
                    record.get("note"),
                    record["acted_by"],
                    record["acted_at"],
                    record.get("decision_version"),
                ),
            )

    @staticmethod
    def _governance_record(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        record = dict(row)
        record["rules_payload"] = _loads(record.get("rules_payload"), [])
        return record

    def active_governance_rule_set(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM governance_rule_sets WHERE status = 'active' ORDER BY version DESC LIMIT 1"
            ).fetchone()
        return self._governance_record(row)

    def governance_rule_set_versions(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM governance_rule_sets ORDER BY version DESC"
            ).fetchall()
        return [record for row in rows if (record := self._governance_record(row))]

    def publish_governance_rule_set(
        self,
        record: dict[str, Any],
        *,
        base_version: int | None,
        audit_event: dict[str, Any] | None = None,
    ) -> None:
        with self._lock, self._connect() as connection:
            active = connection.execute(
                "SELECT version FROM governance_rule_sets WHERE status = 'active' LIMIT 1"
            ).fetchone()
            active_version = int(active["version"]) if active else None
            if active_version != base_version:
                raise GovernanceVersionConflict(
                    f"Active governance version is {active_version}; received base_version {base_version}."
                )
            if active:
                connection.execute(
                    "UPDATE governance_rule_sets SET status = 'superseded' WHERE version = ?",
                    (active_version,),
                )
            connection.execute(
                """
                INSERT INTO governance_rule_sets
                (id, version, status, rules_payload, source_workbook_sha256, rules_sha256,
                 created_by, created_at, published_by, published_at, change_note)
                VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["version"],
                    _json(record["rules_payload"]),
                    record["source_workbook_sha256"],
                    record["rules_sha256"],
                    record["created_by"],
                    record["created_at"],
                    record["published_by"],
                    record["published_at"],
                    record["change_note"],
                ),
            )
            if audit_event:
                self._insert_audit_event(connection, audit_event)

    @staticmethod
    def _masked_audit_event(record: dict[str, Any]) -> dict[str, Any]:
        masked_metadata, summary = mask_sensitive_payload(record.get("metadata", {}))
        masked_fields = list(dict.fromkeys([
            *record.get("masked_fields", []),
            *summary.get("masked_fields", []),
        ]))
        return {
            **record,
            "summary": sanitize_display_text(str(record.get("summary", ""))),
            "metadata": masked_metadata,
            "masked_fields": masked_fields,
        }

    def _insert_audit_event(self, connection: sqlite3.Connection, record: dict[str, Any]) -> None:
        safe = self._masked_audit_event(record)
        connection.execute(
            """
            INSERT INTO audit_events
            (audit_event_id, occurred_at, actor_id, actor_role, action, resource_type,
             resource_id, case_id, run_id, trace_id, summary, metadata, masked_fields)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                safe["audit_event_id"], safe["occurred_at"], safe["actor_id"], safe["actor_role"],
                safe["action"], safe["resource_type"], safe["resource_id"], safe.get("case_id"),
                safe.get("run_id"), safe.get("trace_id"), safe["summary"],
                _json(safe.get("metadata", {})), _json(safe.get("masked_fields", [])),
            ),
        )

    def append_audit_event(self, record: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            self._insert_audit_event(connection, record)

    @staticmethod
    def _audit_record(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        record = dict(row)
        record["metadata"] = _loads(record.get("metadata"), {})
        record["masked_fields"] = _loads(record.get("masked_fields"), [])
        return record

    def get_audit_event(self, audit_event_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM audit_events WHERE audit_event_id = ?", (audit_event_id,)
            ).fetchone()
        return self._audit_record(row)

    def list_audit_events(
        self,
        *,
        actor: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        case_id: str | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("actor_id", actor), ("action", action), ("resource_type", resource_type),
            ("case_id", case_id), ("run_id", run_id), ("trace_id", trace_id),
        ):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        if date_from:
            clauses.append("occurred_at >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("occurred_at <= ?")
            params.append(date_to)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        offset = max(page - 1, 0) * page_size
        with self._connect() as connection:
            total = int(connection.execute(
                f"SELECT COUNT(*) FROM audit_events{where}", params
            ).fetchone()[0])
            rows = connection.execute(
                f"SELECT * FROM audit_events{where} ORDER BY occurred_at DESC, audit_event_id DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
        return {
            "items": [record for row in rows if (record := self._audit_record(row))],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


_STORE: Any = None
_STORE_KEY: str | None = None


def default_database_path() -> Path:
    app_root = Path(__file__).resolve().parents[3]
    configured = os.getenv("OPC_RUNTIME_DB_PATH")
    if configured:
        configured_path = Path(configured)
        return configured_path if configured_path.is_absolute() else app_root / configured_path
    current = app_root / "runtime" / "db" / "opc_mis.db"
    legacy = app_root / "runtime_data" / "opc_mis.db"
    return legacy if legacy.exists() and not current.exists() else current


def get_persistence_store():
    global _STORE, _STORE_KEY
    backend = os.getenv("PERSISTENCE_BACKEND", "sqlite").strip().lower() or "sqlite"
    if backend == "supabase":
        from opc_mis.supabase_persistence import SupabasePersistenceStore

        url = os.getenv("SUPABASE_URL", "").strip()
        service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        if not url or not service_key:
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required for Supabase persistence."
            )
        store_key = f"supabase:{url}"
        if _STORE is None or _STORE_KEY != store_key:
            _STORE = SupabasePersistenceStore(url, service_key)
            _STORE_KEY = store_key
        return _STORE
    if backend != "sqlite":
        raise ValueError("PERSISTENCE_BACKEND must be 'sqlite' or 'supabase'.")

    path = str(default_database_path().resolve())
    store_key = f"sqlite:{path}"
    if _STORE is None or _STORE_KEY != store_key:
        _STORE = SQLitePersistenceStore(path)
        _STORE_KEY = store_key
    return _STORE


def reset_persistence_store() -> None:
    global _STORE, _STORE_KEY
    _STORE = None
    _STORE_KEY = None
