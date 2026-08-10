import json
import re
from datetime import datetime, timezone

from backend.api import test_support as api
from fastapi.testclient import TestClient

from backend.api.routers import security_review
from backend.api.services import normalization_operations

from opc_mis.contracts import IntakeDraftPayload, NormalizedIntakeDraft, RawCaseSubmission, SafeEvidenceBlock
from opc_mis.persistence import get_persistence_store, reset_persistence_store
from opc_mis.security_review import (
    MASKING_ENGINE_VERSION,
    ConfiguredQwenDetector,
    QwenDetectionError,
    build_security_review,
    build_safe_business_context,
    confidential_value_mapping_key,
    evidence_fingerprint,
    review_matches_documents,
    validate_qwen_spans,
)


def test_safe_context_classifies_unlabelled_internal_reference_by_code_prefix() -> None:
    """A reference in prose must retain its business identity for normalization."""
    context = build_safe_business_context(
        [
            SafeEvidenceBlock(
                evidence_id="EVD-ANPHU-001",
                document_id="DOC-ANPHU-001",
                filename="cover-letter.txt",
                source_location={"line_start": 1, "line_end": 1},
                safe_content="Customer TOK-CUS-001 is linked to contract TOK-CON-001.",
            )
        ],
        policy_source={"policy_sha256": "test-policy"},
    )

    assert {(fact.field, fact.value) for fact in context.facts} >= {
        ("customer_id", "TOK-CUS-001"),
        ("contract_id", "TOK-CON-001"),
    }


def configure(monkeypatch, tmp_path, *, access_control: bool = False) -> None:
    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("OPC_DOCUMENT_STORAGE_PATH", str(tmp_path / "documents"))
    monkeypatch.setenv("OPC_WORKBOOK_PATH", str(api.DEFAULT_WORKBOOK_PATH))
    monkeypatch.delenv("OPC_QWEN_DETECTOR_URL", raising=False)
    if access_control:
        monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "true")
        monkeypatch.setenv("OPC_ADMIN_USERNAME", "admin")
        monkeypatch.setenv("OPC_ADMIN_PASSWORD", "123")
        monkeypatch.setenv("OPC_ADMIN_TOKEN", "admin-token")
        monkeypatch.setenv("OPC_JUDGE_VIEWER_USERNAME", "judge")
        monkeypatch.setenv("OPC_JUDGE_VIEWER_PASSWORD", "123")
        monkeypatch.setenv("OPC_JUDGE_VIEWER_TOKEN", "judge-token")
    else:
        monkeypatch.delenv("OPC_ACCESS_CONTROL_ENABLED", raising=False)
    reset_persistence_store()


class StaticQwen:
    def detect(self, document_id: str, text: str):
        start = text.index("Minh Tâm")
        return [{"start": start, "end": start + len("Minh Tâm"), "classification": "restricted", "suggested_field": "company_name", "confidence": 0.9}]


class FailedQwen:
    def detect(self, document_id: str, text: str):
        raise QwenDetectionError("Qwen detection unavailable")


class LowQualityQwen:
    def detect(self, document_id: str, text: str):
        return [
            {"start": 0, "end": 4, "classification": "restricted", "suggested_field": "optional_field", "confidence": 0.0},
            {"start": 0, "end": 4, "classification": "restricted", "suggested_field": "company_name", "confidence": 0.4},
        ]


class CapturingQwen:
    def __init__(self) -> None:
        self.text = ""

    def detect(self, document_id: str, text: str):
        self.text = text
        value = "Công ty TNHH Minh Tâm"
        start = text.index(value)
        return [{
            "start": start,
            "end": start + len(value),
            "classification": "restricted",
            "suggested_field": "company_name",
            "confidence": 0.9,
        }]


