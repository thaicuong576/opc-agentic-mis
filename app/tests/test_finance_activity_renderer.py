from opc_mis.agents.finance.activity import ActivityProgress, FinanceActivityEvent
from opc_mis.agents.finance.activity_renderer import render_activity_snapshot


def test_renderer_groups_document_children_under_evidence_parent():
    output = render_activity_snapshot([
        FinanceActivityEvent(
            activity_id="finance.evidence_review",
            phase="evidence",
            status="running",
            title="Đọc hồ sơ doanh nghiệp",
            summary="Đã đọc 1/2 tài liệu bắt buộc.",
            progress=ActivityProgress(current=1, total=2),
        ),
        FinanceActivityEvent(
            activity_id="finance.evidence_review:contract",
            parent_activity_id="finance.evidence_review",
            phase="evidence",
            status="completed",
            title="Contract Schedule.pdf",
            summary="Đã đọc.",
        ),
        FinanceActivityEvent(
            activity_id="finance.evidence_review:invoice",
            parent_activity_id="finance.evidence_review",
            phase="evidence",
            status="running",
            title="Invoice Status.csv",
            summary="Đang đọc.",
        ),
    ])

    assert "● Đọc hồ sơ doanh nghiệp             1 / 2 tài liệu" in output
    assert "  ✓ Contract Schedule.pdf" in output
    assert "  → Invoice Status.csv" in output
    assert "read_submission_evidence" not in output


def test_renderer_shows_safe_blocked_activity():
    output = render_activity_snapshot([
        FinanceActivityEvent(
            activity_id="finance.cashflow_calculation",
            phase="calculation",
            status="blocked",
            title="Mô phỏng dòng tiền",
            summary="Missing critical financial driver: payment_schedule",
        ),
    ])

    assert "✕ Mô phỏng dòng tiền" in output
    assert "Missing critical financial driver: payment_schedule" in output


def test_renderer_keeps_only_latest_state_per_activity_id():
    output = render_activity_snapshot([
        FinanceActivityEvent(activity_id="finance.evidence_review", phase="evidence", status="running", title="Dossier", summary="Reading."),
        FinanceActivityEvent(activity_id="finance.evidence_review:contract", parent_activity_id="finance.evidence_review", phase="evidence", status="running", title="Contract Schedule.pdf", summary="Reading."),
        FinanceActivityEvent(activity_id="finance.evidence_review:contract", parent_activity_id="finance.evidence_review", phase="evidence", status="completed", title="Contract Schedule.pdf", summary="Read."),
    ])

    assert output.count("Contract Schedule.pdf") == 1
