"""Safe loading of mixed-format benchmark company dossiers."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from opc_mis.contracts import CaseIntake, EvidenceBlock
from opc_mis.document_extraction import extract_document_blocks


class _DeclaredDossierDocument(BaseModel):
    document_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    mime_type: str = Field(min_length=1)


class _DossierManifest(BaseModel):
    case_key: str = Field(min_length=1)
    intake: CaseIntake
    documents: list[_DeclaredDossierDocument] = Field(min_length=1)


class ExtractedDossierDocument(BaseModel):
    document_id: str
    filename: str
    mime_type: str
    extractor: str
    warnings: list[str] = Field(default_factory=list)
    blocks: list[EvidenceBlock] = Field(default_factory=list)


class BenchmarkDossier(BaseModel):
    case_key: str
    intake: CaseIntake
    documents: list[ExtractedDossierDocument] = Field(default_factory=list)


def _contained_document_path(dossier_path: Path, declared_path: str) -> Path:
    candidate = Path(declared_path)
    if candidate.is_absolute():
        raise ValueError("Every declared dossier document must resolve within its dossier folder.")

    resolved = (dossier_path / candidate).resolve()
    if not resolved.is_relative_to(dossier_path):
        raise ValueError("Every declared dossier document must resolve within its dossier folder.")
    if not resolved.is_file():
        raise ValueError(f"Declared dossier document does not exist: {candidate.name}")
    return resolved


def load_benchmark_dossier(root: str | Path, case_key: str) -> BenchmarkDossier:
    """Load one dossier without allowing document references to escape its folder."""
    root_path = Path(root).resolve()
    dossier_path = (root_path / case_key).resolve()
    if not dossier_path.is_relative_to(root_path) or not dossier_path.is_dir():
        raise ValueError(f"Benchmark dossier folder does not exist: {case_key}")

    manifest_path = dossier_path / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Benchmark dossier manifest does not exist: {case_key}")

    manifest = _DossierManifest.model_validate(json.loads(manifest_path.read_text(encoding="utf-8")))
    if manifest.case_key != dossier_path.name:
        raise ValueError("Manifest case_key must match dossier folder name.")
    if manifest.intake.submission_channel != "benchmark":
        raise ValueError("Benchmark dossier intake must use submission_channel=benchmark.")

    documents: list[ExtractedDossierDocument] = []
    for declared in manifest.documents:
        document_path = _contained_document_path(dossier_path, declared.path)
        blocks, extractor, warnings = extract_document_blocks(
            declared.document_id,
            document_path.name,
            declared.mime_type,
            document_path.read_bytes(),
        )
        documents.append(
            ExtractedDossierDocument(
                document_id=declared.document_id,
                filename=document_path.name,
                mime_type=declared.mime_type,
                extractor=extractor,
                warnings=warnings,
                blocks=blocks,
            )
        )

    return BenchmarkDossier(case_key=manifest.case_key, intake=manifest.intake, documents=documents)
