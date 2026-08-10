from __future__ import annotations

import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).parents[1]
ROOM_JS = ROOT / "frontend" / "rooms" / "input-data-room.js"
ROOM_CSS = ROOT / "frontend" / "styles" / "rooms" / "input-data-room.css"
WORKSPACE_HTML = ROOT / "frontend" / "founder_decision_workspace.html"


def _render(context: dict) -> str:
    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const context = JSON.parse(process.argv[2]);
context.actions = Object.fromEntries((context.availableActions || []).map((name) => [name, () => {}]));
const sandbox = { window: {}, Intl, console };
vm.runInNewContext(source, sandbox);
process.stdout.write(sandbox.window.OPCMISRooms.input.render(context));
"""
    result = subprocess.run(
        ["node", "-e", node_script, str(ROOM_JS), json.dumps(context)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def _render_after_extraction_then_action(context: dict, action: str) -> str:
    """Render one room instance after Founder opened a document then acted."""
    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const context = JSON.parse(process.argv[2]);
context.actions = Object.fromEntries((context.availableActions || []).map((name) => [name, () => {}]));
const sandbox = { window: { renderRoom: () => {} }, Intl, console };
vm.runInNewContext(source, sandbox);
const room = sandbox.window.OPCMISRooms.input;
room.render(context);
room.dispatch("openRawExtraction", "DOC-001");
room.dispatch(process.argv[3]);
process.stdout.write(room.render(context));
"""
    result = subprocess.run(
        ["node", "-e", node_script, str(ROOM_JS), json.dumps(context), action],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def _context(**overrides: object) -> dict:
    context = {
        "currentUser": {"role": "admin"},
        "selectedCaseId": "CASE-INPUT-001",
        "selectedRunId": "",
        "cases": [{"case_submission_id": "CASE-INPUT-001", "case_title": "Hồ sơ thật"}],
        "dashboardPayload": None,
        "rawCase": {"case_submission_id": "CASE-INPUT-001", "case_title": "Hồ sơ thật", "current_status": "created"},
        "rawDraft": None,
        "documents": [],
        "loading": False,
        "error": "",
        "actions": {},
    }
    context.update(overrides)
    return context


def test_input_room_renders_dynamic_files_and_supported_formats() -> None:
    rendered = _render(
        _context(
            documents=[
                {
                    "document_id": "DOC-1",
                    "filename": "proposal.pdf",
                    "mime_type": "application/pdf",
                    "extraction_status": "extracted",
                    "blocks": [
                        {
                            "evidence_id": "EVD-1",
                            "content_type": "text",
                            "masked_preview": "Khách hàng [MASKED_NUMBER]",
                            "content": "MUST NOT RENDER",
                            "source_location": {"page": 2, "paragraph_index": 4},
                        }
                    ],
                    "warnings": [],
                },
                {
                    "document_id": "DOC-2",
                    "filename": "finance.xlsx",
                    "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "extraction_status": "warning",
                    "blocks": [],
                    "warnings": ["Một sheet cần kiểm tra."],
                },
                ],
                rawExtractionPreview={
                    "document_id": "DOC-1",
                    "extractor": "pypdf",
                    "blocks": [
                        {
                            "evidence_id": "EVD-1",
                            "content_type": "text",
                            "content": "Khách hàng [MASKED_NUMBER]",
                            "source_location": {"page": 2, "paragraph_index": 4},
                        }
                    ],
                },
            )
        )
    assert "proposal.pdf" in rendered
    assert "finance.xlsx" in rendered
    assert "CSV" in rendered
    assert ".csv" in rendered
    assert "text/csv" in rendered
    assert 'data-extraction-status="extracted"' in rendered
    assert 'data-extraction-status="warning"' in rendered
    assert "PDF · DOCX · XLSX · CSV · TXT · MD · JSON" in rendered
    assert "Khách hàng [MASKED_NUMBER]" in rendered
    assert "MUST NOT RENDER" not in rendered
    assert "Trang 2 · Đoạn 4" in rendered


def test_security_review_renders_admin_actions_but_never_invents_raw_content_for_judge() -> None:
    review = {
        "status": "security_review_required",
        "redaction_version_id": "RED-001",
        "redaction_count": 2,
        "policy_source": {"data_class_sheet": "20_DATA_CLASS", "masking_examples_sheet": "21_MASKING_EXAMPLES"},
        "detection_summary": {"qwen_status": "unavailable"},
        "documents": [{"document_id": "DOC-001", "filename": "brief.txt", "blocks": [{
            "evidence_id": "EVD-001", "raw_content": "Internal raw phrase", "safe_content": "TOK-DAT-0001",
            "spans": [{"start": 0, "end": 8, "safe_start": 0, "safe_end": 12, "detector": "qwen", "classification": "restricted"}],
        }]}],
    }
    admin = _render(_context(rawSecurityReview=review))
    assert "FOUNDER SECURITY REVIEW" in admin
    assert "Internal" in admin and "raw phrase" in admin
    assert "input-data-room__security-highlight--qwen" in admin
    assert "Qwen đề xuất" in admin
    assert "Che bổ sung theo cụm từ" in admin
    assert "Xem trước" in admin
    assert 'class="input-data-room__extraction"' not in admin
    judge_review = {**review, "documents": [{"document_id": "DOC-001", "filename": "brief.txt", "blocks": [{
        "evidence_id": "EVD-001", "safe_content": "TOK-DAT-0001", "spans": [],
    }]}]}
    judge = _render(_context(currentUser={"role": "judge_viewer"}, rawSecurityReview=judge_review))
    assert "Internal raw phrase" not in judge
    assert "Che bổ sung theo cụm từ" not in judge
    assert "Chế độ chỉ xem" in judge
    assert "XÁC NHẬN BẢN AN TOÀN" not in judge


def test_pending_security_review_places_its_progress_actions_above_the_review_content() -> None:
    review = {
        "status": "security_review_required",
        "redaction_version_id": "RED-001",
        "redaction_count": 2,
        "policy_source": {},
        "detection_summary": {"qwen_status": "completed"},
        "documents": [],
    }
    rendered = _render(
        _context(
            documents=[{
                "document_id": "DOC-001",
                "filename": "brief.txt",
                "extraction_status": "extracted",
                "blocks": [],
            }],
            rawSecurityReview=review,
            availableActions=["deferSecurityReview", "confirmSecurityReview"],
        )
    )

    action_bar = rendered[
        rendered.index('class="input-data-room__stage-action"'):
        rendered.index('class="input-data-room__screens')
    ]
    security_review = rendered[rendered.index('class="input-data-room__security-review"'):]

    assert 'data-action="deferSecurityReview"' in action_bar
    assert 'data-action="confirmSecurityReview"' in action_bar
    assert "<footer>" not in security_review


def test_security_review_uses_phrase_preview_instead_of_offsets_and_classification() -> None:
    """Founder masking must not require character coordinates or policy taxonomy."""
    review = {
        "status": "security_review_required",
        "redaction_version_id": "RED-001",
        "redaction_count": 1,
        "policy_source": {},
        "detection_summary": {"qwen_status": "completed"},
        "documents": [{
            "document_id": "DOC-001",
            "filename": "brief.txt",
            "blocks": [{
                "evidence_id": "EVD-001",
                "raw_content": "Liên hiệp HTX Xanh",
                "safe_content": "Liên hiệp HTX Xanh",
                "spans": [],
            }],
        }],
    }

    rendered = _render(
        _context(
            rawSecurityReview=review,
            rawPhraseRedactionPreview={
                "preview_id": "RDP-001",
                "redaction_version_id": "RED-001",
                "document_count": 1,
                "occurrence_count": 3,
                "matches": [{
                    "document_id": "DOC-001",
                    "filename": "brief.txt",
                    "occurrence_count": 3,
                }],
            },
            availableActions=["previewPhraseRedaction", "applyPhraseRedaction"],
        )
    )

    assert 'id="security-redaction-phrase"' in rendered
    assert 'data-action="previewPhraseRedaction"' in rendered
    assert 'data-action="applyPhraseRedaction"' in rendered
    assert "3 lần xuất hiện trong 1 tài liệu" in rendered
    assert "brief.txt" in rendered
    assert "security-redaction-start-" not in rendered
    assert "security-redaction-end-" not in rendered
    assert "security-redaction-class-" not in rendered


def test_starting_security_review_while_viewing_extraction_opens_review_surface() -> None:
    review = {
        "status": "security_review_required",
        "redaction_version_id": "RED-001",
        "redaction_count": 1,
        "policy_source": {},
        "detection_summary": {"qwen_status": "completed"},
        "documents": [{
            "document_id": "DOC-001",
            "filename": "brief.txt",
            "blocks": [{
                "evidence_id": "EVD-001",
                "raw_content": "Customer name",
                "safe_content": "TOK-ORG-0001",
                "spans": [],
            }],
        }],
    }
    rendered = _render_after_extraction_then_action(
        _context(
            documents=[{
                "document_id": "DOC-001",
                "filename": "brief.txt",
                "extraction_status": "extracted",
            }],
            rawSecurityReview=review,
            availableActions=["openRawExtraction", "loadSecurityReview"],
        ),
        "loadSecurityReview",
    )

    assert "FOUNDER SECURITY REVIEW" in rendered
    assert 'class="input-data-room__extraction"' not in rendered


def test_extraction_view_with_pending_security_review_has_recovery_actions() -> None:
    review = {
        "status": "security_review_required",
        "redaction_version_id": "RED-001",
        "redaction_count": 1,
        "policy_source": {},
        "detection_summary": {"qwen_status": "completed"},
        "documents": [],
    }
    rendered = _render_after_extraction_then_action(
        _context(
            documents=[{
                "document_id": "DOC-001",
                "filename": "brief.txt",
                "extraction_status": "extracted",
            }],
            rawSecurityReview=review,
            availableActions=["openRawExtraction"],
        ),
        "openRawExtraction",
    )

    assert "QUAY LẠI RÀ SOÁT BẢN AN TOÀN" in rendered
    assert "TIẾP TỤC RÀ SOÁT BẢN AN TOÀN" in rendered


def test_missing_required_review_fields_remain_editable_for_admin() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "normalized_intake": {"case_title": "Hồ sơ cần bổ sung"},
                "readiness": {"missing_fields": ["request_type", "customer_identity"]},
            },
        )
    )
    assert 'data-field="request_type"' in rendered
    assert 'data-field="customer_name"' in rendered


