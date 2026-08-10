from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from pypdf import PdfReader

from opc_mis.contracts import EvidenceBlock, SourceLocation


def _decode_business_text(content: bytes) -> str:
    """Decode dossier text without lossy replacement characters.

    UTF-8 is canonical. CP1258 is accepted for Vietnamese documents exported
    by older Windows tools; the result is normalized so frontend comparisons
    and masking offsets see one stable Unicode form.
    """
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return unicodedata.normalize("NFC", content.decode("utf-16"))
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = content.decode("cp1258")
    return unicodedata.normalize("NFC", decoded)


def _masked_preview(content: str, limit: int = 500) -> str:
    preview = content[:limit]
    patterns = [
        (r"\b\d{9,16}\b", "[MASKED_NUMBER]"),
        (r"\b(?:CUS|CON|OPP|TXN|INV|ORD)-[A-Z0-9]+\b", "[MASKED_INTERNAL_ID]"),
        (r"(?i)\b(?:sk|api)[-_][A-Za-z0-9_-]{12,}\b", "[MASKED_SECRET]"),
    ]
    for pattern, replacement in patterns:
        preview = re.sub(pattern, replacement, preview)
    return preview


def _evidence_id(document_id: str, index: int) -> str:
    return f"EVD-{document_id.removeprefix('DOC-')}-{index:04d}"


def _block(
    document_id: str,
    index: int,
    content_type: str,
    content: str,
    location: SourceLocation,
) -> EvidenceBlock:
    return EvidenceBlock(
        evidence_id=_evidence_id(document_id, index),
        document_id=document_id,
        content_type=content_type,
        content=content,
        source_location=location,
        sensitivity_class="confidential",
        masked_preview=_masked_preview(content),
    )


def extract_pdf(document_id: str, content: bytes) -> tuple[list[EvidenceBlock], list[str]]:
    reader = PdfReader(io.BytesIO(content))
    blocks: list[EvidenceBlock] = []
    warnings: list[str] = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            blocks.append(
                _block(
                    document_id,
                    len(blocks) + 1,
                    "text",
                    text,
                    SourceLocation(page=page_number),
                )
            )
        else:
            warnings.append(f"Page {page_number} has no extractable text layer.")
    return blocks, warnings


def extract_docx(document_id: str, content: bytes) -> tuple[list[EvidenceBlock], list[str]]:
    document = Document(io.BytesIO(content))
    blocks: list[EvidenceBlock] = []
    active_heading: str | None = None
    for paragraph_index, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text.strip()
        if not text:
            continue
        style_name = str(getattr(paragraph.style, "name", "") or "")
        if style_name.lower().startswith("heading"):
            active_heading = text
        blocks.append(
            _block(
                document_id,
                len(blocks) + 1,
                "text",
                text,
                SourceLocation(
                    heading=active_heading,
                    paragraph_index=paragraph_index,
                ),
            )
        )
    for table_index, table in enumerate(document.tables, start=1):
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        content_text = json.dumps(rows, ensure_ascii=False)
        blocks.append(
            _block(
                document_id,
                len(blocks) + 1,
                "table",
                content_text,
                SourceLocation(table_index=table_index, heading=active_heading),
            )
        )
    return blocks, []


def extract_xlsx(document_id: str, content: bytes) -> tuple[list[EvidenceBlock], list[str]]:
    workbook = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    blocks: list[EvidenceBlock] = []
    warnings: list[str] = []
    for worksheet in workbook.worksheets:
        chunk: list[tuple[int, list[Any], int]] = []
        chunk_characters = 0

        def flush_chunk() -> None:
            nonlocal chunk, chunk_characters
            if not chunk:
                return
            start_row = chunk[0][0]
            end_row = chunk[-1][0]
            last_column = max(item[2] for item in chunk)
            blocks.append(
                _block(
                    document_id,
                    len(blocks) + 1,
                    "table",
                    json.dumps([item[1] for item in chunk], ensure_ascii=False, default=str),
                    SourceLocation(
                        sheet=worksheet.title,
                        cell_range=f"A{start_row}:{get_column_letter(last_column)}{end_row}",
                    ),
                )
            )
            chunk = []
            chunk_characters = 0

        for row_number, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
            values = [value for value in row]
            if not any(value not in (None, "") for value in values):
                continue
            last_column = max(
                index for index, value in enumerate(values, start=1) if value not in (None, "")
            )
            row_values = values[:last_column]
            row_characters = len(json.dumps(row_values, ensure_ascii=False, default=str))
            if chunk and (len(chunk) >= 40 or chunk_characters + row_characters > 12_000):
                flush_chunk()
            chunk.append((row_number, row_values, last_column))
            chunk_characters += row_characters
        flush_chunk()
        if not any(block.source_location.sheet == worksheet.title for block in blocks):
            warnings.append(f"Sheet {worksheet.title} is empty.")
    return blocks, warnings


