from types import SimpleNamespace

from opc_mis.agents.finance.activity import FinanceActivityProjector
from opc_mis.agents.finance.events import FinanceAgentEvent
from opc_mis.contracts import EvidenceBlock, SourceLocation


def _ready_input():
    return SimpleNamespace(
        submission_blocks=[
            EvidenceBlock(
                evidence_id="submission:contract-schedule",
                document_id="01_contract_schedule.pdf",
                filename="Hợp đồng thương mại.pdf",
                content_type="text",
                content="private content",
                source_location=SourceLocation(line_start=1, line_end=1),
                sensitivity_class="confidential",
                masked_preview="private preview",
            ),
            EvidenceBlock(
                evidence_id="submission:invoice-status",
                document_id="03_invoice_status.csv",
                content_type="table",
                content="private content",
                source_location=SourceLocation(line_start=1, line_end=1),
                sensitivity_class="confidential",
                masked_preview="private preview",
            ),
        ],
        submission_evidence_ids=["submission:contract-schedule", "submission:invoice-status"],
        team_pack_evidence_refs=["09_CASHFLOW", "07_INVOICES"],
    )


def _find(events, activity_id):
    return next(event for event in events if event.activity_id == activity_id)


def test_projector_creates_pending_document_children_and_updates_read_in_place():
    projector = FinanceActivityProjector()
    initial = projector.start("finance-exposure-ready", _ready_input())

    assert _find(initial, "finance.input_validation").status == "completed"
    assert _find(initial, "finance.evidence_review").progress.current == 0
    assert _find(initial, "finance.evidence_review:01_contract_schedule.pdf").status == "started"
    assert _find(initial, "finance.evidence_review:01_contract_schedule.pdf").title == "Hợp đồng thương mại.pdf"

    projector.consume(FinanceAgentEvent(
        kind="tool_call",
        summary="Finance Agent requested read_submission_evidence.",
        payload_ref="read_submission_evidence",
        metadata={"tool_name": "read_submission_evidence"},
    ))
    projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="read_submission_evidence completed.",
        payload_ref="read_submission_evidence",
        metadata={
            "tool_name": "read_submission_evidence",
            "evidence_id": "submission:contract-schedule",
            "document_id": "01_contract_schedule.pdf",
            "source_type": "submitted_document",
        },
    ))

    snapshot = projector.snapshot()
    assert _find(snapshot, "finance.evidence_review").progress.current == 1
    assert _find(snapshot, "finance.evidence_review:01_contract_schedule.pdf").status == "completed"
    assert _find(snapshot, "finance.evidence_review:03_invoice_status.csv").status == "started"


def test_projector_groups_multiple_evidence_blocks_under_one_submitted_file():
    ready_input = _ready_input()
    ready_input.submission_blocks.append(EvidenceBlock(
        evidence_id="submission:contract-payment-terms",
        document_id="01_contract_schedule.pdf",
        content_type="text",
        content="private content",
        source_location=SourceLocation(line_start=2, line_end=2),
        sensitivity_class="confidential",
        masked_preview="private preview",
    ))
    projector = FinanceActivityProjector()
    initial = projector.start("finance-exposure-ready", ready_input)

    parent = _find(initial, "finance.evidence_review")
    child = _find(initial, "finance.evidence_review:01_contract_schedule.pdf")
    assert parent.progress.model_dump() == {"current": 0, "total": 2}
    assert child.evidence_refs == [
        "submission:contract-schedule",
        "submission:contract-payment-terms",
    ]

    projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="read_submission_evidence completed.",
        payload_ref="read_submission_evidence",
        metadata={"tool_name": "read_submission_evidence", "evidence_id": "submission:contract-schedule"},
    ))
    partial = projector.snapshot()
    assert _find(partial, "finance.evidence_review").progress.current == 0
    assert _find(partial, "finance.evidence_review:01_contract_schedule.pdf").status == "running"

    projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="read_submission_evidence completed.",
        payload_ref="read_submission_evidence",
        metadata={"tool_name": "read_submission_evidence", "evidence_id": "submission:contract-payment-terms"},
    ))
    completed = projector.snapshot()
    assert _find(completed, "finance.evidence_review").progress.current == 1
    assert _find(completed, "finance.evidence_review:01_contract_schedule.pdf").status == "completed"


def test_projector_hides_provider_batch_guardrail_noise():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())

    updates = projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="Only one tool call is permitted per Finance Agent turn.",
        payload_ref="run_project_cashflow",
        metadata={"tool_name": "run_project_cashflow"},
    ))

    assert updates == []