def test_input_room_does_not_duplicate_raw_source_flow_with_outer_stage() -> None:
    rendered = _render(
        _context(
            rawCase=None,
            inputModeControls='<div data-testid="input-mode-tabs">Raw documents</div>',
            inputSourceMarkup=(
                '<div data-input-panel="raw">'
                '<input id="raw-case-title">'
                '<input id="raw-case-documents" type="file">'
                '</div>'
            ),
        )
    )

    assert 'id="raw-case-title"' in rendered
    assert 'id="raw-case-documents"' in rendered
    assert 'class="input-data-room__steps"' not in rendered
    assert 'class="input-data-room__screens input-data-room__columns"' not in rendered
    assert 'class="input-data-room__footer"' not in rendered
    assert 'class="input-data-room__stage-action"' not in rendered


def test_each_staged_phase_places_its_primary_action_above_the_phase_content() -> None:
    phase_one = _render(_context(availableActions=["selectDocuments"]))
    phase_two = _render(
        _context(
            documents=[{
                "document_id": "DOC-001",
                "filename": "contract.pdf",
                "extraction_status": "extracted",
                "blocks": [],
            }],
            availableActions=["loadSecurityReview"],
        )
    )
    phase_three = _render(
        _context(
            rawDraft={
                "status": "needs_review",
                "normalized_intake": {"case_id": "CASE-INPUT-001", "customer_name": "Customer A"},
                "evidence_map": {"customer_name": ["EVD-001"]},
                "field_confidence": {"customer_name": "high"},
                "conflicting_fields": [],
                "readiness": {
                    "score": 100,
                    "can_start_analysis": True,
                    "status": "ready",
                    "missing_fields": [],
                    "unresolved_conflicts": [],
                    "checks": [],
                },
            },
            availableActions=["confirmAndRunIntake"],
        )
    )

    for rendered, expected_action in (
        (phase_one, "selectDocuments"),
        (phase_two, "loadSecurityReview"),
        (phase_three, "confirmAndRunIntake"),
    ):
        assert 'class="input-data-room__stage-action"' in rendered
        assert rendered.index('input-data-room__stage-action') < rendered.index('input-data-room__screens')
        assert f'data-action="{expected_action}"' in rendered
        assert 'class="input-data-room__footer"' not in rendered


