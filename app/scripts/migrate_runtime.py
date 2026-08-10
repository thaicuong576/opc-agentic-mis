"""Backup, migrate, and verify the SQLite runtime database.

Run from the app directory or inside the application container:

    python scripts/migrate_runtime.py
    python scripts/migrate_runtime.py --check-only
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from opc_mis.persistence import (
    SQLitePersistenceStore,
    default_database_path,
    inspect_sqlite_schema,
)


def _quick_check(path: Path) -> str:
    connection = sqlite3.connect(path, timeout=30)
    try:
        row = connection.execute("PRAGMA quick_check").fetchone()
        return str(row[0] if row else "unknown")
    finally:
        connection.close()


def backup_database(database_path: Path, backup_dir: Path) -> Path | None:
    """Create a consistent SQLite backup before any schema change."""

    if not database_path.exists() or database_path.stat().st_size == 0:
        return None
    if _quick_check(database_path) != "ok":
        raise RuntimeError("Source SQLite database failed PRAGMA quick_check.")

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backup_dir / f"{database_path.stem}-before-v6-{timestamp}.db"
    sequence = 1
    while backup_path.exists():
        backup_path = backup_dir / (
            f"{database_path.stem}-before-v6-{timestamp}-{sequence}.db"
        )
        sequence += 1

    source = sqlite3.connect(database_path, timeout=30)
    destination = sqlite3.connect(backup_path, timeout=30)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()

    if _quick_check(backup_path) != "ok":
        backup_path.unlink(missing_ok=True)
        raise RuntimeError("SQLite backup failed integrity verification.")
    return backup_path


def migrate_database(
    database_path: Path,
    *,
    backup_dir: Path | None = None,
    create_backup: bool = True,
) -> dict[str, Any]:
    database_path = database_path.resolve()
    selected_backup_dir = (
        backup_dir.resolve()
        if backup_dir is not None
        else database_path.parent.parent / "backups"
    )
    # A regular deploy must not create another full database copy when the
    # schema is already current.  That used to retain a 140+ MB snapshot on
    # every deploy and silently grow the persistent runtime volume by GBs.
    # Keep a verified backup only immediately before a real schema migration.
    before = inspect_sqlite_schema(database_path)
    needs_schema_migration = database_path.exists() and not before["ready"]
    backup_path = (
        backup_database(database_path, selected_backup_dir)
        if create_backup and needs_schema_migration
        else None
    )
    store = SQLitePersistenceStore(database_path)
    status = store.schema_status()
    if not status["ready"]:
        raise RuntimeError(
            "SQLite migration completed without satisfying the runtime schema contract."
        )
    return {
        **status,
        "backup_path": str(backup_path) if backup_path else None,
        "migrated": needs_schema_migration,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Backup, migrate, and verify the OPC MIS SQLite runtime."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=None,
        help="SQLite database path. Defaults to OPC_RUNTIME_DB_PATH.",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="Backup directory. Defaults to runtime/backups.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Inspect without creating or migrating the database.",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Skip backup. Intended only for an empty first-time deployment.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    database_path = (args.database or default_database_path()).resolve()
    if args.check_only:
        result = inspect_sqlite_schema(database_path)
    else:
        result = migrate_database(
            database_path,
            backup_dir=args.backup_dir,
            create_backup=not args.no_backup,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
