from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from backend.core.opc_mis.agents.public_stream import stream_public_turn
from opc_mis.agents.decision.live_loop import MiniMaxDecisionToolLoop
from opc_mis.agents.finance.live_loop import MiniMaxFinanceToolLoop
from opc_mis.agents.risk.live_loop import MiniMaxRiskToolLoop
from backend.core.opc_mis.runtime_events import RuntimeEventEmitter
from backend.core.opc_mis.terminal_events import (
    PublicReasoningMessage,
    public_model_work_update,
)


class RecordingStore:
    def __init__(self) -> None:
        self.appended: list[tuple[str, dict[str, Any]]] = []

    def events_for_run(self, _run_id: str) -> list[dict[str, Any]]:
        return []

    def append_event(self, run_id: str, event: dict[str, Any]) -> None:
        self.appended.append((run_id, event))


@pytest.mark.parametrize(
    "loop_class",
    [MiniMaxFinanceToolLoop, MiniMaxRiskToolLoop, MiniMaxDecisionToolLoop],
)
def test_content_only_assistant_history_omits_empty_tool_calls(loop_class) -> None:
    history = loop_class._history_message(
        SimpleNamespace(role="assistant", content="Public update", tool_calls=[])
    )

    assert history == {"role": "assistant", "content": "Public update"}


def test_observation_without_evidence_is_rejected() -> None:
    with pytest.raises(ValidationError, match="evidence_refs"):
        PublicReasoningMessage(
            message_id="MSG-FIN-0001",
            stage="finance",
            kind="observation",
            text="Cash collection occurs after implementation cost.",
            evidence_refs=[],
            confidence="medium",
        )


def test_restricted_provider_reasoning_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        PublicReasoningMessage.model_validate(
            {
                "message_id": "MSG-FIN-0002",
                "stage": "finance",
                "kind": "plan",
                "text": "I will verify the payment schedule.",
                "confidence": "medium",
                "reasoning_content": "private provider scratchpad",
            }
        )


def test_blank_public_model_content_is_skipped_instead_of_blocking_agent() -> None:
    assert (
        public_model_work_update(
            stage="finance",
            message_id="MSG-FIN-BLANK",
            text=" \n\t ",
            next_action="read_submission_evidence",
        )
        is None
    )


def test_transient_delta_reaches_live_sink_without_persistence() -> None:
    store = RecordingStore()
    live_events = []
    emitter = RuntimeEventEmitter(
        run_id="RUN-1",
        trace_id="TRACE-1",
        store=store,
        sink=live_events.append,
    )

    event = emitter.emit(
        "terminal_message_delta",
        stage="finance",
        status="running",
        summary="Đang đối chiếu ",
        message_id="MSG-FIN-0003",
        terminal_category="reasoning",
        terminal_delta="Đang đối chiếu ",
        transient=True,
    )

    assert event.transient is True
    assert event.terminal_delta == "Đang đối chiếu "
    assert live_events == [event]
    assert store.appended == []


def test_completed_terminal_message_is_persisted_for_replay() -> None:
    store = RecordingStore()
    emitter = RuntimeEventEmitter(run_id="RUN-1", trace_id="TRACE-1", store=store)

    event = emitter.emit(
        "terminal_message_completed",
        stage="finance",
        status="completed",
        summary="Khoản thu xảy ra sau chi phí triển khai.",
        message_id="MSG-FIN-0004",
        terminal_category="reasoning",
        terminal_kind="observation",
        terminal_text="Khoản thu xảy ra sau chi phí triển khai.",
        evidence_refs=["04_CONTRACTS:CON-001"],
        confidence="high",
    )

    assert event.transient is False
    assert store.appended[0][0] == "RUN-1"
    assert store.appended[0][1]["message_id"] == "MSG-FIN-0004"
    assert store.appended[0][1]["terminal_text"] == "Khoản thu xảy ra sau chi phí triển khai."


