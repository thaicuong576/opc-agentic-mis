from opc_mis.agents.evidence_documents import (
    document_inventory,
    read_document_evidence,
    representative_evidence_ids,
)
from opc_mis.contracts import EvidenceBlock, SourceLocation


def _block(evidence_id: str, document_id: str, line: int) -> EvidenceBlock:
    return EvidenceBlock(
        evidence_id=evidence_id,
        document_id=document_id,
        filename=f"{document_id}.pdf",
        content_type="text",
        content="private",
        source_location=SourceLocation(line_start=line, line_end=line),
        sensitivity_class="confidential",
        masked_preview=f"safe section {line}",
    )


def test_document_batching_lists_and_reads_each_file_once_with_all_safe_blocks():
    blocks = [
        _block("EVD-1", "DOC-A", 1),
        _block("EVD-2", "DOC-A", 2),
        _block("EVD-3", "DOC-B", 1),
    ]

    assert representative_evidence_ids(blocks) == ["EVD-1", "EVD-3"]
    assert document_inventory(blocks) == [
        {
            "document_id": "DOC-A",
            "document_label": "DOC-A.pdf",
            "evidence_id": "EVD-1",
            "evidence_block_count": 2,
        },
        {
            "document_id": "DOC-B",
            "document_label": "DOC-B.pdf",
            "evidence_id": "EVD-3",
            "evidence_block_count": 1,
        },
    ]

    payload = read_document_evidence(blocks, "EVD-2")

    assert payload["evidence_id"] == "EVD-1"
    assert payload["evidence_ids"] == ["EVD-1", "EVD-2"]
    assert payload["document_id"] == "DOC-A"
    assert [item["safe_preview"] for item in payload["safe_sections"]] == [
        "safe section 1",
        "safe section 2",
    ]
    assert "private" not in str(payload)
