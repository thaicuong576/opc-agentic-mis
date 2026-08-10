from opc_mis.api_governance import evaluate_api_handling_rules
from opc_mis.contracts import CasePackage, DecisionAgentOutput


def _package(*, request_type="partner_precheck_review", missing=None, alerts=None):
    return CasePackage(
        case_meta={"case_id": "CASE-POLICY-001", "request_type": request_type},
        risk_rules=[], bank_products=[], missing_evidence=missing or [], alerts=alerts or [],
        match_status="matched", readiness_status="decision_ready",
    )


def test_partner_precheck_evidence_gap_is_a_real_safe_failure():
    results = evaluate_api_handling_rules(
        [{"rule_id": "API-H-002", "possible_issue": "Evidence incomplete"}],
        _package(missing=["receivable_list"]),
    )
    assert results == [{
        "rule_id": "API-H-002", "status": "need_more_data",
        "blocks_external_action": True, "requires_human_approval": True,
        "reason": "Partner pre-check is unavailable until required evidence is complete.",
        "source_sheet": "22_API_HANDLING_RULES",
    }]


def test_low_confidence_and_suspicious_transaction_require_founder_review():
    output = DecisionAgentOutput(
        agent_name="Decision & Partner Agent", status="completed", summary="Tóm tắt",
        confidence="low", recommended_decision="accept_with_conditions",
        next_recommended_route="founder_approval",
    )
    results = evaluate_api_handling_rules(
        [
            {"rule_id": "API-H-003", "possible_issue": "Suspicious transaction"},
            {"rule_id": "API-H-008", "possible_issue": "Confidence below threshold"},
        ],
        _package(request_type="partner_precheck_review", alerts=[{"severity": "critical", "description": "Suspicious debit"}]),
        decision_output=output,
    )
    assert all(item["status"] == "approval_required" for item in results)
    assert all(item["requires_human_approval"] for item in results)