def test_input_room_uses_shell_heading_instead_of_rendering_a_second_room_header() -> None:
    rendered = _render(_context())

    assert "ROOM 02" not in rendered
    assert 'class="input-data-room__header"' not in rendered
    assert 'id="input-data-case-select"' in rendered


def test_persisted_case_uses_the_same_modern_review_renderer_regardless_of_status() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "case_submission_id": "CASE-INPUT-001",
                "status": "needs_review",
                "normalized_intake": {
                    "case_id": "CASE-INPUT-001",
                    "request_type": "RFQ",
                    "requested_action": "Review quotation",
                    "customer_name": "Customer A",
                },
                "evidence_map": {"customer_name": ["EVD-1"]},
                "missing_fields": [],
                "field_confidence": {"customer_name": "high"},
                "conflicting_fields": [],
            },
            inputSourceMarkup="<div>LEGACY RAW DRAFT REVIEW</div>",
        )
    )

    assert "LEGACY RAW DRAFT REVIEW" not in rendered
    assert "input-data-room__normalized-fields" in rendered
    assert "Kiểm tra và xác nhận" in rendered


def test_phase_three_keeps_normalized_fields_in_a_bounded_scroll_region() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "status": "needs_review",
                "normalized_intake": {
                    "case_id": "CASE-INPUT-001",
                    "request_type": "contract_continuation_review",
                    "requested_action": "decide_continue_or_renegotiate",
                    "customer_name": "Customer A",
                    "contract_id": "CON-004",
                },
                "evidence_map": {},
                "field_confidence": {},
                "conflicting_fields": [],
            },
        )
    )
    css = ROOM_CSS.read_text(encoding="utf-8")

    assert '<div class="input-data-room__review-scroll"><ul class="input-data-room__normalized-fields">' in rendered
    assert rendered.index("input-data-room__review-scroll") < rendered.index("input-data-room__normalized-fields")
    assert ".input-data-room__review-scroll" in css
    assert "overflow-y: auto" in css
    assert "scrollbar-gutter: stable" in css