def test_public_stream_ignores_hidden_reasoning_and_buffers_tool_arguments() -> None:
    class StreamingCompletions:
        @staticmethod
        def create(**_kwargs):
            function_start = type("FunctionDelta", (), {"name": "read_team_pack", "arguments": '{"sheet":'})()
            # Some compatible providers repeat complete identifiers in a later
            # delta. The adapter must not duplicate them in assistant history.
            function_end = type("FunctionDelta", (), {"name": "read_team_pack", "arguments": '"09_CASHFLOW"}'})()
            tool_start = type(
                "ToolDelta",
                (),
                {"index": 0, "id": "call-1", "function": function_start},
            )()
            tool_end = type(
                "ToolDelta",
                (),
                {"index": 0, "id": "call-1", "function": function_end},
            )()
            return iter(
                [
                    type(
                        "Chunk",
                        (),
                        {
                            "choices": [
                                type(
                                    "Choice",
                                    (),
                                    {
                                        "delta": type(
                                            "Delta",
                                            (),
                                            {
                                                "content": "Đang đối chiếu ",
                                                "reasoning_content": "private scratchpad",
                                                "tool_calls": [tool_start],
                                            },
                                        )()
                                    },
                                )()
                            ]
                        },
                    )(),
                    type(
                        "Chunk",
                        (),
                        {
                            "choices": [
                                type(
                                    "Choice",
                                    (),
                                    {
                                        "delta": type(
                                            "Delta",
                                            (),
                                            {
                                                "content": "dòng tiền.",
                                                "reasoning_content": "must stay hidden",
                                                "tool_calls": [tool_end],
                                            },
                                        )()
                                    },
                                )()
                            ]
                        },
                    )(),
                ]
            )

    client = type(
        "Client",
        (),
        {
            "chat": type(
                "Chat",
                (),
                {"completions": StreamingCompletions()},
            )()
        },
    )()
    seen: list[str] = []

    turn = stream_public_turn(
        client,
        {"model": "MiniMax-M3", "messages": []},
        on_public_delta=seen.append,
    )

    assert seen == ["Đang đối chiếu ", "dòng tiền."]
    assert turn.content == "Đang đối chiếu dòng tiền."
    assert turn.tool_calls[0].function.name == "read_team_pack"
    assert turn.tool_calls[0].function.arguments == '{"sheet":"09_CASHFLOW"}'
    assert "private scratchpad" not in str(turn)


def test_non_streaming_provider_response_does_not_invent_deltas() -> None:
    message = type(
        "Message",
        (),
        {
            "role": "assistant",
            "content": "<think>private provider reasoning</think>Bounded update.",
            "tool_calls": [],
        },
    )()
    response = type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()
    client = type(
        "Client",
        (),
        {
            "chat": type(
                "Chat",
                (),
                {"completions": type("Completions", (), {"create": lambda self, **kwargs: response})()},
            )()
        },
    )()
    seen: list[str] = []

    turn = stream_public_turn(
        client,
        {"model": "MiniMax-M3", "messages": []},
        on_public_delta=seen.append,
    )

    assert turn.content == "Bounded update."
    assert seen == []


def test_gpt_5_6_bounded_tool_turn_disables_chat_reasoning() -> None:
    captured: dict = {}

    class CapturingCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return iter([])

    client = type(
        "Client",
        (),
        {"chat": type("Chat", (), {"completions": CapturingCompletions()})()},
    )()

    stream_public_turn(
        client,
        {
            "model": "gpt-5.6-terra",
            "messages": [],
            "tools": [{"type": "function", "function": {"name": "bounded_tool"}}],
        },
    )

    assert captured["reasoning_effort"] == "none"


def test_public_stream_suppresses_think_blocks_split_across_provider_chunks() -> None:
    def chunk(content: str):
        delta = type(
            "Delta",
            (),
            {"content": content, "reasoning_content": None, "tool_calls": []},
        )()
        choice = type("Choice", (), {"delta": delta})()
        return type("Chunk", (), {"choices": [choice]})()

    chunks = [
        chunk("<thi"),
        chunk("nk>The user wants cash exposure."),
        chunk(" This is private.</th"),
        chunk("ink>\n\nTôi đang kiểm kê hồ"),
        chunk(" sơ được cấp quyền."),
    ]
    completions = type(
        "Completions",
        (),
        {"create": lambda self, **_kwargs: iter(chunks)},
    )()
    client = type(
        "Client",
        (),
        {"chat": type("Chat", (), {"completions": completions})()},
    )()
    seen: list[str] = []

    turn = stream_public_turn(
        client,
        {"model": "MiniMax-M3", "messages": []},
        on_public_delta=seen.append,
    )

    assert "".join(seen) == "\n\nTôi đang kiểm kê hồ sơ được cấp quyền."
    assert turn.content == "\n\nTôi đang kiểm kê hồ sơ được cấp quyền."
    assert "The user wants" not in str(turn)
    assert "<think>" not in str(turn)
