"""Validate and adopt a private runtime bundle inside the Finals volume."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from opc_mis.persistence import inspect_sqlite_schema


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_member(name: str) -> Path:
    path = Path(name)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise RuntimeError(f"Unsafe bundle member: {name!r}")
    return path


def _extract_verified(bundle: Path, destination: Path) -> dict[str, Any]:
    with zipfile.ZipFile(bundle) as archive:
        for info in archive.infolist():
            relative = _safe_member(info.filename)
            mode = info.external_attr >> 16
            if mode and (mode & 0o170000) == 0o120000:
                raise RuntimeError(f"Symlinks are not allowed in a runtime bundle: {info.filename}")
            target = destination / relative
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)

    manifest_path = destination / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Runtime bundle has no manifest.json.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("bundle_format") != 1:
        raise RuntimeError("Unsupported runtime bundle format.")

    for item in manifest.get("files", []):
        relative = _safe_member(str(item.get("path", "")))
        path = destination / relative
        if not path.is_file():
            raise RuntimeError(f"Bundle file is missing: {relative.as_posix()}")
        if path.stat().st_size != int(item.get("bytes", -1)):
            raise RuntimeError(f"Bundle file size mismatch: {relative.as_posix()}")
        if _sha256(path) != str(item.get("sha256", "")):
            raise RuntimeError(f"Bundle checksum mismatch: {relative.as_posix()}")
    return manifest


def _validate_documents(database: Path, documents: Path) -> int:
    connection = sqlite3.connect(database, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute("SELECT storage_path FROM case_documents").fetchall()
    finally:
        connection.close()
    for row in rows:
        relative = _safe_member(str(row["storage_path"]))
        if not (documents / relative).is_file():
            raise RuntimeError(
                "Incoming database references a missing document object: "
                f"{relative.as_posix()}"
            )
    return len(rows)


def _backup_database(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(source, timeout=30)
    target_connection = sqlite3.connect(destination, timeout=30)
    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()


def _prepare_stopped_database(path: Path) -> None:
    """Flush WAL state; this fails if the application still owns a writer."""

    connection = sqlite3.connect(path, timeout=5)
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        connection.execute("PRAGMA journal_mode=DELETE").fetchone()
    finally:
        connection.close()


def adopt_runtime_bundle(
    bundle: Path,
    runtime_root: Path,
    *,
    apply: bool,
) -> dict[str, Any]:
    bundle = bundle.resolve()
    runtime_root = runtime_root.resolve()
    if not bundle.is_file():
        raise RuntimeError(f"Runtime bundle does not exist: {bundle}")
    runtime_root.mkdir(parents=True, exist_ok=True)

    incoming_parent = runtime_root / ".adoption-incoming"
    incoming_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="runtime-", dir=incoming_parent) as temporary:
        incoming = Path(temporary)
        manifest = _extract_verified(bundle, incoming)
        incoming_database = incoming / str(manifest["database"]["path"])
        incoming_documents = incoming / str(manifest["documents"]["root"])
        schema = inspect_sqlite_schema(incoming_database)
        if not schema["ready"]:
            raise RuntimeError(f"Incoming SQLite schema is not deployable: {schema}")
        referenced_documents = _validate_documents(
            incoming_database,
            incoming_documents,
        )

        result = {
            "ready": True,
            "applied": False,
            "release": manifest.get("release"),
            "schema_version": schema["schema_version"],
            "counts": manifest["database"].get("counts", {}),
            "referenced_documents": referenced_documents,
            "backup_path": None,
        }
        if not apply:
            return result

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_root = runtime_root / "backups" / f"before-adopt-{timestamp}"
        target_database = runtime_root / "db" / "opc_mis.db"
        target_documents = runtime_root / "documents" / "case-documents"
        target_database.parent.mkdir(parents=True, exist_ok=True)
        target_documents.parent.mkdir(parents=True, exist_ok=True)

        if target_database.exists():
            _prepare_stopped_database(target_database)
            _backup_database(target_database, backup_root / "db" / "opc_mis.db")
        if target_documents.exists():
            shutil.copytree(
                target_documents,
                backup_root / "documents" / "case-documents",
            )

        replacement_database = target_database.with_suffix(".db.incoming")
        previous_database = target_database.with_suffix(".db.previous")
        replacement_documents = target_documents.parent / ".case-documents-incoming"
        replacement_database.unlink(missing_ok=True)
        previous_database.unlink(missing_ok=True)
        if replacement_documents.exists():
            shutil.rmtree(replacement_documents)
        shutil.copy2(incoming_database, replacement_database)
        shutil.copytree(incoming_documents, replacement_documents)

        previous_documents = target_documents.parent / ".case-documents-previous"
        if previous_documents.exists():
            shutil.rmtree(previous_documents)
        try:
            for suffix in ("-wal", "-shm"):
                Path(f"{target_database}{suffix}").unlink(missing_ok=True)
            if target_database.exists():
                os.replace(target_database, previous_database)
            if target_documents.exists():
                os.replace(target_documents, previous_documents)
            os.replace(replacement_documents, target_documents)
            os.replace(replacement_database, target_database)
        except Exception:
            target_database.unlink(missing_ok=True)
            if previous_database.exists():
                os.replace(previous_database, target_database)
            if target_documents.exists():
                shutil.rmtree(target_documents)
            if previous_documents.exists():
                os.replace(previous_documents, target_documents)
            raise
        finally:
            replacement_database.unlink(missing_ok=True)
            if replacement_documents.exists():
                shutil.rmtree(replacement_documents)

        if previous_documents.exists():
            shutil.rmtree(previous_documents)
        previous_database.unlink(missing_ok=True)
        final_schema = inspect_sqlite_schema(target_database)
        if not final_schema["ready"]:
            raise RuntimeError(
                "Adopted runtime failed the final SQLite schema check. "
                f"Restore from {backup_root}."
            )
        result["applied"] = True
        result["backup_path"] = str(backup_root) if backup_root.exists() else None
        return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate or adopt a private Finals runtime ZIP."
    )
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Replace the stopped Finals runtime after creating a backup.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = adopt_runtime_bundle(
        args.bundle,
        args.runtime_root,
        apply=args.apply,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
