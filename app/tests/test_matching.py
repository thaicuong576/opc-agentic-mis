import pandas as pd

from opc_mis.contracts import CaseIntake
from opc_mis.matching import resolve_match
from opc_mis.repository import WorkbookRepository


def build_repository():
    return WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame(
                [
                    {
                        "customer_id": "CUS-005",
                        "customer_name": "Customer 5",
                        "customer_type": "SME",
                        "province": "Dong Nai",
                        "industry": "Retail",
                        "strategic_value": "High",
                        "revenue_model": "Recurring",
                        "payment_reliability": "Medium",
                        "banking_fit_hint": "Working capital",
                    }
                ]
            ),
            "04_CONTRACTS": pd.DataFrame(
                [
                    {
                        "contract_id": "CON-004",
                        "customer_id": "CUS-005",
                        "start_date": "2026-06-01",
                        "end_date": "2026-12-31",
                        "status": "Draft",
                        "description": "Pilot rollout",
                        "contract_value": 420000000,
                        "gross_margin": 0.31,
                        "payment_terms": "30 days",
                    }
                ]
            ),
        }
    )


def test_match_resolver_returns_matched_for_customer_and_contract():
    intake = CaseIntake(
        case_id="CASE-001",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
    )

    result = resolve_match(intake, build_repository())

    assert result.match_status == "matched"
    assert result.matched_keys["customer_id"] == "CUS-005"
    assert result.matched_keys["contract_id"] == "CON-004"


def test_match_resolver_returns_not_matched_for_unknown_customer():
    intake = CaseIntake(
        case_id="CASE-002",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-999",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
    )

    result = resolve_match(intake, build_repository())

    assert result.match_status == "not_matched"
    assert "customer_id" in result.match_issues[0]


def test_match_resolver_uses_natural_legal_name_without_internal_id():
    intake = CaseIntake(
        case_id="CASE-NATURAL",
        request_type="opportunity_acceptance_review",
        requested_action="decide_go_to_contracting",
        customer_name="Customer 5",
        opportunity_description="New support opportunity",
        submission_channel="raw_document_flow",
    )

    result = resolve_match(intake, build_repository())

    assert result.match_status == "matched"
    assert result.matched_keys["customer_id"] == "CUS-005"
    assert result.resolution_method == "legal_name_exact"


def test_match_resolver_routes_ambiguous_names_to_candidate_review():
    repository = WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame(
                [
                    {"customer_id": "CUS-001", "customer_name": "Acme Trading", "province": "Hanoi"},
                    {"customer_id": "CUS-002", "customer_name": "Acme Trading", "province": "Danang"},
                ]
            )
        }
    )
    intake = CaseIntake(
        case_id="CASE-CANDIDATE",
        request_type="opportunity_acceptance_review",
        requested_action="review",
        customer_name="Acme Trading",
        opportunity_description="New opportunity",
        submission_channel="raw_document_flow",
    )

    result = resolve_match(intake, repository)

    assert result.match_status == "candidate_review"
    assert len(result.candidate_matches) == 2


def test_match_resolver_identifies_new_external_entity():
    intake = CaseIntake(
        case_id="CASE-EXTERNAL",
        request_type="opportunity_acceptance_review",
        requested_action="review",
        customer_name="Completely New Customer",
        opportunity_description="New opportunity",
        submission_channel="raw_document_flow",
    )

    result = resolve_match(intake, build_repository())

    assert result.match_status == "new_external_entity"


def test_weak_name_similarity_does_not_create_false_candidate_review():
    repository = WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame(
                [
                    {
                        "customer_id": "CUS-008",
                        "customer_name": "Công ty Xuất khẩu Mekong",
                        "province": "Cần Thơ",
                    }
                ]
            )
        }
    )
    intake = CaseIntake(
        case_id="CASE-MINH-TAM",
        request_type="RFQ",
        requested_action="review",
        customer_name="Công ty TNHH Cơ khí Minh Tâm",
        opportunity_description="Số hóa báo giá và đơn hàng cho hai nhà máy.",
        location_scope="Bình Dương",
        submission_channel="raw_document_flow",
    )

    result = resolve_match(intake, repository)

    assert result.match_status == "new_external_entity"
    assert result.candidate_matches == []
    assert result.resolution_method == "external_identity_not_found"


def test_unanchored_fuzzy_name_is_not_blocked_as_an_internal_candidate():
    repository = WorkbookRepository.from_frames(
        {
            "03_CUSTOMERS": pd.DataFrame(
                [{"customer_id": "CUS-008", "customer_name": "Duoc An Khang", "province": "Ha Noi"}]
            )
        }
    )
    intake = CaseIntake(
        case_id="CASE-EXTERNAL-LOOKALIKE",
        request_type="contract_continuation_review",
        requested_action="decide_continue_or_renegotiate",
        customer_name="Duoc pham An Khang",
        opportunity_description="Gia han dich vu van hanh.",
        submission_channel="raw_document_flow",
    )

    result = resolve_match(intake, repository)

    assert result.match_status == "new_external_entity"
    assert result.candidate_matches == []