def extract_text(document_id: str, content: bytes) -> tuple[list[EvidenceBlock], list[str]]:
    text = _decode_business_text(content)
    lines = text.splitlines() or [text]
    blocks: list[EvidenceBlock] = []
    chunk_size = 80
    for offset in range(0, len(lines), chunk_size):
        chunk = "\n".join(lines[offset : offset + chunk_size]).strip()
        if not chunk:
            continue
        blocks.append(
            _block(
                document_id,
                len(blocks) + 1,
                "text",
                chunk,
                SourceLocation(
                    line_start=offset + 1,
                    line_end=min(offset + chunk_size, len(lines)),
                ),
            )
        )
    return blocks, []


def extract_csv(document_id: str, content: bytes) -> tuple[list[EvidenceBlock], list[str]]:
    text = _decode_business_text(content)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    blocks: list[EvidenceBlock] = []
    chunk: list[list[str]] = []
    chunk_start = 1
    chunk_characters = 0

    def flush_chunk(end_row: int) -> None:
        nonlocal chunk, chunk_start, chunk_characters
        if not chunk:
            return
        blocks.append(
            _block(
                document_id,
                len(blocks) + 1,
                "table",
                json.dumps(chunk, ensure_ascii=False),
                SourceLocation(line_start=chunk_start, line_end=end_row),
            )
        )
        chunk = []
        chunk_start = end_row + 1
        chunk_characters = 0

    for row_number, row in enumerate(rows, start=1):
        if not any(value.strip() for value in row):
            continue
        row_characters = len(json.dumps(row, ensure_ascii=False))
        if chunk and (len(chunk) >= 40 or chunk_characters + row_characters > 12_000):
            flush_chunk(row_number - 1)
            chunk_start = row_number
        elif not chunk:
            chunk_start = row_number
        chunk.append(row)
        chunk_characters += row_characters
    flush_chunk(len(rows))
    return blocks, ([] if blocks else ["CSV file is empty."])


def _walk_json(value: Any, path: str = "$"):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_json(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_json(item, f"{path}[{index}]")
    else:
        yield path, value


def extract_json(document_id: str, content: bytes) -> tuple[list[EvidenceBlock], list[str]]:
    parsed = json.loads(_decode_business_text(content))
    blocks = [
        _block(
            document_id,
            index,
            "metadata",
            json.dumps(value, ensure_ascii=False, default=str),
            SourceLocation(json_path=path),
        )
        for index, (path, value) in enumerate(_walk_json(parsed), start=1)
    ]
    if not blocks:
        blocks.append(
            _block(
                document_id,
                1,
                "metadata",
                json.dumps(parsed, ensure_ascii=False),
                SourceLocation(json_path="$"),
            )
        )
    return blocks, []


def extract_document_blocks(
    document_id: str,
    filename: str,
    mime_type: str,
    content: bytes,
) -> tuple[list[EvidenceBlock], str, list[str]]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf" or mime_type == "application/pdf":
        blocks, warnings = extract_pdf(document_id, content)
        extractor = "pypdf"
    elif suffix == ".docx" or mime_type.endswith("wordprocessingml.document"):
        blocks, warnings = extract_docx(document_id, content)
        extractor = "docx_parser"
    elif suffix == ".xlsx" or mime_type.endswith("spreadsheetml.sheet"):
        blocks, warnings = extract_xlsx(document_id, content)
        extractor = "xlsx_parser"
    elif suffix == ".csv" or mime_type in {"text/csv", "application/csv"}:
        blocks, warnings = extract_csv(document_id, content)
        extractor = "csv_parser"
    elif suffix == ".json" or mime_type == "application/json":
        blocks, warnings = extract_json(document_id, content)
        extractor = "json_parser"
    elif suffix in {".txt", ".md"} or mime_type.startswith("text/"):
        blocks, warnings = extract_text(document_id, content)
        extractor = "text_parser"
    else:
        return [], "unsupported", [f"Unsupported document format: {suffix or mime_type}"]
    blocks = [block.model_copy(update={"filename": filename}) for block in blocks]
    if not blocks:
        warnings.append("No extractable content was found.")
    return blocks, extractor, warnings


def document_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
