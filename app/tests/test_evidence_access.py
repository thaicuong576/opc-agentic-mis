import pytest

from opc_mis.contracts import CasePackage
from opc_mis.evidence_access import EvidenceAccessError, read_evidence


def package():
    return CasePackage(
        case_meta={"case_id": "CASE-EVIDENCE"},
        missing_evidence=[],
        match_status="matched",
        readiness_status="decision_ready",
        masked_fields=["customer_id"],
        source_documents=[
            {
                "document_id": "DOC-001",
                "filename": "contract.txt",
                "blocks": [
                    {
                        "evidence_id": "EVD-001",
                        "content": "Customer CUS-005",
                        "masked_preview": "Customer [MASKED_INTERNAL_ID]",
                        "source_location": {"line_start": 1, "line_end": 1},
                    }
                ],
            }
        ],
    )


def test_read_evidence_returns_only_masked_case_scoped_content():
    result = read_evidence(package(), "EVD-001", "customer_identity")

    assert result["content"] == "Customer [MASKED_INTERNAL_ID]"
    assert "CUS-005" not in result["content"]
    assert "storage_path" not in result


def test_read_evidence_rejects_out_of_scope_reference():
    with pytest.raises(EvidenceAccessError):
        read_evidence(package(), "EVD-OTHER", "customer_identity")
