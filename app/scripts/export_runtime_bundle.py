"""Export a consistent, private SQLite runtime bundle for a VPS handoff.

The generated ZIP contains the SQLite database and the document objects it
references. It is deployment material, not a source artifact: keep it out of
Git and transfer it over an authenticated channel.
"""

from __future__ import annotations

import argparse
import hashlib
import json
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


TABLE_COUNTS = (
    "cases",
    "case_documents",
    "workflow_runs",
    "agent_artifacts",
    "decision_reports",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_storage_path(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise RuntimeError(f"Unsafe document storage path: {value!r}")
    return path


def _database_snapshot(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(source, timeout=30)
    target_connection = sqlite3.connect(destination, timeout=30)
    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()


def export_runtime_bundle(
    database: Path,
    documents: Path,
    output: Path,
    *,
    release: str,
) -> dict[str, Any]:
    database = database.resolve()
    documents = documents.resolve()
    output = output.resolve()
    if not database.is_file():
        raise RuntimeError(f"Runtime database does not exist: {database}")
    if not documents.is_dir():
        raise RuntimeError(f"Document storage does not exist: {documents}")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="opc-runtime-export-",
        dir=output.parent,
    ) as temporary:
        staging = Path(temporary)
        snapshot = staging / "db" / "opc_mis.db"
        staged_documents = staging / "documents" / "case-documents"
        _database_snapshot(database, snapshot)

        schema = inspect_sqlite_schema(snapshot)
        if not schema["ready"]:
            raise RuntimeError(
                "Runtime snapshot does not satisfy the SQLite schema contract: "
                f"{schema}"
            )

        connection = sqlite3.connect(snapshot, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            counts = {
                table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in TABLE_COUNTS
            }
            document_rows = connection.execute(
                "SELECT storage_path FROM case_documents ORDER BY storage_path"
            ).fetchall()
        finally:
            connection.close()

        shutil.copytree(documents, staged_documents)
        missing = []
        for row in document_rows:
            relative = _safe_storage_path(str(row["storage_path"]))
            if not (staged_documents / relative).is_file():
                missing.append(relative.as_posix())
        if missing:
            raise RuntimeError(
                "Runtime bundle is missing document objects referenced by SQLite: "
                + ", ".join(missing[:10])
            )

        files = []
        for path in sorted(staging.rglob("*")):
            if not path.is_file() or path.name == "manifest.json":
                continue
            relative = path.relative_to(staging).as_posix()
            files.append(
                {
                    "path": relative,
                    "bytes": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )

        manifest = {
            "bundle_format": 1,
            "release": release,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database": {
                "path": "db/opc_mis.db",
                "schema_version": schema["schema_version"],
                "counts": counts,
            },
            "documents": {
                "root": "documents/case-documents",
                "referenced": len(document_rows),
                "stored_files": sum(
                    1 for item in files if item["path"].startswith("documents/")
                ),
            },
            "files": files,
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        temporary_output = output.with_suffix(output.suffix + ".partial")
        temporary_output.unlink(missing_ok=True)
        with zipfile.ZipFile(
            temporary_output,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(staging).as_posix())
        temporary_output.replace(output)

    return {
        "ready": True,
        "bundle": str(output),
        "bytes": output.stat().st_size,
        "sha256": _sha256(output),
        "release": release,
        "counts": counts,
        "document_files": manifest["documents"]["stored_files"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export SQLite plus referenced case documents as a private ZIP."
    )
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--documents", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release", default="chung-ket-1.4")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = export_runtime_bundle(
        args.database,
        args.documents,
        args.output,
        release=args.release,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
