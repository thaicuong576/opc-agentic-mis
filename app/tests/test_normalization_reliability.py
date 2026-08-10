from opc_mis.contracts import IntakeDraftPayload, SafeIntakePayload
from opc_mis.intake_normalization import (
    _evidence_backed_contract_value_fallback,
    _evidence_backed_request_fallback,
)
from opc_mis.security_review import confidential_value_mapping_key


def _safe_payload(content: str) -> SafeIntakePayload:
    return SafeIntakePayload.model_validate(
        {
            "safe_payload_version": "safe-intake-v2",
            "redaction_version_id": "RED-RELIABILITY-001",
            "case_reference": "TOK-DAT-RELIABILITY",
            "safe_evidence_blocks": [
                {
                    "evidence_id": "EVD-RELIABILITY-001",
                    "document_id": "DOC-RELIABILITY-001",
                    "filename": "approved-safe-evidence.txt",
                    "source_location": {"line_start": 1, "line_end": 1},
                    "safe_content": content,
                }
            ],
        }
    )


def test_generic_continuation_fallback_repairs_only_blank_fields_with_evidence_id():
    draft, evidence_map, fallbacks = _evidence_backed_request_fallback(
        _safe_payload("Đề nghị gia hạn dịch vụ theo phụ lục cho kỳ tiếp theo."),
        IntakeDraftPayload(),
        {},
    )

    assert draft.request_type == "contract_continuation_review"
    assert draft.requested_action == "decide_continue_or_renegotiate"
    assert evidence_map["request_type"] == ["EVD-RELIABILITY-001"]
    assert evidence_map["requested_action"] == ["EVD-RELIABILITY-001"]
    assert fallbacks == [
        {
            "field": "request_type",
            "rule_id": "NORM-FALLBACK-CONTINUATION-001",
            "evidence_id": "EVD-RELIABILITY-001",
        },
        {
            "field": "requested_action",
            "rule_id": "NORM-FALLBACK-CONTINUATION-001",
            "evidence_id": "EVD-RELIABILITY-001",
        },
    ]


def test_fallback_does_not_override_an_incompatible_existing_request_type():
    draft, evidence_map, fallbacks = _evidence_backed_request_fallback(
        _safe_payload("Hợp đồng được gia hạn thêm mười hai tháng."),
        IntakeDraftPayload(request_type="partner_precheck_review"),
        {},
    )

    assert draft.request_type == "partner_precheck_review"
    assert draft.requested_action is None
    assert evidence_map == {}
    assert fallbacks == []


def test_fallback_never_classifies_ambiguous_safe_evidence():
    draft, evidence_map, fallbacks = _evidence_backed_request_fallback(
        _safe_payload("Hồ sơ đang được rà soát trong phạm vi đã thống nhất."),
        IntakeDraftPayload(),
        {},
    )

    assert draft.request_type is None
    assert draft.requested_action is None
    assert evidence_map == {}
    assert fallbacks == []


def test_contract_value_fallback_restores_one_policy_classified_safe_band():
    payload = _safe_payload(
        "Giá trị [CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M] TOK-CON-480M0001 đã được xác nhận."
    )
    draft, evidence_map, fallbacks = _evidence_backed_contract_value_fallback(
        payload,
        IntakeDraftPayload(),
        {},
        {confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 1): "480.000.000 VND"},
    )

    assert draft.estimated_contract_value == 480_000_000
    assert evidence_map["estimated_contract_value"] == ["EVD-RELIABILITY-001"]
    assert fallbacks == [{
        "field": "estimated_contract_value",
        "rule_id": "NORM-FALLBACK-CONTRACT-VALUE-001",
        "evidence_id": "EVD-RELIABILITY-001",
    }]


def test_contract_value_fallback_keeps_safe_failure_for_multiple_values():
    payload = _safe_payload(
        "A [CONFIDENTIAL:CONTRACT_VALUE] TOK-CON-100M; B [CONFIDENTIAL:CONTRACT_VALUE] TOK-CON-480M."
    )
    draft, evidence_map, fallbacks = _evidence_backed_contract_value_fallback(
        payload,
        IntakeDraftPayload(),
        {},
        {
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 1): "100.000.000 VND",
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 2): "480.000.000 VND",
        },
    )

    assert draft.estimated_contract_value is None
    assert evidence_map == {}
    assert fallbacks == []


def test_contract_value_fallback_accepts_the_same_value_repeated_across_evidence():
    payload = _safe_payload("[CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M]")
    draft, evidence_map, fallbacks = _evidence_backed_contract_value_fallback(
        payload,
        IntakeDraftPayload(),
        {},
        {
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 1): "280.000.000 VND",
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 2): "280.000.000 VND",
        },
    )

    assert draft.estimated_contract_value == 280_000_000
    assert evidence_map["estimated_contract_value"] == ["EVD-RELIABILITY-001"]
    assert fallbacks[0]["rule_id"] == "NORM-FALLBACK-CONTRACT-VALUE-001"


def test_contract_value_fallback_prefers_an_explicit_total_over_a_monthly_fee():
    payload = _safe_payload(
        '[["Phí dịch vụ", "[CONFIDENTIAL:CONTRACT_VALUE_UNDER_100M] VND/tháng"], '
        '["Tổng giá trị", "[CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M] VND"]]'
    )
    draft, evidence_map, fallbacks = _evidence_backed_contract_value_fallback(
        payload,
        IntakeDraftPayload(),
        {},
        {
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 1): "40.000.000 VND",
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 2): "480.000.000 VND",
        },
    )

    assert draft.estimated_contract_value == 480_000_000
    assert evidence_map["estimated_contract_value"] == ["EVD-RELIABILITY-001"]
    assert fallbacks[0]["rule_id"] == "NORM-FALLBACK-CONTRACT-VALUE-001"


def test_contract_value_fallback_does_not_treat_approval_threshold_as_total_value():
    payload = _safe_payload(
        'Ngân sách đã duyệt là [CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M]. '
        'Founder phê duyệt do tổng giá trị vượt '
        '[CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M].'
    )
    draft, evidence_map, fallbacks = _evidence_backed_contract_value_fallback(
        payload,
        IntakeDraftPayload(),
        {},
        {
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 1): "480.000.000 VND",
            confidential_value_mapping_key("EVD-RELIABILITY-001", "contract_value", 2): "300.000.000 VND",
        },
    )

    assert draft.estimated_contract_value == 480_000_000
    assert evidence_map["estimated_contract_value"] == ["EVD-RELIABILITY-001"]
    assert fallbacks[0]["rule_id"] == "NORM-FALLBACK-CONTRACT-VALUE-001"
