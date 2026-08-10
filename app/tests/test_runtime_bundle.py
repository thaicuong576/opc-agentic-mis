from __future__ import annotations

import json
import zipfile
import gc
from datetime import datetime, timezone
from pathlib import Path

import pytest

from opc_mis.persistence import SQLitePersistenceStore
from scripts.adopt_runtime_bundle import adopt_runtime_bundle
from scripts.export_runtime_bundle import export_runtime_bundle


def _seed_runtime(root: Path, *, title: str) -> tuple[Path, Path]:
    database = root / "db" / "opc_mis.db"
    documents = root / "documents" / "case-documents"
    documents.mkdir(parents=True)
    store = SQLitePersistenceStore(database)
    store.create_case(
        {
            "case_submission_id": "CASE-BUNDLE-001",
            "case_title": title,
            "request_type": "contract_review",
            "requested_action": "assess",
            "customer_hint": "CUS-TEST",
            "created_by": "admin",
            "created_at": datetime.now(timezone.utc),
        }
    )
    relative = Path("CASE-BUNDLE-001") / "DOC-001-source.txt"
    (documents / relative).parent.mkdir(parents=True)
    (documents / relative).write_text("verified source", encoding="utf-8")
    store.add_document(
        {
            "document_id": "DOC-001",
            "case_submission_id": "CASE-BUNDLE-001",
            "filename": "source.txt",
            "mime_type": "text/plain",
            "storage_path": relative.as_posix(),
            "document_role": "source",
            "uploaded_by": "admin",
            "uploaded_at": datetime.now(timezone.utc),
            "extraction_status": "completed",
        },
        "verified source",
    )
    del store
    gc.collect()
    return database, documents


def test_runtime_bundle_round_trip_keeps_database_and_document_objects(tmp_path):
    source_database, source_documents = _seed_runtime(
        tmp_path / "source",
        title="Source case",
    )
    bundle = tmp_path / "runtime.zip"

    exported = export_runtime_bundle(
        source_database,
        source_documents,
        bundle,
        release="chung-ket-1.3",
    )
    target_root = tmp_path / "target"
    _seed_runtime(target_root, title="Previous VPS case")

    checked = adopt_runtime_bundle(bundle, target_root, apply=False)
    adopted = adopt_runtime_bundle(bundle, target_root, apply=True)

    assert exported["counts"]["cases"] == 1
    assert exported["document_files"] == 1
    assert checked["ready"] is True
    assert checked["applied"] is False
    assert adopted["applied"] is True
    assert adopted["backup_path"]
    store = SQLitePersistenceStore(target_root / "db" / "opc_mis.db")
    assert store.get_case("CASE-BUNDLE-001")["case_title"] == "Source case"
    assert (
        target_root
        / "documents"
        / "case-documents"
        / "CASE-BUNDLE-001"
        / "DOC-001-source.txt"
    ).read_text(encoding="utf-8") == "verified source"


def test_runtime_bundle_rejects_checksum_tampering(tmp_path):
    source_database, source_documents = _seed_runtime(
        tmp_path / "source",
        title="Source case",
    )
    bundle = tmp_path / "runtime.zip"
    export_runtime_bundle(
        source_database,
        source_documents,
        bundle,
        release="chung-ket-1.3",
    )

    rewritten = tmp_path / "tampered.zip"
    with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(rewritten, "w") as target:
        for info in source.infolist():
            payload = source.read(info.filename)
            if info.filename.endswith("DOC-001-source.txt"):
                payload = b"tampered"
            target.writestr(info, payload)

    with pytest.raises(RuntimeError, match="mismatch"):
        adopt_runtime_bundle(rewritten, tmp_path / "target", apply=False)


def test_runtime_bundle_manifest_contains_no_absolute_local_paths(tmp_path):
    source_database, source_documents = _seed_runtime(
        tmp_path / "source",
        title="Source case",
    )
    bundle = tmp_path / "runtime.zip"
    export_runtime_bundle(
        source_database,
        source_documents,
        bundle,
        release="chung-ket-1.3",
    )

    with zipfile.ZipFile(bundle) as archive:
        manifest = json.loads(archive.read("manifest.json"))

    assert manifest["database"]["path"] == "db/opc_mis.db"
    assert manifest["documents"]["root"] == "documents/case-documents"
    assert str(tmp_path) not in json.dumps(manifest)