def test_input_room_uses_scoped_density_tokens_and_current_cache_versions() -> None:
    css = ROOM_CSS.read_text(encoding="utf-8")
    workspace = WORKSPACE_HTML.read_text(encoding="utf-8")

    assert "--input-room-gap: clamp(" in css
    assert "@media (min-width: 1440px)" in css
    assert "transform: scale(" not in css
    assert "zoom:" not in css
    assert "/static/styles/rooms/input-data-room.css?v=57" in workspace
    assert "/static/rooms/input-data-room.js?v=80" in workspace


def test_normalized_attachment_list_is_humanized_and_readable() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "status": "confirmed",
                "normalized_intake": {
                    "case_id": "CASE-INPUT-001",
                    "attached_documents": [
                        "01_de_nghi_danh_gia.txt",
                        "02_phu_luc_hop_dong.md",
                    ],
                },
                "evidence_map": {},
                "field_confidence": {},
                "conflicting_fields": [],
            },
        )
    )

    assert "Tài liệu đính kèm" in rendered
    assert "01_de_nghi_danh_gia.txt · 02_phu_luc_hop_dong.md" in rendered
    assert "attached documents" not in rendered


def test_input_case_picker_exposes_one_clear_new_case_action() -> None:
    rendered = _render(_context())

    assert rendered.count('data-action="startNewCase"') == 1
    assert "+ Tạo hồ sơ mới" in rendered