def test_rule_tokenization_is_case_stable_and_qwen_invalid_offsets_are_rejected(tmp_path) -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-001", case_title="Security test", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    documents = [{
        "document_id": "DOC-SEC-001", "filename": "brief.txt", "sha256": "abc",
        "blocks": [{"evidence_id": "EVD-SEC-001", "content": "Khách hàng: Minh Tâm\nEmail: test@minhtam.example.com\nID: CUS-001", "source_location": {}}],
    }]
    first, _mapping = build_security_review(case=case, documents=documents, workbook=api.DEFAULT_WORKBOOK_PATH, qwen=StaticQwen())
    second, _mapping = build_security_review(case=case, documents=documents, workbook=api.DEFAULT_WORKBOOK_PATH, qwen=StaticQwen())
    first_safe = first.redacted_documents[0]["blocks"][0]["safe_content"]
    second_safe = second.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "Minh Tâm" not in first_safe and "test@minhtam.example.com" not in first_safe and "CUS-001" not in first_safe
    assert {token for token in first_safe.split() if token.startswith("TOK-")} == {token for token in second_safe.split() if token.startswith("TOK-")}
    assert validate_qwen_spans("abc", [{"start": 4, "end": 8, "classification": "restricted", "confidence": 0.9}]) == []


def test_safe_intake_v2_contains_only_bounded_redacted_evidence() -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-SAFE-V2", case_title="Security test", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    raw = "Khách hàng: Dược An Khang\nEmail: contact@ankhang.example.com\nGiá trị hợp đồng: 480.000.000 đồng\napi_key: sk-abcdefghijklmnop"
    review, mapping = build_security_review(
        case=case,
        documents=[{"document_id": "DOC-SAFE-V2", "filename": "brief.txt", "sha256": "safe-v2", "blocks": [
            {"evidence_id": "EVD-SAFE-V2", "content": raw, "source_location": {"line_start": 1, "line_end": 4}},
        ]}],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=LowQualityQwen(),
    )
    payload = review.safe_intake_payload.model_dump(mode="json")
    serialized = json.dumps(payload, ensure_ascii=False)
    assert payload["safe_payload_version"] == "safe-intake-v2"
    assert payload["safe_evidence_blocks"][0]["evidence_id"] == "EVD-SAFE-V2"
    assert payload["safe_evidence_blocks"][0]["source_location"]["line_start"] == 1
    assert "Dược An Khang" not in serialized
    assert "contact@ankhang.example.com" not in serialized
    assert "480.000.000" not in serialized
    assert "sk-abcdefghijklmnop" not in serialized
    assert "token_mapping" not in serialized
    safe_content = payload["safe_evidence_blocks"][0]["safe_content"]
    assert "[CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M]" in safe_content
    assert not re.search(r"\[CONFIDENTIAL:CONTRACT_VALUE[^\]]*\]\s+TOK-", safe_content)
    assert confidential_value_mapping_key("EVD-SAFE-V2", "contract_value", 1) in mapping
    assert any(value == "480.000.000 đồng" for value in mapping.values())


def test_rule_fallback_masks_sender_organisation_that_qwen_can_miss() -> None:
    """An email sender is an identity even without the usual company prefix."""
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-HTX-SENDER",
        case_title="HTX sender masking",
        request_type="RFQ",
        requested_action="review",
        customer_hint="",
        created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    raw = (
        "From: Liên hiệp HTX Xanh\n"
        "To: OPC Decision Workbench\n"
        "Subject: Đề nghị đánh giá CON-004\n\n"
        "Đề nghị đánh giá bộ hồ sơ đính kèm và đưa ra khuyến nghị theo quy trình."
    )
    review, mapping = build_security_review(
        case=case,
        documents=[{
            "document_id": "DOC-SEC-HTX-SENDER",
            "filename": "request_email.msg.txt",
            "sha256": "htx-sender",
            "blocks": [{"evidence_id": "EVD-SEC-HTX-SENDER", "content": raw, "source_location": {}}],
        }],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=LowQualityQwen(),
    )

    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "Liên hiệp HTX Xanh" not in safe
    assert "From: TOK-ORG-" in safe
    assert "CON-004" not in safe
    assert "company_name" in review.masked_fields
    assert any(value == "Liên hiệp HTX Xanh" for value in mapping.values())


def test_backend_removes_connector_secrets_before_qwen_without_shifting_offsets() -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-QWEN-MINIMUM", case_title="Minimum disclosure",
        request_type="RFQ", requested_action="review", customer_hint="",
        created_by="admin", created_at=datetime.now(timezone.utc).astimezone(),
    )
    qwen = CapturingQwen()
    raw = "api_key: sk-abcdefghijklmnop\nĐối tác Công ty TNHH Minh Tâm đang chờ duyệt."

    review, _mapping = build_security_review(
        case=case,
        documents=[{
            "document_id": "DOC-QWEN-MINIMUM",
            "filename": "brief.txt",
            "sha256": "minimum",
            "blocks": [{
                "evidence_id": "EVD-QWEN-MINIMUM",
                "content": raw,
                "source_location": {},
            }],
        }],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=qwen,
    )

    assert "sk-abcdefghijklmnop" not in qwen.text
    assert len(qwen.text) == len(raw)
    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "Công ty TNHH Minh Tâm" not in safe
    assert "[SECRET]" in safe


