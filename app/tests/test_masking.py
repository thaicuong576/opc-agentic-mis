import json

from opc_mis.contracts import CasePackage
from opc_mis.masking import mask_case_package_for_llm, mask_sensitive_payload


def sample_case_package():
    return CasePackage(
        case_meta={"case_id": "CASE-001", "request_type": "contract_acceptance_review"},
        customer={"customer_id": "CUS-005", "customer_name": "Customer 5"},
        contract={"contract_id": "CON-004", "description": "Contract CON-004 pilot rollout"},
        orders=[],
        invoices=[],
        bank_txn=[
            {
                "txn_id": "TXN-001",
                "account_id": "ACC-001",
                "counterparty_id": "CUS-005",
                "description": "Settlement for CON-004",
            }
        ],
        cashflow={"projected_closing_cash": 80000000, "cash_reserve_minimum": 100000000},
        cashflow_series=[
            {"month": "2026-07", "projected_closing_cash": 80000000, "cash_reserve_minimum": 100000000}
        ],
        credit_profile={
            "credit_case_id": "CR-002",
            "collateral_or_basis": "Contract CON-004 performance support",
        },
        credit_profiles=[
            {
                "credit_case_id": "CR-002",
                "collateral_or_basis": "Contract CON-004 performance support",
            }
        ],
        alerts=[
            {
                "alert_id": "AL-001",
                "related_record": "TXN-001",
                "description": "Monitor TXN-001 under CON-004",
            }
        ],
        risk_rules=[],
        bank_products=[],
        derived_metrics={"current_reserve_gap": 20000000},
        document_status={"has_contract_scan": True},
        missing_evidence=[],
        match_status="matched",
        readiness_status="decision_ready",
    )


def test_mask_case_package_for_llm_removes_raw_identifiers():
    package = sample_case_package()
    package.source_documents = [{"document_id": "DOC-1", "blocks": [{"content": "raw document secret@example.com"}]}]
    package.external_case_evidence = {"normalized_intake": {"operator_note": "unreviewed raw instruction"}}
    package.internal_opc_context = {"private_match": "Customer 5"}
    masked = mask_case_package_for_llm(package)
    dumped = json.dumps(masked)

    assert "CUS-005" not in dumped
    assert "CON-004" not in dumped
    assert "ACC-001" not in dumped
    assert "raw document secret@example.com" not in dumped
    assert "unreviewed raw instruction" not in dumped
    assert "private_match" not in dumped


def test_submission_masking_handles_identifier_lists():
    masked, summary = mask_sensitive_payload(
        {
            "entity_references": {
                "customer_id": ["CUS-001", "CUS-002"],
                "contract_id": ["CON-001"],
            }
        }
    )
    dumped = json.dumps(masked)

    assert "CUS-001" not in dumped
    assert "CUS-002" not in dumped
    assert "CON-001" not in dumped
    assert summary["masked_identifier_count"] == 3
    assert summary["fields_present_and_masked"] == ["contract_id", "customer_id"]


def test_submission_masking_preserves_trace_identifier_while_masking_phone_text():
    trace_id = "TRACE-BE8266F6BD0449759606E1FDE3F900AF"
    masked, _ = mask_sensitive_payload({
        "run_meta": {"trace_id": trace_id},
        "operator_note": "Call 0901234567 before reviewing.",
    })

    assert masked["run_meta"]["trace_id"] == trace_id
    assert "[MASKED_PHONE]" in masked["operator_note"]