def test_new_case_picker_never_renders_a_previous_case_as_selected() -> None:
    rendered = _render(
        _context(
            cases=[{
                "case_submission_id": "CASE-OLD-001",
                "case_title": "Hồ sơ cũ",
            }],
            selectedCaseId="CASE-OLD-001",
            rawCase=None,
            rawDraft=None,
            rawConfirmedIntake=None,
        )
    )

    assert 'data-new-case-picker' in rendered
    assert 'Hồ sơ mới chưa được tạo' in rendered
    assert 'Hồ sơ cũ' not in rendered


def test_judge_input_case_picker_hides_new_case_action() -> None:
    rendered = _render(_context(currentUser={"role": "judge_viewer"}))

    assert 'data-action="startNewCase"' not in rendered


def test_input_room_renders_only_backend_readiness_and_single_cta() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "case_submission_id": "CASE-INPUT-001",
                "status": "needs_review",
                "normalized_intake": {
                    "case_id": "CASE-INPUT-001",
                    "customer_name": "Khách hàng thật",
                    "contract_id": "CON-1",
                },
                "evidence_map": {"customer_name": ["EVD-1"], "contract_id": []},
                "missing_fields": ["requested_action"],
                "field_confidence": {"customer_name": "high", "contract_id": "low"},
                "conflicting_fields": [],
                "readiness": {
                    "score": 71,
                    "can_start_analysis": False,
                    "status": "need_more_data",
                    "missing_fields": ["requested_action", "opportunity_scope_evidence"],
                    "unresolved_conflicts": [],
                    "checks": [
                        {"code": "request_type", "label": "Loại yêu cầu", "passed": True, "blocking": True, "detail": "Đã có loại yêu cầu."},
                        {"code": "requested_action", "label": "Hành động cần xem xét", "passed": False, "blocking": True, "detail": "Cần bổ sung hành động cần xem xét."},
                    ],
                },
            }
        )
    )
    assert "Mức độ sẵn sàng" in rendered
    assert "71%" in rendered
    assert "Chưa sẵn sàng phân tích" in rendered
    assert "Còn 2 mục cần xử lý" in rendered
    assert "Độ tin cậy của trường" not in rendered
    assert "Mức độ đầy đủ của bằng chứng" not in rendered
    assert "Cao" in rendered
    assert "Thấp" in rendered
    assert "Cần kiểm tra trước khi xác nhận" in rendered
    assert rendered.count("input-data-room__button--primary") == 1
    assert "raw JSON" not in rendered
    assert "/cases/" not in rendered


def test_evidence_blocked_case_offers_supplement_instead_of_dead_end() -> None:
    rendered = _render(
        _context(
            dashboardPayload={"status": {"dashboard_status": "need_more_data"}},
            rawDraft={
                "status": "confirmed",
                "normalized_intake": {"case_id": "CASE-INPUT-001"},
                "evidence_map": {},
                "field_confidence": {},
                "conflicting_fields": [],
            },
            rawConfirmedIntake={"confirmed_intake_id": "INTAKE-OLD"},
            intakeWorkflow={
                "resume_available": True,
                "supplement_received": False,
                "requires_renormalization": False,
                "resume_from": "evidence_gate",
            },
        )
    )

    assert "BỔ SUNG HỒ SƠ" in rendered
    assert "Xem Agent Workflow" not in rendered


def test_supplemented_case_offers_resume_after_new_draft_is_ready() -> None:
    rendered = _render(
        _context(
            dashboardPayload={"status": {"dashboard_status": "need_more_data"}},
            rawDraft={
                "status": "needs_review",
                "normalized_intake": {"case_id": "CASE-INPUT-001"},
                "evidence_map": {},
                "field_confidence": {},
                "conflicting_fields": [],
                "readiness": {
                    "score": 100,
                    "can_start_analysis": True,
                    "status": "ready",
                    "missing_fields": [],
                    "unresolved_conflicts": [],
                    "checks": [],
                },
            },
            intakeWorkflow={
                "resume_available": True,
                "supplement_received": True,
                "requires_renormalization": False,
                "resume_from": "evidence_gate",
            },
        )
    )

    assert "TIẾP TỤC PHÂN TÍCH" in rendered
    assert "Xem Agent Workflow" not in rendered


