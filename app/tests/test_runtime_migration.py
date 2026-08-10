from __future__ import annotations

import sqlite3
from pathlib import Path

from opc_mis.persistence import (
    SCHEMA_SQL,
    SQLITE_SCHEMA_VERSION,
    SQLitePersistenceStore,
    inspect_sqlite_schema,
)
from scripts.migrate_runtime import migrate_database


def _legacy_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            """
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
            )
            """
        )
        connection.executescript(SCHEMA_SQL)
        connection.execute("PRAGMA user_version = 0")
        connection.commit()
    finally:
        connection.close()


def test_sqlite_migration_backs_up_upgrades_and_verifies_legacy_database(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "runtime" / "db" / "opc_mis.db"
    database_path.parent.mkdir(parents=True)
    _legacy_database(database_path)

    before = inspect_sqlite_schema(database_path)
    assert before["ready"] is False
    assert before["schema_version"] == 0

    result = migrate_database(database_path)

    assert result["ready"] is True
    assert result["schema_version"] == SQLITE_SCHEMA_VERSION
    backup_path = Path(result["backup_path"])
    assert backup_path.is_file()
    assert backup_path.parent == tmp_path / "runtime" / "backups"
    backup_status = inspect_sqlite_schema(backup_path)
    assert backup_status["schema_version"] == 0
    assert backup_status["integrity"] == "ok"


def test_sqlite_schema_check_does_not_create_a_missing_database(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "missing.db"

    status = inspect_sqlite_schema(database_path)

    assert status["ready"] is False
    assert status["integrity"] == "missing"
    assert not database_path.exists()


def test_sqlite_migration_does_not_copy_an_already_current_database(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "runtime" / "db" / "opc_mis.db"
    database_path.parent.mkdir(parents=True)
    SQLitePersistenceStore(database_path)
    assert inspect_sqlite_schema(database_path)["ready"] is True

    result = migrate_database(database_path)

    assert result["ready"] is True
    assert result["migrated"] is False
    assert result["backup_path"] is None
    assert not (tmp_path / "runtime" / "backups").exists()
