"""Provider adapter for operator-visible content and buffered tool calls.

Only the ordinary assistant ``content`` channel is observable. Provider
reasoning/scratchpad fields are deliberately ignored.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


_HIDDEN_CONTENT_TAGS = ("think", "analysis", "reasoning")


def _suffix_prefix_length(text: str, markers: tuple[str, ...]) -> int:
    lowered = text.lower()
    best = 0
    for marker in markers:
        for length in range(1, min(len(marker) - 1, len(text)) + 1):
            if lowered.endswith(marker[:length]):
                best = max(best, length)
    return best


class _PublicContentFilter:
    """Suppress provider scratchpad tags without breaking token streaming."""

    def __init__(self) -> None:
        self._pending = ""
        self._hidden_tag: str | None = None

    def feed(self, content: str) -> str:
        self._pending += content
        public: list[str] = []
        openings = tuple(f"<{tag}>" for tag in _HIDDEN_CONTENT_TAGS)

        while self._pending:
            lowered = self._pending.lower()
            if self._hidden_tag is not None:
                closing = f"</{self._hidden_tag}>"
                close_at = lowered.find(closing)
                if close_at >= 0:
                    self._pending = self._pending[close_at + len(closing) :]
                    self._hidden_tag = None
                    continue
                keep = _suffix_prefix_length(self._pending, (closing,))
                self._pending = self._pending[-keep:] if keep else ""
                break

            candidates = [
                (lowered.find(opening), tag, opening)
                for tag, opening in zip(_HIDDEN_CONTENT_TAGS, openings)
                if lowered.find(opening) >= 0
            ]
            if candidates:
                open_at, tag, opening = min(candidates, key=lambda item: item[0])
                public.append(self._pending[:open_at])
                self._pending = self._pending[open_at + len(opening) :]
                self._hidden_tag = tag
                continue

            keep = _suffix_prefix_length(self._pending, openings)
            if keep:
                public.append(self._pending[:-keep])
                self._pending = self._pending[-keep:]
                break
            public.append(self._pending)
            self._pending = ""

        return "".join(public)

    def finish(self) -> str:
        if self._hidden_tag is not None:
            self._pending = ""
            return ""
        remaining = self._pending
        self._pending = ""
        # An incomplete opening marker is safer to discard than expose.
        openings = tuple(f"<{tag}>" for tag in _HIDDEN_CONTENT_TAGS)
        if _suffix_prefix_length(remaining, openings) == len(remaining):
            return ""
        return remaining


def _public_content(content: str | None) -> str | None:
    if not isinstance(content, str):
        return None
    content_filter = _PublicContentFilter()
    public = content_filter.feed(content) + content_filter.finish()
    return public or None


def _merge_stream_identifier(existing: str, fragment: str) -> str:
    """Merge repeated/overlapping streamed ids without corrupting tool history."""
    if not fragment:
        return existing
    if not existing or fragment.startswith(existing):
        return fragment
    if existing.endswith(fragment):
        return existing
    overlap_limit = min(len(existing), len(fragment))
    for length in range(overlap_limit, 0, -1):
        if existing.endswith(fragment[:length]):
            return existing + fragment[length:]
    return existing + fragment


@dataclass(frozen=True)
class PublicToolFunction:
    name: str
    arguments: str


@dataclass(frozen=True)
class PublicToolCall:
    id: str
    function: PublicToolFunction
    type: str = "function"


@dataclass(frozen=True)
class PublicModelTurn:
    role: str
    content: str | None
    tool_calls: list[PublicToolCall]


def _complete_turn(response: Any) -> PublicModelTurn:
    message = response.choices[0].message
    calls = [
        PublicToolCall(
            id=str(getattr(call, "id", "") or ""),
            function=PublicToolFunction(
                name=str(getattr(call.function, "name", "") or ""),
                arguments=str(getattr(call.function, "arguments", "") or ""),
            ),
        )
        for call in (getattr(message, "tool_calls", None) or [])
    ]
    content = _public_content(getattr(message, "content", None))
    return PublicModelTurn(
        role=str(getattr(message, "role", "assistant") or "assistant"),
        content=content,
        tool_calls=calls,
    )


def stream_public_turn(
    client: Any,
    request_kwargs: dict[str, Any],
    *,
    on_public_delta: Callable[[str], None] | None = None,
) -> PublicModelTurn:
    """Stream public assistant content while buffering structured tool calls."""

    active_request = dict(request_kwargs)
    model = str(active_request.get("model") or "").lower()
    # GPT-5.6 Chat Completions rejects function tools when reasoning is active.
    # These turns are deliberately bounded by the harness to one offered tool,
    # so disabling model reasoning is both compatible and latency-efficient.
    if model.startswith("gpt-5.6") and active_request.get("tools"):
        active_request["reasoning_effort"] = "none"

    try:
        response = client.chat.completions.create(**active_request, stream=True)
    except (TypeError, NotImplementedError):
        response = client.chat.completions.create(**active_request)

    choices = getattr(response, "choices", None)
    if choices and getattr(choices[0], "message", None) is not None:
        return _complete_turn(response)

    content_parts: list[str] = []
    content_filter = _PublicContentFilter()
    tool_parts: dict[int, dict[str, str]] = {}
    for chunk in response:
        chunk_choices = getattr(chunk, "choices", None) or []
        if not chunk_choices:
            continue
        delta = getattr(chunk_choices[0], "delta", None)
        if delta is None:
            continue
        # Never inspect or forward reasoning_content, reasoning, or other
        # provider-specific scratchpad fields.
        content = getattr(delta, "content", None)
        if isinstance(content, str) and content:
            public_delta = content_filter.feed(content)
            if public_delta:
                content_parts.append(public_delta)
                if on_public_delta is not None:
                    on_public_delta(public_delta)
        for tool_delta in (getattr(delta, "tool_calls", None) or []):
            index = int(getattr(tool_delta, "index", 0) or 0)
            current = tool_parts.setdefault(
                index,
                {"id": "", "name": "", "arguments": ""},
            )
            call_id = getattr(tool_delta, "id", None)
            if call_id:
                current["id"] = _merge_stream_identifier(current["id"], str(call_id))
            function = getattr(tool_delta, "function", None)
            if function is None:
                continue
            name = getattr(function, "name", None)
            arguments = getattr(function, "arguments", None)
            if name:
                current["name"] = _merge_stream_identifier(current["name"], str(name))
            if arguments:
                current["arguments"] += str(arguments)

    final_public_delta = content_filter.finish()
    if final_public_delta:
        content_parts.append(final_public_delta)
        if on_public_delta is not None:
            on_public_delta(final_public_delta)

    return PublicModelTurn(
        role="assistant",
        content="".join(content_parts) or None,
        tool_calls=[
            PublicToolCall(
                id=parts["id"] or f"tool-{index}",
                function=PublicToolFunction(
                    name=parts["name"],
                    arguments=parts["arguments"],
                ),
            )
            for index, parts in sorted(tool_parts.items())
        ],
    )