def test_confirmed_external_intake_does_not_show_historical_missing_ids_as_blockers() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "case_submission_id": "CASE-INPUT-001",
                "status": "confirmed",
                "normalized_intake": {
                    "case_id": "CASE-INPUT-001",
                    "customer_name": "Công ty TNHH Cơ khí Minh Tâm",
                    "opportunity_description": "Cơ hội mới có hồ sơ bên ngoài.",
                },
                "evidence_map": {"customer_name": ["EVD-1"]},
                "missing_fields": ["customer_id", "tax_code"],
                "field_confidence": {"customer_name": "high"},
                "conflicting_fields": [
                    {
                        "field": "estimated_contract_value",
                        "requires_resolution": False,
                    }
                ],
                "readiness": {
                    "score": 100,
                    "can_start_analysis": True,
                    "status": "ready",
                    "missing_fields": [],
                    "unresolved_conflicts": [],
                    "checks": [{"code": "customer_identity", "label": "Thông tin nhận diện khách hàng", "passed": True, "blocking": True, "detail": "Đã có tên khách hàng."}],
                },
            },
            rawConfirmedIntake={"confirmed_intake_id": "INTAKE-1"},
            dashboardPayload={
                "status": {
                    "readiness_status": "decision_ready",
                    "readiness_score": 100,
                    "can_start_analysis": True,
                },
                "zone_input_data": {
                    "data_health": {
                        "match_status": "new_external_entity",
                        "missing_evidence": [],
                    }
                },
            },
        )
    )

    assert "Cần kiểm tra trước khi xác nhận" not in rendered
    assert "Thiếu thông tin bắt buộc" not in rendered
    assert "Xung đột dữ liệu nguồn" not in rendered
    assert "Tất cả điều kiện bắt buộc đã đạt" in rendered


def test_input_room_keeps_case_and_exposes_honest_action_gaps_for_read_only_viewer() -> None:
    rendered = _render(
        _context(
            currentUser={"role": "judge_viewer"},
            documents=[
                {
                    "document_id": "DOC-9",
                    "filename": "failed.txt",
                    "mime_type": "text/plain",
                    "extraction_status": "failed",
                    "blocks": [],
                    "warnings": ["Không đọc được nội dung."],
                }
            ],
        )
    )
    assert "CASE-INPUT-001" in rendered
    assert "Chỉ xem" in rendered
    assert "Trích xuất lỗi" in rendered
    assert "Judge Viewer chỉ được xem tài liệu và trạng thái" in rendered
    assert "Chờ người phụ trách xác nhận" in rendered
    assert 'data-action="retryExtraction"' not in rendered


def test_input_room_source_uses_context_and_is_namespaced() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    css = ROOM_CSS.read_text(encoding="utf-8")
    assert "window.OPCMISRoomContext" not in source
    assert "context?.documents" in source
    assert "context?.rawDraft" in source
    assert "context?.dashboardPayload" in source
    assert "actionContext" in source
    assert "input-data-room" in css
    assert ".input-data-room__" in css
    assert "body " not in css