def test_total_value_in_structured_content_is_confidential_not_a_tax_token() -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-TOTAL", case_title="Security total", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    review, mapping = build_security_review(
        case=case,
        documents=[{"document_id": "DOC-SEC-TOTAL", "filename": "total.json", "sha256": "total", "blocks": [
            {"evidence_id": "EVD-SEC-TOTAL", "content": '["TOTAL 12 MONTHS", 480000000]', "source_location": {}},
        ]}],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=LowQualityQwen(),
    )
    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "[CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M]" in safe
    assert "TOK-TAX-" not in safe
    assert mapping[confidential_value_mapping_key("EVD-SEC-TOTAL", "contract_value", 1)] == "480000000"


def test_qwen_failure_requires_manual_review_before_confirmation(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path)
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-002", case_title="Security test", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    review, _mapping = build_security_review(
        case=case,
        documents=[{"document_id": "DOC-SEC-002", "filename": "brief.txt", "sha256": "abc", "blocks": [{"evidence_id": "EVD-SEC-002", "content": "Hồ sơ nội bộ", "source_location": {}}]}],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=FailedQwen(),
    )
    assert review.status == "security_review_required"
    assert review.detection_summary["qwen_status"] == "unavailable"


def test_team_pack_policy_masks_each_data_class_and_rejects_low_quality_qwen() -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-POLICY", case_title="Policy test", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    raw = """Khách hàng: Công ty TNHH Minh Tâm
Mã khách hàng: CUS-001
Mã hợp đồng: CON-7788
Mã đơn hàng: ORD-9001
Mã số thuế: 0312345678
Tài khoản: 123456789012
Đầu mối: Nguyễn Thị Lan, 0900 000 505, lan@example.com
Nguyễn Thị Lan sẽ phụ trách xác nhận chứng từ.
Hộ chiếu: B00050505
Giá trị hợp đồng: 780.000.000 VND
Cash flow: 2.45 tỷ VND
Eligibility score: 82
api_key: sk-abcdefghijklmnop
Biometric reference: FACE-TEMPLATE-001
Trạng thái: awaiting_partner_confirmation
"""
    review, mapping = build_security_review(
        case=case,
        documents=[{
            "document_id": "DOC-SEC-POLICY", "filename": "policy.txt", "sha256": "policy",
            "blocks": [{"evidence_id": "EVD-SEC-POLICY", "content": raw, "source_location": {}}],
        }],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=LowQualityQwen(),
    )
    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "Công ty TNHH Minh Tâm" not in safe
    assert "Nguyễn Thị Lan" not in safe
    assert "0312345678" not in safe and "123456789012" not in safe
    assert "lan@example.com" not in safe and "0900 000 505" not in safe and "B00050505" not in safe
    assert "780.000.000" not in safe and "2.45 tỷ" not in safe and "82" not in safe
    assert "sk-abcdefghijklmnop" not in safe
    assert "FACE-TEMPLATE-001" not in safe and "awaiting_partner_confirmation" not in safe
    assert "[SECRET]" in safe
    assert "[CONFIDENTIAL:CONTRACT_VALUE_500M_TO_1B]" in safe
    assert "[CONFIDENTIAL:CASHFLOW_1B_TO_5B]" in safe
    assert "[CONFIDENTIAL:ELIGIBILITY_SCORE]" in safe
    assert "TOK-CUS-" in safe and "TOK-CON-" in safe and "TOK-ORD-" in safe
    assert not re.search(r"\[CONFIDENTIAL:(?:CONTRACT_VALUE|CASHFLOW)[^\]]*\]\s+TOK-", safe)
    assert confidential_value_mapping_key("EVD-SEC-POLICY", "contract_value", 1) in mapping
    assert confidential_value_mapping_key("EVD-SEC-POLICY", "cashflow", 1) in mapping
    assert review.detection_summary["qwen_proposed_count"] == 1
    assert review.detection_summary["qwen_rejected_count"] == 1
    assert review.detection_summary["classification_counts"]["internal"] >= 2
    assert review.detection_summary["classification_counts"]["confidential"] >= 3
    assert review.detection_summary["classification_counts"]["restricted-secret"] >= 1
    assert all("optional_field" not in field for field in review.masked_fields)
    assert all(raw_value not in safe for raw_value in mapping.values())
    spans = review.redacted_documents[0]["blocks"][0]["spans"]
    assert all(0 <= span["safe_start"] < span["safe_end"] <= len(safe) for span in spans)
    assert all(safe[span["safe_start"]:span["safe_end"]].startswith(("TOK-", "[SECRET]", "[CONFIDENTIAL:")) for span in spans)


def test_qwen_accepts_team_pack_confidential_and_secret_fields_with_exact_policy_classification() -> None:
    from opc_mis.security_review import load_masking_policy

    policy = load_masking_policy(api.DEFAULT_WORKBOOK_PATH)
    text = "Cash flow: 2.45 billion VND\nbiometric reference: FACE-TEMPLATE-001"
    cashflow_start = text.index("2.45")
    biometric_start = text.index("FACE-TEMPLATE-001")
    accepted = validate_qwen_spans(text, [
        {
            "start": cashflow_start, "end": cashflow_start + len("2.45 billion VND"),
            "classification": "confidential", "suggested_field": "cashflow", "confidence": 0.9,
        },
        {
            "start": biometric_start, "end": biometric_start + len("FACE-TEMPLATE-001"),
            "classification": "restricted-secret", "suggested_field": "biometric_reference", "confidence": 0.9,
        },
    ], policy=policy)
    assert [span.suggested_field for span in accepted] == ["cashflow", "biometric_reference"]


def test_qwen_rejects_credit_profile_id_misclassified_as_contract_value() -> None:
    from opc_mis.security_review import load_masking_policy

    policy = load_masking_policy(api.DEFAULT_WORKBOOK_PATH)
    text = '[["Mã hồ sơ tín dụng", "CR-002"], ["Số tiền yêu cầu", 420000000]]'
    start = text.index("CR-002")

    accepted = validate_qwen_spans(text, [{
        "start": start,
        "end": start + len("CR-002"),
        "classification": "confidential",
        "suggested_field": "contract_value",
        "confidence": 0.9,
    }], policy=policy)

    assert accepted == []


def test_requested_amount_label_prevents_bare_number_from_becoming_tax_code() -> None:
    from opc_mis.security_review import load_masking_policy, rule_based_spans

    policy = load_masking_policy(api.DEFAULT_WORKBOOK_PATH)
    text = "Số tiền yêu cầu: 420000000"

    spans = rule_based_spans(text, policy=policy)

    assert [(span.suggested_field, text[span.start:span.end], span.classification) for span in spans] == [
        ("requested_amount", "420000000", "confidential"),
    ]


def test_flattened_credit_profile_masks_requested_amount_without_relabeling_credit_id() -> None:
    class ConfusedCreditProfileQwen:
        def detect(self, document_id: str, text: str):
            start = text.index("CR-002")
            return [{
                "start": start,
                "end": start + len("CR-002"),
                "classification": "confidential",
                "suggested_field": "contract_value",
                "confidence": 0.9,
            }]

    case = RawCaseSubmission(
        case_submission_id="CASE-CREDIT-PROFILE-MASKING",
        case_title="Credit profile masking",
        request_type="contract_continuation_review",
        requested_action="review",
        customer_hint="",
        created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    raw = (
        '[["10_CREDIT_PROFILE"], ["Trường dữ liệu", "Giá trị"], '
        '["Mã hồ sơ tín dụng", "CR-002"], ["Loại yêu cầu", "Performance bond"], '
        '["Số tiền yêu cầu", 420000000], ["Thời hạn", "Until contract acceptance"], '
        '["Cơ sở", "Contract CON-004"], ["Trạng thái phê duyệt", "Human approval required"]]'
    )

    review, mapping = build_security_review(
        case=case,
        documents=[{
            "document_id": "DOC-CREDIT-PROFILE",
            "filename": "04_commercial_schedule.xlsx",
            "sha256": "credit-profile",
            "blocks": [{
                "evidence_id": "EVD-CREDIT-PROFILE",
                "content": raw,
                "source_location": {"sheet": "10_CREDIT_PROFILE"},
            }],
        }],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=ConfusedCreditProfileQwen(),
    )

    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "CR-002" in safe
    assert "420000000" not in safe
    assert "[CONFIDENTIAL:FINANCIAL_VALUE_100M_TO_500M]" in safe
    assert "[CONFIDENTIAL:CONTRACT_VALUE_UNDER_100M]" not in safe
    assert confidential_value_mapping_key("EVD-CREDIT-PROFILE", "requested_amount", 1) in mapping
    assert any(
        fact.field == "financial_value_band" and fact.value == "100M_TO_500M"
        for fact in review.safe_intake_payload.safe_business_context.facts
    )
    assert review.detection_summary["qwen_rejected_count"] == 1


def test_qwen_classification_is_overridden_by_the_team_pack_policy() -> None:
    from opc_mis.security_review import load_masking_policy

    policy = load_masking_policy(api.DEFAULT_WORKBOOK_PATH)
    text = "Phone: 0900 111 222"
    start = text.index("0900")
    accepted = validate_qwen_spans(text, [{
        "start": start, "end": start + len("0900 111 222"),
        "classification": "restricted-secret", "suggested_field": "phone", "confidence": 0.9,
    }], policy=policy)
    assert len(accepted) == 1
    assert accepted[0].classification == "restricted"


def test_rule_based_fallback_masks_vietnamese_prose_contact_and_unlabelled_eligibility() -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-PROSE", case_title="Prose test", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    raw = "Đầu mối vận hành là Nguyễn Văn A, sẽ xác nhận chứng từ.\nĐiểm đủ điều kiện 82"
    review, _mapping = build_security_review(
        case=case,
        documents=[{"document_id": "DOC-SEC-PROSE", "filename": "prose.txt", "sha256": "prose", "blocks": [
            {"evidence_id": "EVD-SEC-PROSE", "content": raw, "source_location": {}},
        ]}],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=FailedQwen(),
    )
    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "Nguyễn Văn A" not in safe and "82" not in safe
    assert {"contact_name", "eligibility_score"}.issubset(review.masked_fields)


def test_rule_based_fallback_masks_inline_financial_values_without_qwen() -> None:
    case = RawCaseSubmission(
        case_submission_id="CASE-SEC-FINANCE", case_title="Finance prose test", request_type="RFQ",
        requested_action="review", customer_hint="", created_by="admin",
        created_at=datetime.now(timezone.utc).astimezone(),
    )
    raw = "Giá trị hợp đồng là 780.000.000 VND; dòng tiền dự kiến 2,45 tỷ VND."
    review, _mapping = build_security_review(
        case=case,
        documents=[{"document_id": "DOC-SEC-FINANCE", "filename": "finance.txt", "sha256": "finance", "blocks": [
            {"evidence_id": "EVD-SEC-FINANCE", "content": raw, "source_location": {}},
        ]}],
        workbook=api.DEFAULT_WORKBOOK_PATH,
        qwen=FailedQwen(),
    )
    safe = review.redacted_documents[0]["blocks"][0]["safe_content"]
    assert "780.000.000 VND" not in safe and "2,45 tỷ VND" not in safe
    assert {"contract_value", "cashflow"}.issubset(review.masked_fields)


def test_configured_qwen_timeout_is_reported_as_unavailable(monkeypatch) -> None:
    def timed_out(*_args, **_kwargs):
        raise TimeoutError("deadline")

    monkeypatch.setattr("opc_mis.security_review.urlopen", timed_out)
    try:
        ConfiguredQwenDetector("http://internal-qwen/detect", timeout_seconds=0.01).detect("DOC-1", "private text")
    except QwenDetectionError:
        pass
    else:
        raise AssertionError("Qwen timeout must not be treated as a safe detection result")


def test_legacy_review_is_invalidated_when_masking_engine_changes() -> None:
    documents = [{"document_id": "DOC-1", "sha256": "same"}]
    assert not review_matches_documents({"document_sha256": {"DOC-1": "same"}, "policy_source": {}}, documents)
    assert review_matches_documents(
        {
            "document_sha256": {"DOC-1": "same"},
            "policy_source": {
                "masking_engine_version": MASKING_ENGINE_VERSION,
                "evidence_fingerprint": evidence_fingerprint(documents),
            },
            "safe_intake_payload": {"safe_payload_version": "safe-intake-v2"},
        },
        documents,
    )


def test_review_is_invalidated_when_extraction_block_shape_changes() -> None:
    original = [{
        "document_id": "DOC-1",
        "sha256": "same",
        "blocks": [{"evidence_id": "EVD-1", "content_type": "table", "content": "[1]", "source_location": {"sheet": "A"}}],
    }]
    regrouped = [{
        **original[0],
        "blocks": [{"evidence_id": "EVD-1", "content_type": "table", "content": "[[1], [2]]", "source_location": {"sheet": "A"}}],
    }]
    review = {
        "document_sha256": {"DOC-1": "same"},
        "policy_source": {
            "masking_engine_version": MASKING_ENGINE_VERSION,
            "evidence_fingerprint": evidence_fingerprint(original),
        },
        "safe_intake_payload": {"safe_payload_version": "safe-intake-v2"},
    }

    assert review_matches_documents(review, original)
    assert not review_matches_documents(review, regrouped)


def test_api_blocks_normalize_before_confirmation_and_hides_raw_text_from_judge(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path, access_control=True)
    client = TestClient(api.app)
    headers = {"Authorization": "Bearer admin-token"}
    created = client.post("/cases", json={"case_title": "Sensitive", "request_type": "RFQ", "requested_action": "review"}, headers=headers)
    case_id = created.json()["case_submission_id"]
    upload = client.post(
        f"/cases/{case_id}/documents", headers=headers,
        data={"document_role": "other"},
        files={"file": ("brief.txt", b"Khach hang CUS-001; email test@example.com", "text/plain")},
    )
    assert upload.status_code == 200
    blocked = client.post(f"/cases/{case_id}/normalize", headers=headers)
    assert blocked.status_code == 409
    review = client.get(f"/cases/{case_id}/security-review", headers=headers)
    assert review.status_code == 200
    admin_span = review.json()["documents"][0]["blocks"][0]["spans"][0]
    assert {"start", "end", "safe_start", "safe_end"}.issubset(admin_span)
    judge = client.get(f"/cases/{case_id}/security-review", headers={"Authorization": "Bearer judge-token"})
    assert judge.status_code == 200
    assert "raw_content" not in str(judge.json())
    judge_span = judge.json()["documents"][0]["blocks"][0]["spans"][0]
    assert "start" not in judge_span and "end" not in judge_span
    assert {"safe_start", "safe_end"}.issubset(judge_span)
    forbidden = client.post(f"/cases/{case_id}/security-review/redactions", headers={"Authorization": "Bearer judge-token"}, json={"document_id": upload.json()["document_id"], "evidence_id": review.json()["documents"][0]["blocks"][0]["evidence_id"], "start": 0, "end": 5})
    assert forbidden.status_code == 403


def test_judge_security_review_read_never_creates_a_review_or_audit_event(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path, access_control=True)
    client = TestClient(api.app)
    admin_headers = {"Authorization": "Bearer admin-token"}
    judge_headers = {"Authorization": "Bearer judge-token"}
    created = client.post(
        "/cases",
        json={"case_title": "Judge read-only", "request_type": "RFQ", "requested_action": "review"},
        headers=admin_headers,
    )
    case_id = created.json()["case_submission_id"]
    client.post(
        f"/cases/{case_id}/documents",
        headers=admin_headers,
        data={"document_role": "other"},
        files={"file": ("brief.txt", b"Confidential source text", "text/plain")},
    )
    store = get_persistence_store()
    assert store.latest_security_redaction_version(case_id) is None

    not_started = client.get(f"/cases/{case_id}/security-review", headers=judge_headers)
    assert not_started.status_code == 404
    assert not_started.json()["detail"]["error_code"] == "SECURITY_REVIEW_NOT_STARTED"
    assert store.latest_security_redaction_version(case_id) is None

    admin_review = client.get(f"/cases/{case_id}/security-review", headers=admin_headers)
    assert admin_review.status_code == 200
    judge_review = client.get(f"/cases/{case_id}/security-review", headers=judge_headers)
    assert judge_review.status_code == 200
    assert "raw_content" not in str(judge_review.json())


def test_existing_only_security_review_read_never_starts_qwen_for_admin(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path, access_control=True)
    client = TestClient(api.app)
    headers = {"Authorization": "Bearer admin-token"}
    created = client.post(
        "/cases",
        json={"case_title": "Safe reload", "request_type": "RFQ", "requested_action": "review"},
        headers=headers,
    )
    case_id = created.json()["case_submission_id"]
    client.post(
        f"/cases/{case_id}/documents",
        headers=headers,
        data={"document_role": "other"},
        files={"file": ("brief.txt", b"Confidential source text", "text/plain")},
    )
    store = get_persistence_store()
    assert store.latest_security_redaction_version(case_id) is None

    not_started = client.get(f"/cases/{case_id}/security-review?existing_only=true", headers=headers)
    assert not_started.status_code == 404
    assert not_started.json()["detail"]["error_code"] == "SECURITY_REVIEW_NOT_STARTED"
    assert store.latest_security_redaction_version(case_id) is None

    started = client.get(f"/cases/{case_id}/security-review", headers=headers)
    assert started.status_code == 200
    rehydrated = client.get(f"/cases/{case_id}/security-review?existing_only=true", headers=headers)
    assert rehydrated.status_code == 200
    assert rehydrated.json()["redaction_version_id"] == started.json()["redaction_version_id"]


def test_admin_can_add_a_manual_redaction_or_defer_without_openai(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path, access_control=True)
    client = TestClient(api.app)
    headers = {"Authorization": "Bearer admin-token"}
    created = client.post("/cases", json={"case_title": "Manual mask", "request_type": "RFQ", "requested_action": "review"}, headers=headers)
    case_id = created.json()["case_submission_id"]
    upload = client.post(
        f"/cases/{case_id}/documents", headers=headers, data={"document_role": "other"},
        files={"file": ("brief.txt", b"Free text hidden phrase", "text/plain")},
    )
    review = client.get(f"/cases/{case_id}/security-review", headers=headers).json()
    block = review["documents"][0]["blocks"][0]
    changed = client.post(
        f"/cases/{case_id}/security-review/redactions", headers=headers,
        json={
            "document_id": upload.json()["document_id"],
            "evidence_id": block["evidence_id"],
            "start": 10, "end": 16, "classification": "restricted", "suggested_field": "manual_phrase",
        },
    )
    assert changed.status_code == 200
    assert changed.json()["redaction_version_id"] != review["redaction_version_id"]
    assert "TOK-" in changed.json()["documents"][0]["blocks"][0]["safe_content"]
    deferred = client.post(
        f"/cases/{case_id}/security-review/defer", headers=headers,
        json={"redaction_version_id": changed.json()["redaction_version_id"]},
    )
    assert deferred.status_code == 200
    audit = client.get(f"/audit-events?case_id={case_id}", headers=headers).json()["items"]
    assert {"manual_redaction_added", "security_review_deferred"}.issubset({item["action"] for item in audit})


def test_founder_previews_and_masks_a_phrase_across_the_entire_dossier(monkeypatch, tmp_path) -> None:
    """Applying one selected span instead of every occurrence would violate the Founder contract."""
    configure(monkeypatch, tmp_path, access_control=True)
    client = TestClient(api.app)
    headers = {"Authorization": "Bearer admin-token"}
    case_id = client.post(
        "/cases",
        json={"case_title": "Whole dossier mask", "request_type": "RFQ", "requested_action": "review"},
        headers=headers,
    ).json()["case_submission_id"]
    for filename, content in (
        ("profile.txt", "Liên hiệp HTX Xanh — hồ sơ. LIÊN   HIỆP HTX XANH."),
        ("contract.txt", "Đối tác Liên hiệp HTX Xanh ký hợp đồng."),
    ):
        response = client.post(
            f"/cases/{case_id}/documents",
            headers=headers,
            data={"document_role": "other"},
            files={"file": (filename, content.encode(), "text/plain")},
        )
        assert response.status_code == 200
    review = client.get(f"/cases/{case_id}/security-review", headers=headers).json()

    preview = client.post(
        f"/cases/{case_id}/security-review/redaction-previews",
        headers=headers,
        json={"text": "liên hiệp htx xanh"},
    )

    assert preview.status_code == 200
    assert preview.json()["redaction_version_id"] == review["redaction_version_id"]
    assert preview.json()["document_count"] == 2
    assert preview.json()["occurrence_count"] == 3
    assert [item["occurrence_count"] for item in preview.json()["matches"]] == [2, 1]

    applied = client.post(
        f"/cases/{case_id}/security-review/redactions/by-text",
        headers=headers,
        json={
            "preview_id": preview.json()["preview_id"],
            "redaction_version_id": review["redaction_version_id"],
        },
    )

    assert applied.status_code == 200
    assert applied.json()["redaction_version_id"] != review["redaction_version_id"]
    safe_text = " ".join(
        block["safe_content"]
        for document in applied.json()["documents"]
        for block in document["blocks"]
    )
    assert "Liên hiệp HTX Xanh" not in safe_text
    assert "LIÊN   HIỆP HTX XANH" not in safe_text
    stale = client.post(
        f"/cases/{case_id}/security-review/redactions/by-text",
        headers=headers,
        json={
            "preview_id": preview.json()["preview_id"],
            "redaction_version_id": review["redaction_version_id"],
        },
    )
    assert stale.status_code == 409


def test_phrase_redaction_preview_rejects_text_absent_from_the_dossier(monkeypatch, tmp_path) -> None:
    """A zero-match preview must not create a misleading redaction action."""
    configure(monkeypatch, tmp_path, access_control=True)
    client = TestClient(api.app)
    headers = {"Authorization": "Bearer admin-token"}
    case_id = client.post(
        "/cases",
        json={"case_title": "No match", "request_type": "RFQ", "requested_action": "review"},
        headers=headers,
    ).json()["case_submission_id"]
    client.post(
        f"/cases/{case_id}/documents",
        headers=headers,
        data={"document_role": "other"},
        files={"file": ("brief.txt", b"Ordinary dossier text", "text/plain")},
    )
    client.get(f"/cases/{case_id}/security-review", headers=headers)

    response = client.post(
        f"/cases/{case_id}/security-review/redaction-previews",
        headers=headers,
        json={"text": "phrase that does not exist"},
    )

    assert response.status_code == 422


def test_qwen_outage_requires_manual_confirmation_then_allows_safe_normalization(monkeypatch, tmp_path) -> None:
    configure(monkeypatch, tmp_path, access_control=True)
    monkeypatch.setattr(security_review, "configured_qwen_detector", lambda: FailedQwen())
    client = TestClient(api.app)
    headers = {"Authorization": "Bearer admin-token"}
    created = client.post(
        "/cases",
        json={"case_title": "Manual fallback", "request_type": "RFQ", "requested_action": "review"},
        headers=headers,
    )
    case_id = created.json()["case_submission_id"]
    client.post(
        f"/cases/{case_id}/documents",
        headers=headers,
        data={"document_role": "other"},
        files={"file": ("brief.txt", b"Customer Minh Tam; email safe@example.com", "text/plain")},
    )
    review = client.get(f"/cases/{case_id}/security-review", headers=headers).json()
    assert review["detection_summary"]["qwen_status"] == "unavailable"

    blocked = client.post(
        f"/cases/{case_id}/security-review/confirm",
        headers=headers,
        json={"redaction_version_id": review["redaction_version_id"]},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["error_code"] == "QWEN_DETECTION_UNAVAILABLE"

    confirmed = client.post(
        f"/cases/{case_id}/security-review/confirm",
        headers=headers,
        json={"redaction_version_id": review["redaction_version_id"], "manual_full_review_complete": True},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "confirmed"

    def safe_normalizer(case, _documents, *, safe_payload, **_kwargs):
        serialized = safe_payload.model_dump_json() if hasattr(safe_payload, "model_dump_json") else str(safe_payload)
        assert "safe@example.com" not in serialized
        return NormalizedIntakeDraft(
            draft_id="DRAFT-MANUAL-FALLBACK",
            case_submission_id=case.case_submission_id,
            normalized_intake=IntakeDraftPayload(
                case_id=case.case_submission_id,
                request_type="RFQ",
                requested_action="review",
                customer_name="Masked customer",
                opportunity_description="Reviewed from safe payload",
            ),
            created_by_model="safe-test",
            created_at=datetime.now(timezone.utc).astimezone(),
        )

    monkeypatch.setattr(normalization_operations, "normalize_case_submission", safe_normalizer)
    normalized = client.post(f"/cases/{case_id}/normalize", headers=headers)
    assert normalized.status_code == 200
    assert normalized.json()["draft"]["draft_id"] == "DRAFT-MANUAL-FALLBACK"
