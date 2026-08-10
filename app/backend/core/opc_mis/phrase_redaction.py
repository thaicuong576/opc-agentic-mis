"""Deterministic exact-phrase matching for Founder security review."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import unicodedata


@dataclass(frozen=True)
class PhraseOccurrence:
    document_id: str
    filename: str
    evidence_id: str
    start: int
    end: int


def find_phrase_occurrences(
    documents: list[dict[str, Any]],
    phrase: str,
) -> list[PhraseOccurrence]:
    canonical_phrase, _positions = _canonical_with_positions(phrase)
    canonical_phrase = canonical_phrase.strip()
    if not canonical_phrase:
        return []

    matches: list[PhraseOccurrence] = []
    for document in documents:
        document_id = str(document.get("document_id") or "")
        filename = str(document.get("filename") or "document")
        for block in document.get("blocks", []):
            content = str(block.get("content") or "")
            canonical, positions = _canonical_with_positions(content)
            cursor = 0
            while True:
                index = canonical.find(canonical_phrase, cursor)
                if index < 0:
                    break
                stop = index + len(canonical_phrase)
                left_is_word = index > 0 and _is_word_character(canonical[index - 1])
                right_is_word = stop < len(canonical) and _is_word_character(canonical[stop])
                starts_with_word = _is_word_character(canonical_phrase[0])
                ends_with_word = _is_word_character(canonical_phrase[-1])
                if not (
                    (starts_with_word and left_is_word)
                    or (ends_with_word and right_is_word)
                ):
                    matches.append(PhraseOccurrence(
                        document_id=document_id,
                        filename=filename,
                        evidence_id=str(block.get("evidence_id") or ""),
                        start=positions[index][0],
                        end=positions[stop - 1][1],
                    ))
                cursor = index + 1
    return matches


def _is_word_character(value: str) -> bool:
    return value.isalnum() or value == "_"


def _canonical_with_positions(value: str) -> tuple[str, list[tuple[int, int]]]:
    output: list[str] = []
    positions: list[tuple[int, int]] = []
    index = 0
    while index < len(value):
        start = index
        index += 1
        while index < len(value) and unicodedata.combining(value[index]):
            index += 1
        cluster = unicodedata.normalize("NFC", value[start:index]).casefold()
        if cluster.isspace():
            if output and output[-1] == " ":
                positions[-1] = (positions[-1][0], index)
            else:
                output.append(" ")
                positions.append((start, index))
            continue
        for character in cluster:
            output.append(character)
            positions.append((start, index))
    return "".join(output), positions
