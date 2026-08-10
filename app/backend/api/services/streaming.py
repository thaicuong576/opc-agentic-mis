"""Shared Server-Sent Event wire-format helpers."""

from __future__ import annotations

import json


def sse_message(
    event_name: str,
    payload: dict | str,
    *,
    event_id: int | None = None,
) -> str:
    """Serialize one event without changing the established SSE payload shape."""
    body = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    identifier = f"id: {event_id}\n" if event_id is not None else ""
    return f"{identifier}event: {event_name}\ndata: {body}\n\n"
