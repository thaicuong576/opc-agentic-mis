from opc_mis.contracts import CaseIntake, CasePackage, MatchResult
from opc_mis.evidence_gate import evaluate_evidence_gate


def intake():
    return CaseIntake(
        case_id="CASE-GATE",
        request_type="contract_acceptance_review",
        requested_action="review",
        customer_name="Customer 5",
        opportunity_description="Commercial rollout",
        payment_terms="30 days",
        submission_channel="raw_document_flow",
        attached_documents=["contract"],
    )


def package(*, missing=None):
    return CasePackage(
        case_meta={"case_id": "CASE-GATE", "request_type": "contract_acceptance_review"},
        customer={"customer_id": "CUS-005"},
        contract={"contract_id": "CON-004", "payment_terms": "30 days"},
        invoices=[{"invoice_id": "INV-001"}],
        cashflow={"month": "2026-06"},
        missing_evidence=missing or [],
        match_status="matched",
        readiness_status="decision_ready" if not missing else "reviewable",
    )


def test_evidence_gate_builds_ready_result_for_complete_matched_case():
    match = MatchResult(
        match_status="matched",
        matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        confidence=0.98,
    )

    result = evaluate_evidence_gate(intake(), match, package(), evidence_refs=["EVD-001"])

    assert result.status == "case_package_ready"
    assert result.case_package_id.startswith("PKG-")
    assert result.completeness_score == 1


def test_evidence_gate_routes_missing_internal_context_to_need_more_data():
    match = MatchResult(match_status="matched", matched_keys={"customer_id": "CUS-005"}, confidence=0.98)

    result = evaluate_evidence_gate(
        intake(),
        match,
        package(missing=["cashflow_snapshot", "credit_profile"]),
        evidence_refs=["EVD-001"],
    )

    assert result.status == "need_more_data"
    assert result.blocking_issues == ["CASHFLOW_SNAPSHOT_REQUIRED", "CREDIT_PROFILE_REQUIRED"]


def test_evidence_gate_keeps_candidate_review_separate_from_missing_evidence():
    match = MatchResult(
        match_status="candidate_review",
        candidate_matches=[{"customer_id": "CUS-001", "confidence": 0.8}],
        match_issues=["Operator confirmation required"],
        confidence=0.8,
    )

    result = evaluate_evidence_gate(intake(), match, None)

    assert result.status == "candidate_review"
    assert result.match_status == "candidate_review"


def test_evidence_gate_allows_complete_new_external_entity_to_build_package():
    external_intake = intake().model_copy(
        update={
            "case_id": "CASE-EXTERNAL",
            "customer_name": "Công ty TNHH Cơ khí Minh Tâm",
            "tax_code": None,
            "opportunity_description": "Số hóa báo giá và đơn hàng cho hai nhà máy.",
            "payment_terms": "Thanh toán theo các mốc triển khai và nghiệm thu.",
            "attached_documents": ["company_profile", "request_for_proposal"],
        }
    )
    match = MatchResult(
        match_status="new_external_entity",
        match_issues=["No internal customer candidate matched the external identity."],
        resolution_method="external_identity_not_found",
    )

    result = evaluate_evidence_gate(
        external_intake,
        match,
        None,
        evidence_refs=["EVD-COMPANY", "EVD-RFP"],
    )

    assert result.status == "case_package_ready"
    assert result.match_status == "new_external_entity"
    assert result.case_package_id.startswith("PKG-")
    assert result.blocking_issues == []
