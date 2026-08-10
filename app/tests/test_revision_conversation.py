from __future__ import annotations

import json
from types import SimpleNamespace

from opc_mis.persistence import SQLitePersistenceStore
from opc_mis.revision_conversation import DecisionRevisionInterpreter


def _response(tool_name: str, arguments: dict) -> SimpleNamespace:
    message = SimpleNamespace(
        role="assistant",
        content="Tôi đang đối chiếu yêu cầu với dữ kiện hiện tại.",
        tool_calls=[
            SimpleNamespace(
                id="call-1",
                function=SimpleNamespace(
                    name=tool_name,
                    arguments=json.dumps(arguments, ensure_ascii=False),
                ),
            )
        ],
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _Client:
    def __init__(self, response: SimpleNamespace) -> None:
        self.response = response
        self.kwargs = {}
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def test_decision_agent_interprets_natural_language_as_typed_before_after() -> None:
    client = _Client(
        _response(
            "propose_revision_changes",
            {
                "summary": "Founder muốn kéo dài thanh toán và mở rộng phạm vi.",
                "confirmation_question": "Xác nhận hai thay đổi này?",
                "changes": [
                    {"field": "payment_terms", "after": "Net 60"},
                    {"field": "province_count", "after": 20},
                    {"field": "estimated_cost", "after": 1_050_000_000},
                ],
            },
        )
    )

    result = DecisionRevisionInterpreter(
        client=client,
        model="MiniMax-M3",
    ).interpret(
        message="Đổi payment term thành Net 60, triển khai 20 tỉnh, chi phí 1,05 tỷ.",
        current_facts={
            "payment_terms": "Net 30",
            "province_count": 10,
            "estimated_cost": 900_000_000,
        },
        prior_messages=[],
    )

    assert result.status == "ready"
    assert len(result.changes) == 3
    assert result.changes[0].before == "Net 30"
    assert result.changes[0].after == "Net 60"
    assert result.impact_plan is not None
    assert result.impact_plan.stages_to_run == ["finance", "risk", "decision"]
    assert "Tôi đang đối chiếu" in result.public_narration


def test_decision_agent_asks_for_clarification_without_inventing_a_value() -> None:
    result = DecisionRevisionInterpreter(
        client=_Client(
            _response(
                "ask_revision_clarification",
                {
                    "question": "Founder muốn kéo dài thời hạn thanh toán thêm bao nhiêu ngày?",
                },
            )
        ),
        model="MiniMax-M3",
    ).interpret(
        message="Cho khách hàng trả chậm hơn.",
        current_facts={"payment_delay_days": 0},
        prior_messages=[],
    )

    assert result.status == "clarification_required"
    assert not result.changes
    assert "bao nhiêu ngày" in result.agent_message


def test_payment_month_move_becomes_a_day_delay_when_due_date_has_no_baseline() -> None:
    """The final-demo crisis prompt must not create a payment_due_date=None run."""

    result = DecisionRevisionInterpreter(
        client=_Client(
            _response(
                "propose_revision_changes",
                {
                    "summary": "Dời khoản thu từ tháng 08/2026 sang 10/2026.",
                    "confirmation_question": "Xác nhận cập nhật?",
                    # Defend against an otherwise plausible model selection.
                    "changes": [{"field": "payment_due_date", "after": "10/2026"}],
                },
            )
        ),
        model="test-model",
    ).interpret(
        message=(
            "Phần thanh toán dự kiến nhận trong tháng 08/2026 được dời "
            "sang tháng 10/2026, không thay đổi tổng giá trị hợp đồng."
        ),
        current_facts={"payment_delay_days": 0},
        prior_messages=[],
    )

    assert result.status == "ready"
    assert len(result.changes) == 1
    change = result.changes[0]
    assert change.change_type == "payment_change"
    assert change.field == "payment_delay_days"
    assert change.before == 0
    assert change.after == 61
    assert change.unit == "days"
    assert "FOUNDER-CONFIRMED:payment_scope:2026-08" in change.source_refs


def test_payment_delay_without_an_affected_payment_scope_requires_clarification() -> None:
    result = DecisionRevisionInterpreter(
        client=_Client(
            _response(
                "propose_revision_changes",
                {
                    "summary": "Dời hạn thanh toán thêm 18 ngày.",
                    "confirmation_question": "Xác nhận?",
                    "changes": [{"field": "payment_delay_days", "after": 18}],
                },
            )
        ),
        model="test-model",
    ).interpret(
        message="Dời payment due 18 ngày.",
        current_facts={"payment_delay_days": 0},
        prior_messages=[],
    )

    assert result.status == "clarification_required"
    assert not result.changes
    assert "khoản thu" in result.agent_message


def test_interpreter_blocks_a_field_without_the_required_verified_baseline() -> None:
    result = DecisionRevisionInterpreter(
        client=_Client(
            _response(
                "propose_revision_changes",
                {
                    "summary": "Cập nhật tỷ lệ thanh toán.",
                    "confirmation_question": "Xác nhận?",
                    "changes": [{"field": "payment_percentage", "after": "50%"}],
                },
            )
        ),
        model="test-model",
    ).interpret(
        message="Đổi tỷ lệ thanh toán thành 50%.",
        current_facts={"payment_delay_days": 0},
        prior_messages=[],
    )

    assert result.status == "clarification_required"
    assert not result.changes


def test_decision_agent_receives_only_bounded_current_report_summary() -> None:
    client = _Client(
        _response(
            "ask_revision_clarification",
            {"question": "Founder muốn thay đổi dữ kiện nào?"},
        )
    )
    DecisionRevisionInterpreter(client=client, model="MiniMax-M3").interpret(
        message="Tôi muốn điều chỉnh phương án.",
        current_facts={"payment_terms": "Net 30", "customer_secret": "hidden"},
        current_decision_summary={
            "recommendation": "accept_with_conditions",
            "headline": "Chấp nhận có điều kiện",
            "required_conditions": ["Xác nhận nguồn vốn."],
        },
        prior_messages=[],
    )

    prompt = json.loads(client.kwargs["messages"][-1]["content"])
    assert prompt["current_decision_summary"]["headline"] == "Chấp nhận có điều kiện"
    assert prompt["current_allowed_facts"]["payment_terms"] == "Net 30"
    assert "customer_secret" not in client.kwargs["messages"][-1]["content"]


def test_decision_agent_receives_persisted_case_memory_for_follow_up_turns() -> None:
    client = _Client(
        _response(
            "ask_revision_clarification",
            {"question": "Founder muốn áp dụng thay đổi cho khoản thu nào?"},
        )
    )
    DecisionRevisionInterpreter(client=client, model="test-model").interpret(
        message="Dời khoản đó thêm 10 ngày.",
        current_facts={"payment_delay_days": 0},
        prior_messages=[
            {"role": "founder", "content": "Khoản thu tháng 08/2026 dời sang tháng 10/2026."},
            {"role": "decision_agent", "content": "Tôi đã ghi nhận thay đổi lịch thu."},
        ],
        case_context={
            "business_request": {"case_title": "Rollout 20 tỉnh"},
            "active_revision": 2,
            "confirmed_change_history": [
                {"revision_number": 2, "confirmed_changes": [{"field": "payment_delay_days", "after": 61}]}
            ],
            "latest_decision": {"recommendation": "accept_with_conditions"},
        },
    )

    prompt = json.loads(client.kwargs["messages"][-1]["content"])
    assert prompt["case_context"]["business_request"]["case_title"] == "Rollout 20 tỉnh"
    assert prompt["case_context"]["active_revision"] == 2
    assert prompt["case_context"]["confirmed_change_history"][0]["confirmed_changes"][0]["after"] == 61


def test_interpreter_rejects_unknown_or_duplicate_fields() -> None:
    result = DecisionRevisionInterpreter(
        client=_Client(
            _response(
                "propose_revision_changes",
                {
                    "summary": "Thay đổi dữ kiện.",
                    "confirmation_question": "Xác nhận?",
                    "changes": [
                        {"field": "customer_secret_score", "after": 99},
                        {"field": "payment_terms", "after": "Net 60"},
                        {"field": "payment_terms", "after": "Net 90"},
                    ],
                },
            )
        ),
        model="MiniMax-M3",
    ).interpret(
        message="Thay dữ kiện.",
        current_facts={"payment_terms": "Net 30"},
        prior_messages=[],
    )

    assert result.status == "clarification_required"
    assert not result.changes
    assert "không hợp lệ" in result.agent_message.lower()


def test_conversation_messages_and_interpretation_survive_restart(tmp_path) -> None:
    path = tmp_path / "runtime.db"
    store = SQLitePersistenceStore(path)
    store.create_revision_conversation(
        {
            "conversation_id": "RCONV-001",
            "case_id": "CASE-001",
            "parent_revision_id": "REV-001",
            "run_id": "RUN-001",
            "status": "ready",
            "interpretation": {
                "status": "ready",
                "changes": [
                    {
                        "field": "payment_terms",
                        "before": "Net 30",
                        "after": "Net 60",
                    }
                ],
            },
            "created_by": "founder",
            "created_at": "2026-07-30T10:00:00+07:00",
            "updated_at": "2026-07-30T10:00:00+07:00",
        }
    )
    store.append_revision_conversation_message(
        {
            "conversation_id": "RCONV-001",
            "role": "founder",
            "content": "Đổi điều khoản thanh toán thành Net 60.",
            "payload": {},
            "created_at": "2026-07-30T10:00:01+07:00",
        }
    )
    store.append_revision_conversation_message(
        {
            "conversation_id": "RCONV-001",
            "role": "decision_agent",
            "content": "Xác nhận đổi Net 30 thành Net 60?",
            "payload": {"status": "ready"},
            "created_at": "2026-07-30T10:00:02+07:00",
        }
    )

    restarted = SQLitePersistenceStore(path)
    conversation = restarted.revision_conversation("CASE-001", "RCONV-001")

    assert conversation is not None
    assert conversation["interpretation"]["changes"][0]["after"] == "Net 60"
    assert [item["role"] for item in conversation["messages"]] == [
        "founder",
        "decision_agent",
    ]