def _conflict_context(**overrides: object) -> dict:
    draft = {
        "normalized_intake": {
            "case_title": "Hồ sơ có mâu thuẫn",
            "estimated_contract_value": 500000000,
        },
        "field_confidence": {"estimated_contract_value": "medium"},
        "evidence_map": {"estimated_contract_value": ["EVD-DOC1-0001"]},
        "conflicting_fields": [
            {
                "field": "estimated_contract_value",
                "values": [
                    {"value": 500000000, "evidence_id": "EVD-DOC1-0001"},
                    {"value": 600000000, "evidence_id": "EVD-DOC2-0001"},
                ],
                "evidence_ids": ["EVD-DOC1-0001", "EVD-DOC2-0001"],
                "note": "Hai tài liệu có giá trị hợp đồng khác nhau.",
                "conflict_type": "true_conflict",
                "requires_resolution": True,
                "recommended_value": 500000000,
                "recommendation": "Giữ giá trị trong hợp đồng chính thức.",
            }
        ],
        "readiness": {
            "score": 80,
            "status": "needs_review",
            "checks": [],
            "can_start_analysis": False,
            "unresolved_conflicts": ["estimated_contract_value"],
            "missing_fields": [],
        },
    }
    documents = [
        {"document_id": "DOC1", "filename": "hop_dong_chinh.pdf", "blocks": [{"evidence_id": "EVD-DOC1-0001"}]},
        {"document_id": "DOC2", "filename": "de_xuat_gia.docx", "blocks": [{"evidence_id": "EVD-DOC2-0001"}]},
    ]
    return _context(rawDraft=draft, documents=documents, **overrides)


def test_conflict_callout_opens_detail_instead_of_dead_accept_button() -> None:
    rendered = _render(_conflict_context())
    assert 'data-action="openConflictDetail"' in rendered
    assert 'data-action="acceptConflict"' not in rendered
    assert "Xử lý mâu thuẫn" in rendered
    assert "Mâu thuẫn: Giá trị ước tính" in rendered


def test_conflict_field_compare_button_opens_detail() -> None:
    rendered = _render(_conflict_context())
    assert 'data-action="openConflictDetail"' in rendered
    assert 'data-action="compareSources"' not in rendered


def test_conflict_modal_lists_evidence_and_recommendation_when_active() -> None:
    rendered = _render(_conflict_context(activeConflictField="estimated_contract_value"))
    assert "hop_dong_chinh.pdf" in rendered
    assert "de_xuat_gia.docx" in rendered
    assert "Hai tài liệu có giá trị hợp đồng khác nhau." in rendered
    assert "Giữ giá trị trong hợp đồng chính thức." in rendered
    assert 'data-action="resolveConflict"' in rendered
    assert "Chấp nhận đề xuất" in rendered
    assert "Nhập giá trị khác" in rendered
    assert "Yêu cầu bổ sung hồ sơ" in rendered


def test_conflict_modal_hidden_when_no_active_field() -> None:
    rendered = _render(_conflict_context())
    assert "input-data-room__conflict-modal" not in rendered


def test_source_label_distinguishes_system_inferred_and_evidence() -> None:
    draft = {
        "normalized_intake": {
            "case_title": "Hồ sơ nguồn",
            "case_id": "CASE-SRC-001",
            "request_type": "opportunity_acceptance_review",
            "estimated_contract_value": 100,
        },
        "field_confidence": {"request_type": "medium", "estimated_contract_value": "high"},
        "field_source": {
            "case_id": "system",
            "request_type": "inferred",
            "estimated_contract_value": "evidence",
        },
        "evidence_map": {"estimated_contract_value": ["EVD-DOC1-0001"]},
        "conflicting_fields": [],
    }
    rendered = _render(_context(rawDraft=draft))
    assert "Nguồn hệ thống" in rendered
    assert "Nguồn: Suy ra từ hồ sơ" in rendered
    assert "Có nguồn" in rendered
    assert "Không áp dụng" in rendered


def test_request_type_with_value_never_shows_missing_confidence() -> None:
    draft = {
        "normalized_intake": {
            "case_title": "Hồ sơ đã suy luận",
            "request_type": "opportunity_acceptance_review",
            "requested_action": "decide_go_to_contracting",
        },
        "field_confidence": {},
        "field_source": {"request_type": "inferred", "requested_action": "inferred"},
        "evidence_map": {},
        "conflicting_fields": [],
    }
    rendered = _render(_context(rawDraft=draft))
    request_type_block = rendered[rendered.index('data-field="request_type"'):]
    request_type_block = request_type_block[:request_type_block.index("</li>")]
    assert "input-data-room__confidence--unknown" not in request_type_block
    requested_action_block = rendered[rendered.index('data-field="requested_action"'):]
    requested_action_block = requested_action_block[:requested_action_block.index("</li>")]
    assert "input-data-room__confidence--unknown" not in requested_action_block


