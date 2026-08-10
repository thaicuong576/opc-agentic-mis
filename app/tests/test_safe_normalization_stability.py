"""Regression coverage for SafeBusinessContext canonicalization.

The inputs intentionally contain only safe tokens/bands.  No fixture folder,
case key, raw document or expected-output lookup participates in the route.
"""
from __future__ import annotations

import pytest

from opc_mis.contracts import IntakeDraftPayload, NormalizationModelOutput, SafeIntakePayload
from opc_mis.intake_normalization import (
    _canonicalize_candidate,
    _canonicalize_conflicting_fields,
    _normalization_payload,
)
from opc_mis.security_review import build_safe_business_context


def _payload(safe_content: str, evidence_id: str) -> SafeIntakePayload:
    block = {
        "evidence_id": evidence_id,
        "document_id": f"DOC-{evidence_id}",
        "filename": "not-sent-to-openai.txt",
        "source_location": {"line_start": 1, "line_end": 1},
        "safe_content": safe_content,
    }
    context = build_safe_business_context(
        [
            # Model validation keeps this fixture aligned with the security
            # boundary rather than relying on a raw dict shape.
            SafeIntakePayload.model_validate({
                "safe_payload_version": "safe-intake-v2",
                "redaction_version_id": "RED-CONTEXT",
                "case_reference": "TOK-DAT-CONTEXT",
                "safe_evidence_blocks": [block],
            }).safe_evidence_blocks[0]
        ],
        policy_source={"policy_sha256": "policy-stability-test"},
    )
    return SafeIntakePayload.model_validate({
        "safe_payload_version": "safe-intake-v2",
        "redaction_version_id": f"RED-{evidence_id}",
        "case_reference": "TOK-DAT-STABILITY",
        "evidence_references": [evidence_id],
        "safe_evidence_blocks": [block],
        "safe_business_context": context.model_dump(mode="json"),
        "policy_source": {"policy_sha256": "policy-stability-test"},
    })


@pytest.mark.parametrize(
    ("safe_content", "expected_request_type", "expected_action"),
    [
        ("Service renewal requested for the next period.", "contract_continuation_review", "decide_continue_or_renegotiate"),
        ("New opportunity requires a quotation review.", "opportunity_acceptance_review", "decide_go_to_contracting"),
        ("Trade finance pre-check requested before external outreach.", "partner_precheck_review", "decide_external_precheck_or_hold"),
        ("New contract assessment is needed.", "opportunity_acceptance_review", "decide_go_to_contracting"),
        ("Finance assessment for cash exposure is requested.", "finance_assessment_request", "assess_cash_exposure"),
    ],
    ids=["duoc-an-khang-shape", "mekong-shape", "hai-dang-shape", "synthetic-non-fixture", "finance-assessment"],
)
def test_safe_taxonomy_is_stable_for_ten_candidate_variations(
    safe_content: str,
    expected_request_type: str,
    expected_action: str,
) -> None:
    payload = _payload(safe_content, "EVD-STABLE-001")
    actual = []
    for index in range(10):
        candidate = NormalizationModelOutput(
            normalized_intake=IntakeDraftPayload(
                request_type="partner_precheck_review" if index % 2 else None,
                requested_action="decide_external_precheck_or_hold" if index % 3 else None,
                customer_name="TOK-ORG-UNVERIFIED",
                opportunity_description="Business scope retained as a safe clause.",
            ),
            evidence_map={
                "request_type": ["EVD-STABLE-001"],
                "requested_action": ["EVD-STABLE-001"],
                "opportunity_description": ["EVD-STABLE-001"],
                # This invalid reference must never become canonical.
                "customer_name": ["EVD-NOT-IN-CONTEXT"],
            },
        )
        draft, evidence_map, _fallbacks, events = _canonicalize_candidate(payload, candidate)
        actual.append((draft.request_type, draft.requested_action, tuple(evidence_map["request_type"])))
        assert draft.customer_name is None

    assert actual == [(expected_request_type, expected_action, ("EVD-STABLE-001",))] * 10


def test_context_preserves_semantic_clause_and_transforms_confidential_value() -> None:
    payload = _payload(
        "Service renewal. Value [CONFIDENTIAL:CONTRACT_VALUE_100M_TO_500M] TOK-CON-ABC.",
        "EVD-CONTEXT-001",
    )
    facts = payload.safe_business_context.facts
    assert any(fact.transformation_method == "band" and fact.field == "contract_value_band" for fact in facts)
    assert any(fact.transformation_method == "semantic_clause" and "Service renewal" in str(fact.value) for fact in facts)


def test_context_preserves_tokenized_customer_and_contract_identifiers() -> None:
    payload = _payload(
        "Customer ID: TOK-CUS-READY\nContract ID: TOK-CON-READY",
        "EVD-IDENTIFIERS-001",
    )

    fields = {fact.field for fact in payload.safe_business_context.facts}

    assert {"customer_id", "contract_id"}.issubset(fields)


def test_canonicalizer_records_a_safe_taxonomy_resolution() -> None:
    payload = _payload("New opportunity requires a quotation review.", "EVD-TRACE-001")
    _draft, _map, _fallbacks, events = _canonicalize_candidate(
        payload,
        NormalizationModelOutput(
            normalized_intake=IntakeDraftPayload(
                request_type="partner_precheck_review",
                requested_action="decide_external_precheck_or_hold",
            ),
            evidence_map={
                "request_type": ["EVD-TRACE-001"],
                "requested_action": ["EVD-TRACE-001"],
            },
        ),
    )
    assert {event["source"] for event in events} == {"deterministic_taxonomy"}
    assert {event["evidence_id"] for event in events} == {"EVD-TRACE-001"}


def test_customer_type_is_not_a_blocking_customer_name_conflict() -> None:
    output = NormalizationModelOutput(
        normalized_intake=IntakeDraftPayload(customer_name="Liên hiệp HTX Xanh"),
        conflicting_fields=[{
            "field": "customer_name",
            "values": ["Liên hiệp HTX Xanh", "Cooperative"],
            "evidence_ids": ["EVD-NAME", "EVD-TYPE"],
            "conflict_type": "true_conflict",
            "requires_resolution": True,
            "recommended_value": "Liên hiệp HTX Xanh",
        }],
    )

    assert _canonicalize_conflicting_fields(
        output,
        valid_evidence_ids={"EVD-NAME", "EVD-TYPE"},
    ) == []


def test_real_customer_name_conflict_remains_blocking() -> None:
    output = NormalizationModelOutput(
        normalized_intake=IntakeDraftPayload(customer_name="Công ty An Phú"),
        conflicting_fields=[{
            "field": "customer_name",
            "values": ["Công ty An Phú", "Công ty An Phát"],
            "evidence_ids": ["EVD-NAME-A", "EVD-NAME-B"],
            "conflict_type": "true_conflict",
            "requires_resolution": True,
            "recommended_value": "Công ty An Phú",
        }],
    )

    actual = _canonicalize_conflicting_fields(
        output,
        valid_evidence_ids={"EVD-NAME-A", "EVD-NAME-B"},
    )

    assert len(actual) == 1
    assert actual[0]["requires_resolution"] is True


def test_openai_payload_excludes_evidence_blocks_and_safe_content() -> None:
    payload = _payload("New opportunity for TOK-ORG-ABC.", "EVD-BOUNDARY-001")
    sent = _normalization_payload(payload)
    serialized = str(sent)
    assert "safe_business_context" in sent
    assert "safe_evidence_blocks" not in serialized
    assert "safe_content" not in serialized
    assert "filename" not in serialized
