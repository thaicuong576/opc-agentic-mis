"""Document-level projections over extracted, already-masked evidence blocks."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any, Iterable


def _groups(blocks: Iterable[Any]) -> OrderedDict[str, list[Any]]:
    grouped: OrderedDict[str, list[Any]] = OrderedDict()
    for block in blocks:
        grouped.setdefault(str(block.document_id), []).append(block)
    return grouped


def representative_evidence_ids(blocks: Iterable[Any]) -> list[str]:
    """Return one stable tool-call ID per submitted document."""

    return [str(items[0].evidence_id) for items in _groups(blocks).values()]


def document_inventory(blocks: Iterable[Any]) -> list[dict[str, Any]]:
    """List each submitted document once while preserving its safe block count."""

    inventory: list[dict[str, Any]] = []
    for document_id, items in _groups(blocks).items():
        representative = items[0]
        inventory.append({
            "document_id": document_id,
            "document_label": representative.filename or document_id,
            "evidence_id": str(representative.evidence_id),
            "evidence_block_count": len(items),
        })
    return inventory


def read_document_evidence(
    blocks: Iterable[Any],
    evidence_id: str,
) -> dict[str, Any] | None:
    """Read all masked blocks belonging to the document selected by one block ID."""

    block_list = list(blocks)
    selected = next(
        (item for item in block_list if str(item.evidence_id) == str(evidence_id)),
        None,
    )
    if selected is None:
        return None
    document_blocks = _groups(block_list)[str(selected.document_id)]
    representative = document_blocks[0]
    safe_sections = [
        {
            "evidence_id": str(item.evidence_id),
            "source_location": item.source_location.model_dump(exclude_none=True),
            "safe_preview": item.masked_preview,
        }
        for item in document_blocks
    ]
    return {
        "evidence_id": str(representative.evidence_id),
        "evidence_ids": [str(item.evidence_id) for item in document_blocks],
        "document_id": str(representative.document_id),
        "document_label": representative.filename or str(representative.document_id),
        "safe_sections": safe_sections,
    }