def test_normalized_business_enums_are_presented_as_founder_language() -> None:
    """Falling back to raw snake_case makes the review unintelligible to a Founder."""
    draft = {
        "normalized_intake": {
            "request_type": "contract_continuation_review",
            "requested_action": "decide_continue_or_renegotiate",
            "submission_channel": "raw_document_flow",
        },
        "field_confidence": {},
        "field_source": {
            "request_type": "inferred",
            "requested_action": "inferred",
            "submission_channel": "system",
        },
        "evidence_map": {},
        "conflicting_fields": [],
    }

    rendered = _render(_context(rawDraft=draft))

    assert "Đánh giá tiếp tục hợp đồng" in rendered
    assert "Quyết định tiếp tục hoặc đàm phán lại" in rendered
    assert "Hồ sơ doanh nghiệp tải lên" in rendered
    assert "contract_continuation_review" not in rendered
    assert "decide_continue_or_renegotiate" not in rendered
    assert "raw_document_flow" not in rendered


def test_normalized_field_has_one_value_and_an_explicit_edit_action() -> None:
    """Rendering a permanent editor beside the value duplicates every extracted fact."""
    draft = {
        "normalized_intake": {"customer_name": "Liên hiệp HTX Xanh"},
        "field_confidence": {"customer_name": "high"},
        "field_source": {"customer_name": "evidence"},
        "evidence_map": {"customer_name": ["EVD-001"]},
        "conflicting_fields": [],
    }

    rendered = _render(
        _context(
            rawDraft=draft,
            availableActions=["updateDraftField"],
        )
    )
    field = rendered[rendered.index('data-field="customer_name"'):]
    field = field[:field.index("</li>")]

    assert field.count("Liên hiệp HTX Xanh") == 1
    assert 'data-action="editNormalizedField"' in field
    assert "input-data-room__field-editor" not in field


def test_missing_normalized_field_is_an_immediately_editable_founder_input() -> None:
    rendered = _render(
        _context(
            rawDraft={
                "normalized_intake": {"customer_name": ""},
                "field_confidence": {"customer_name": "unknown"},
                "field_source": {"customer_name": "none"},
                "evidence_map": {"customer_name": []},
                "conflicting_fields": [],
                "missing_fields": ["customer_identity"],
            },
            availableActions=["updateDraftField"],
        )
    )
    field = rendered[rendered.index('data-field="customer_name"'):]
    field = field[:field.index("</li>")]

    assert "Cần Founder xác nhận" in field
    assert 'data-normalized-field-input="customer_name"' in field
    assert "Nhập giá trị Founder xác nhận" in field
    assert 'data-action="editNormalizedField"' not in field


def test_view_document_action_opens_the_extraction_preview_in_place() -> None:
    """The primary document action demonstrates what the extraction pipeline produced."""
    rendered = _render(
        _context(
            documents=[{
                "document_id": "DOC-ORIGINAL-001",
                "filename": "contract.pdf",
                "mime_type": "application/pdf",
                "extraction_status": "completed",
                "blocks": [],
                "warnings": [],
            }],
            availableActions=["openRawExtraction"],
        )
    )

    assert 'data-action="openRawExtraction"' in rendered
    assert 'data-action="openOriginalDocument"' not in rendered


def test_extraction_action_switches_the_second_screen_out_of_security_review() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")

    assert 'screenTwoView = "extraction";' in source
    assert "activeScreen = 2;" in source
    assert 'screenTwoView !== "extraction"' in source
    assert "showSecurityReview ? renderSecurityReview(safeContext) : renderExtractedColumn(safeContext)" in source


def test_legend_explains_source_and_confidence() -> None:
    rendered = _render(_conflict_context())
    assert "Nguồn: căn cứ tạo ra giá trị" in rendered
    assert "Độ tin cậy: mức chắc chắn sau đối chiếu với evidence" in rendered
