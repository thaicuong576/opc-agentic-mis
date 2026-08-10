import io
import json

from backend.api import test_support as api
from fastapi.testclient import TestClient
from docx import Document
from openpyxl import Workbook

from opc_mis.document_extraction import extract_document_blocks
from opc_mis.persistence import get_persistence_store, reset_persistence_store


def configure_document_api(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_DOCUMENT_STORAGE_PATH", str(tmp_path / "documents"))
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
    monkeypatch.setenv("OPC_ADMIN_USERNAME", "founder")
    monkeypatch.setenv("OPC_ADMIN_PASSWORD", "123")
    monkeypatch.setenv("OPC_ADMIN_TOKEN", "founder-token")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "123")
    monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-token")
    reset_persistence_store()
    return TestClient(api.app)


def test_docx_extractor_preserves_heading_paragraph_and_table_locations():
    document = Document()
    document.add_heading("Commercial scope", level=1)
    document.add_paragraph("Customer 5 requests an operating support review.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Term"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Payment"
    table.cell(1, 1).text = "30 days"
    stream = io.BytesIO()
    document.save(stream)

    blocks, extractor, warnings = extract_document_blocks(
        "DOC-DOCX", "brief.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", stream.getvalue()
    )

    assert extractor == "docx_parser"
    assert warnings == []
    assert any(block.source_location.heading == "Commercial scope" for block in blocks)
    assert any(block.source_location.table_index == 1 for block in blocks)


def test_xlsx_extractor_preserves_sheet_and_cell_range():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Commercial"
    sheet.append(["Customer", "Value"])
    sheet.append(["Customer 5", 420_000_000])
    stream = io.BytesIO()
    workbook.save(stream)

    blocks, extractor, warnings = extract_document_blocks(
        "DOC-XLSX", "terms.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", stream.getvalue()
    )

    assert extractor == "xlsx_parser"
    assert warnings == []
    assert len(blocks) == 1
    assert blocks[0].source_location.sheet == "Commercial"
    assert blocks[0].source_location.cell_range == "A1:B2"
    assert json.loads(blocks[0].content) == [["Customer", "Value"], ["Customer 5", 420_000_000]]


def test_csv_extractor_preserves_rows_and_supports_semicolon_dialect():
    content = "\ufeffCustomer;Value\nLiên hiệp HTX Xanh;420000000\n".encode("utf-8")

    blocks, extractor, warnings = extract_document_blocks(
        "DOC-CSV",
        "commercial_schedule.csv",
        "text/csv",
        content,
    )

    assert extractor == "csv_parser"
    assert warnings == []
    assert len(blocks) == 1
    assert blocks[0].content_type == "table"
    assert blocks[0].source_location.line_start == 1
    assert blocks[0].source_location.line_end == 2
    assert json.loads(blocks[0].content) == [
        ["Customer", "Value"],
        ["Liên hiệp HTX Xanh", "420000000"],
    ]


def test_text_extractor_normalizes_windows_vietnamese_without_question_marks():
    expected = "Liên hiệp HTX Xanh · mở rộng mạng lưới 20 tỉnh"
    cp1258_compatible = "Liên hiê\u0323p HTX Xanh · mơ\u0309 rô\u0323ng ma\u0323ng lươ\u0301i 20 ti\u0309nh"
    content = cp1258_compatible.encode("cp1258")

    blocks, extractor, warnings = extract_document_blocks(
        "DOC-CP1258",
        "brief.txt",
        "text/plain",
        content,
    )

    assert extractor == "text_parser"
    assert warnings == []
    assert blocks[0].content == expected
    assert "?" not in blocks[0].content


def test_founder_can_upload_and_extract_csv_document(monkeypatch, tmp_path):
    client = configure_document_api(monkeypatch, tmp_path)
    headers = {"Authorization": "Bearer founder-token"}
    case_id = client.post(
        "/cases",
        headers=headers,
        json={
            "case_title": "CSV dossier",
            "request_type": "finance_assessment_request",
            "requested_action": "assess_cash_exposure",
        },
    ).json()["case_submission_id"]

    response = client.post(
        f"/cases/{case_id}/documents",
        headers=headers,
        data={"document_role": "cashflow_note"},
        files={
            "file": (
                "cashflow.csv",
                b"month,cash_in,cash_out\n2026-08,100,250\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 200
    document = response.json()
    assert document["filename"] == "cashflow.csv"
    assert document["extractor"] == "csv_parser"
    assert document["extraction_status"] == "extracted"
    assert json.loads(document["blocks"][0]["content"]) == [
        ["month", "cash_in", "cash_out"],
        ["2026-08", "100", "250"],
    ]


def test_text_and_json_extractors_preserve_line_and_json_path():
    text_blocks, _, _ = extract_document_blocks(
        "DOC-TEXT", "brief.md", "text/markdown", b"Heading\nCommercial scope"
    )
    json_blocks, _, _ = extract_document_blocks(
        "DOC-JSON", "brief.json", "application/json", json.dumps({"customer": {"name": "Customer 5"}}).encode()
    )

    assert text_blocks[0].source_location.line_start == 1
    assert text_blocks[0].source_location.line_end == 2
    assert json_blocks[0].source_location.json_path == "$.customer.name"


def test_masked_preview_does_not_expose_internal_identifiers():
    blocks, _, _ = extract_document_blocks(
        "DOC-MASK", "brief.txt", "text/plain", b"Customer CUS-005 uses contract CON-004"
    )

    assert "CUS-005" in blocks[0].content
    assert "CUS-005" not in blocks[0].masked_preview
    assert "[MASKED_INTERNAL_ID]" in blocks[0].masked_preview


def test_founder_can_open_the_persisted_original_document_after_case_reload(
    monkeypatch,
    tmp_path,
) -> None:
    """Removing the original-file route must break Founder document review."""
    client = configure_document_api(monkeypatch, tmp_path)
    headers = {"Authorization": "Bearer founder-token"}
    case_id = client.post(
        "/cases",
        headers=headers,
        json={
            "case_title": "Hồ sơ gốc",
            "request_type": "contract_continuation_review",
            "requested_action": "decide_continue_or_renegotiate",
        },
    ).json()["case_submission_id"]
    upload = client.post(
        f"/cases/{case_id}/documents",
        headers=headers,
        data={"document_role": "other"},
        files={"file": ("hồ sơ gốc.txt", "Nội dung hồ sơ nguyên bản".encode(), "text/plain")},
    )
    uploaded_document = upload.json()
    document_id = uploaded_document["document_id"]
    get_persistence_store().update_case_status(case_id, "decision_ready")
    reset_persistence_store()

    response = client.get(
        f"/cases/{case_id}/documents/{document_id}/original",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.content == "Nội dung hồ sơ nguyên bản".encode()
    assert response.headers["content-type"].startswith("text/plain")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("inline;")
    assert uploaded_document["filename"] in disposition


def test_judge_viewer_can_open_the_persisted_original_document(
    monkeypatch,
    tmp_path,
) -> None:
    client = configure_document_api(monkeypatch, tmp_path)
    admin_headers = {"Authorization": "Bearer founder-token"}
    judge_headers = {"Authorization": "Bearer judge-token"}
    case_id = client.post(
        "/cases",
        headers=admin_headers,
        json={
            "case_title": "Judge source review",
            "request_type": "contract_continuation_review",
            "requested_action": "decide_continue_or_renegotiate",
        },
    ).json()["case_submission_id"]
    upload = client.post(
        f"/cases/{case_id}/documents",
        headers=admin_headers,
        data={"document_role": "other"},
        files={"file": ("source.txt", b"original source", "text/plain")},
    ).json()

    response = client.get(
        f"/cases/{case_id}/documents/{upload['document_id']}/original",
        headers=judge_headers,
    )

    assert response.status_code == 200
    assert response.content == b"original source"


def test_original_document_endpoint_rejects_untrusted_storage_paths(
    monkeypatch,
    tmp_path,
) -> None:
    """Joining a persisted path without containment must never expose another file."""
    client = configure_document_api(monkeypatch, tmp_path)
    headers = {"Authorization": "Bearer founder-token"}
    case_id = client.post(
        "/cases",
        headers=headers,
        json={"case_title": "Traversal", "request_type": "RFQ", "requested_action": "review"},
    ).json()["case_submission_id"]
    upload = client.post(
        f"/cases/{case_id}/documents",
        headers=headers,
        data={"document_role": "other"},
        files={"file": ("brief.txt", b"safe", "text/plain")},
    ).json()
    outside = tmp_path / "outside.txt"
    outside.write_text("must stay private", encoding="utf-8")
    store = get_persistence_store()
    forged = store.get_document(case_id, upload["document_id"])
    assert forged is not None
    forged["storage_path"] = "..\\outside.txt"
    store.add_document(forged, "safe")

    response = client.get(
        f"/cases/{case_id}/documents/{upload['document_id']}/original",
        headers=headers,
    )

    assert response.status_code == 409
    assert "must stay private" not in response.text
