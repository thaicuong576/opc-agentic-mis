import pytest
from pydantic import ValidationError

from opc_mis.contracts import CaseIntake


def base_payload():
    return {
        "case_id": "CASE-001",
        "request_type": "contract_acceptance_review",
        "requested_action": "decide_accept_or_conditional_accept",
        "customer_id": "CUS-005",
        "submission_channel": "internal_dashboard",
    }


def test_requires_business_scope_when_no_internal_identifier_exists():
    with pytest.raises(ValidationError):
        CaseIntake(**base_payload())


def test_accepts_contract_path():
    payload = base_payload()
    payload["contract_id"] = "CON-004"

    intake = CaseIntake(**payload)

    assert intake.contract_id == "CON-004"


def test_accepts_opportunity_path():
    payload = base_payload()
    payload["opportunity_id"] = "OPP-021"

    intake = CaseIntake(**payload)

    assert intake.opportunity_id == "OPP-021"


def test_accepts_natural_customer_and_opportunity_scope_before_matching():
    payload = base_payload()
    payload["customer_id"] = None
    payload["customer_name"] = "Customer 5"
    payload["opportunity_description"] = "New operating support opportunity"

    intake = CaseIntake(**payload)

    assert intake.customer_id is None
    assert intake.customer_name == "Customer 5"