def test_projector_creates_retrieved_team_pack_children_and_calculation_result():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())

    updates = projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="retrieve_finance_team_pack_context completed.",
        payload_ref="retrieve_finance_team_pack_context",
        metadata={"tool_name": "retrieve_finance_team_pack_context", "team_pack_refs": ["09_CASHFLOW", "07_INVOICES"]},
    ))
    calculation = projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="run_project_cashflow completed.",
        payload_ref="run_project_cashflow",
        metadata={
            "tool_name": "run_project_cashflow",
            "peak_funding_gap": 710000000,
            "worst_month": "2026-08",
            "calculation_status": "provisional",
            "scenario_count": 2,
            "minimum_peak_funding_gap": 705000000,
            "maximum_peak_funding_gap": 710000000,
        },
    ))

    assert [event.evidence_refs for event in updates if event.parent_activity_id == "finance.team_pack_context"] == [["09_CASHFLOW"], ["07_INVOICES"]]
    activity = _find(calculation, "finance.cashflow_calculation")
    assert activity.summary == "Đã kiểm tra 2 cách tính dòng tiền; kết quả hiện là tạm tính."
    assert activity.result == {
        "peak_funding_gap": 710000000,
        "worst_month": "2026-08",
        "calculation_status": "provisional",
        "scenario_count": 2,
        "minimum_peak_funding_gap": 705000000,
        "maximum_peak_funding_gap": 710000000,
    }


def test_projector_groups_team_pack_records_by_sheet():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())

    updates = projector.consume(FinanceAgentEvent(
        kind="tool_result",
        summary="retrieve_finance_team_pack_context completed.",
        payload_ref="retrieve_finance_team_pack_context",
        metadata={
            "tool_name": "retrieve_finance_team_pack_context",
            "team_pack_refs": ["06_ORDERS:ORD-001", "06_ORDERS:ORD-002", "09_CASHFLOW"],
        },
    ))

    children = [event for event in updates if event.parent_activity_id == "finance.team_pack_context"]
    assert [event.title for event in children] == ["06_ORDERS", "09_CASHFLOW"]
    assert children[0].evidence_refs == ["06_ORDERS:ORD-001", "06_ORDERS:ORD-002"]


def test_projector_blocks_current_activity_without_claiming_handoff():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())
    projector.consume(FinanceAgentEvent(
        kind="tool_call",
        summary="Finance Agent requested run_project_cashflow.",
        payload_ref="run_project_cashflow",
        metadata={"tool_name": "run_project_cashflow"},
    ))
    updates = projector.consume(FinanceAgentEvent(
        kind="blocked",
        summary="Missing critical financial driver: payment_schedule",
        payload_ref="run_project_cashflow",
    ))

    assert _find(updates, "finance.cashflow_calculation").status == "blocked"
    assert all(event.activity_id != "finance.handoff" for event in projector.snapshot())


def test_projector_explains_when_it_is_waiting_for_the_next_model_turn():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())

    updates = projector.consume(FinanceAgentEvent(
        kind="fact",
        summary="Finance Agent is waiting for the next bounded model turn.",
        payload_ref="awaiting_model_turn",
        metadata={"next_tool": "read_submission_evidence"},
    ))

    parent = _find(updates, "finance.evidence_review")
    assert parent.status == "running"
    assert parent.summary == "Đang chờ Finance Agent chọn evidence tiếp theo."


def test_projector_completes_assessment_from_validated_deterministic_artifact():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())

    updates = projector.consume(FinanceAgentEvent(
        kind="artifact",
        summary="Validated deterministic Finance Assessment created.",
        payload_ref="finance-exposure-ready:finance:v1",
        metadata={"artifact_id": "finance-exposure-ready:finance:v1", "artifact_type": "finance_assessment"},
    ))

    assessment = _find(updates, "finance.assessment")
    assert assessment.status == "completed"
    assert assessment.result == {"artifact_id": "finance-exposure-ready:finance:v1"}


def test_projector_describes_unscored_finance_rules_without_showing_none_over_five():
    projector = FinanceActivityProjector()
    projector.start("finance-exposure-ready", _ready_input())

    updates = projector.consume(FinanceAgentEvent(
        kind="artifact",
        summary="Validated deterministic Finance Assessment created.",
        payload_ref="finance-exposure-ready:finance:v1",
        metadata={
            "artifact_id": "finance-exposure-ready:finance:v1",
            "artifact_type": "finance_assessment",
            "rule_scores": [
                {"rule_id": "RR-002", "score": None},
                {"rule_id": "RR-003", "score": 4},
                {"rule_id": "RR-005", "score": None},
            ],
        },
    ))

    summary = _find(updates, "finance.assessment").summary
    assert "RR-002 chưa chấm" in summary
    assert "RR-003 4/5" in summary
    assert "RR-005 chưa chấm" in summary
    assert "None/5" not in summary
