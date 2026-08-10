"""Terminal rendering for the semantic Finance activity stream."""
from __future__ import annotations

from collections import defaultdict

from opc_mis.agents.finance.activity import FinanceActivityEvent


_PHASE_ORDER = {"intake": 0, "evidence": 1, "team_pack": 2, "calculation": 3, "assessment": 4, "handoff": 5}
_ICONS = {"completed": "✓", "running": "→", "started": "○", "blocked": "✕"}


def _parent_line(event: FinanceActivityEvent) -> str:
    icon = "●" if event.status == "running" else _ICONS[event.status]
    if event.progress is not None:
        return f"{icon} {event.title}             {event.progress.current} / {event.progress.total} tài liệu"
    return f"{icon} {event.title}"


def render_activity_snapshot(events: list[FinanceActivityEvent]) -> str:
    """Render a compact, stable business view without technical tool details."""
    # The stream contains state updates, not an append-only list of distinct
    # steps. A terminal snapshot keeps only the latest state per activity.
    latest_by_id = {event.activity_id: event for event in events}
    children: dict[str, list[FinanceActivityEvent]] = defaultdict(list)
    parents: list[FinanceActivityEvent] = []
    for event in latest_by_id.values():
        if event.parent_activity_id:
            children[event.parent_activity_id].append(event)
        else:
            parents.append(event)
    parents.sort(key=lambda event: _PHASE_ORDER[event.phase])
    lines = ["Finance Agent · Cash exposure assessment", ""]
    for parent in parents:
        lines.append(_parent_line(parent))
        for child in children[parent.activity_id]:
            lines.append(f"  {_ICONS[child.status]} {child.title}")
        if parent.status == "running":
            lines.append(f"  … {parent.summary}")
        elif parent.status == "blocked":
            lines.append(f"  {parent.summary}")
        elif parent.result:
            if "peak_funding_gap" in parent.result:
                lines.append(f"  Peak funding gap: {parent.result['peak_funding_gap']} · {parent.result.get('worst_month') or 'n/a'}")
            elif "artifact_id" in parent.result:
                lines.append(f"  Artifact: {parent.result['artifact_id']}")
    return "\n".join(lines)
