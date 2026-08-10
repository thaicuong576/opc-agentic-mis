from __future__ import annotations

import unicodedata

from opc_mis.phrase_redaction import find_phrase_occurrences


def test_phrase_matcher_finds_every_exact_occurrence_with_original_offsets() -> None:
    """Returning only the first occurrence would leave the dossier partially exposed."""
    documents = [
        {
            "document_id": "DOC-1",
            "filename": "profile.txt",
            "blocks": [
                {
                    "evidence_id": "EVD-1",
                    "content": "Liên hiệp HTX Xanh làm việc với LIÊN   HIỆP htx xanh.",
                },
            ],
        },
        {
            "document_id": "DOC-2",
            "filename": "contract.txt",
            "blocks": [
                {
                    "evidence_id": "EVD-2",
                    "content": "Đối tác: Liên hiệp HTX Xanh",
                },
            ],
        },
    ]

    matches = find_phrase_occurrences(documents, "liên hiệp htx xanh")

    assert [(item.document_id, item.evidence_id) for item in matches] == [
        ("DOC-1", "EVD-1"),
        ("DOC-1", "EVD-1"),
        ("DOC-2", "EVD-2"),
    ]
    for item in matches:
        source = next(
            block["content"]
            for document in documents
            for block in document["blocks"]
            if block["evidence_id"] == item.evidence_id
        )
        selected = " ".join(source[item.start:item.end].casefold().split())
        assert selected == "liên hiệp htx xanh"


def test_phrase_matcher_normalizes_unicode_but_never_uses_fuzzy_substrings() -> None:
    """Unicode spelling variants should match without masking a larger unrelated word."""
    decomposed = unicodedata.normalize("NFD", "Liên hiệp")
    documents = [{
        "document_id": "DOC-1",
        "filename": "unicode.txt",
        "blocks": [{
            "evidence_id": "EVD-1",
            "content": f"{decomposed} HTX Xanh; Liên hiệp HTX XanhMới",
        }],
    }]

    matches = find_phrase_occurrences(documents, "Liên hiệp HTX Xanh")

    assert len(matches) == 1
    assert matches[0].start == 0
