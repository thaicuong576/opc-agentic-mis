"""Canonical, evidence-bound business fact deltas for finals revisions."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from opc_mis.case_revisions import ChangeType, FactChange, RevisionCandidate, RevisionSource
from opc_mis.crisis_registry import SPECS_BY_FIELD, field_rules

_FIELD_RULES: dict[str, tuple[ChangeType, str]] = {
    field: (change_type, unit)  # type: ignore[dict-item]
    for field, (change_type, unit) in field_rules().items()
}

_INTERNAL_FIELD_RULES: dict[str, tuple[ChangeType, str]] = {
    field: (change_type, unit)  # type: ignore[dict-item]
    for field, (change_type, unit) in field_rules(include_internal=True).items()
    if field not in _FIELD_RULES
}

_NEUTRAL_DELTA_FACTS: dict[str, int] = {
    "deadline_change_days": 0,
    "cost_change_vnd": 0,
    "cost_change_percent": 0,
    "payment_delay_days": 0,
    "collateral_ratio_delta": 0,
}


def revision_field_rules() -> dict[str, tuple[ChangeType, str]]:
    """Return an immutable-by-copy catalog of Founder-changeable facts."""

    return dict(_FIELD_RULES)


def _number(value: Any, *, unit: str) -> int | float:
    if isinstance(value, bool):
        raise ValueError(f"{unit} cannot be a boolean.")
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        raw = str(value or "").strip().lower().replace("vnđ", "vnd")
        raw = raw.replace("đ", "").replace("vnd", "").replace(" ", "")
        multiplier = 1.0
        for marker, factor in (("tỷ", 1_000_000_000), ("ty", 1_000_000_000), ("triệu", 1_000_000), ("trieu", 1_000_000), ("nghìn", 1_000), ("nghin", 1_000)):
            if marker in raw:
                raw = raw.replace(marker, "")
                multiplier = factor
                break
        match = re.search(r"[-+]?\d[\d.,]*", raw)
        if not match:
            raise ValueError(f"{unit} must contain a numeric value.")
        token = match.group(0)
        if token.count(",") > 1 or token.count(".") > 1:
            token = token.replace(",", "").replace(".", "")
        elif "," in token and "." in token:
            token = token.replace(",", "") if token.rfind(",") < token.rfind(".") else token.replace(".", "").replace(",", ".")
        elif "," in token:
            left, right = token.split(",", 1)
            token = f"{left}.{right}" if len(right) <= 2 else f"{left}{right}"
        elif "." in token:
            left, right = token.split(".", 1)
            token = f"{left}.{right}" if len(right) <= 2 else f"{left}{right}"
        number = float(token) * multiplier
    if unit in {"days", "count"}:
        if not number.is_integer():
            raise ValueError(f"{unit} must be a whole number.")
        return int(number)
    return int(number) if number.is_integer() else number


def normalize_fact_value(value: Any, unit: str) -> Any:
    """Canonicalize Founder/API values before they become immutable facts."""

    if value is None:
        return None
    if unit in {"VND", "percent", "days", "count"}:
        return _number(value, unit=unit)
    if unit == "date":
        raw = str(value).strip()
        for parser in ("%Y-%m-%d", "%Y-%m", "%m/%Y", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(raw, parser).date()
                return parsed.isoformat()
            except ValueError:
                continue
        raise ValueError("date must use YYYY-MM-DD, YYYY-MM, MM/YYYY, or DD/MM/YYYY.")
    if unit in {"text", "version"}:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError(f"{unit} cannot be empty.")
        return normalized
    return value


def normalize_change(change: FactChange) -> FactChange:
    """Return a typed copy that can safely enter a revision snapshot."""

    rule = _FIELD_RULES.get(change.field) or _INTERNAL_FIELD_RULES.get(change.field)
    if rule is None:
        return change
    _, unit = rule
    return change.model_copy(
        update={
            "before": normalize_fact_value(change.before, unit),
            "after": normalize_fact_value(change.after, unit),
        }
    )


def facts_for_revision_input(current_facts: dict[str, Any]) -> dict[str, Any]:
    """Expose Team Pack delta controls without mutating the stored snapshot."""

    return {**_NEUTRAL_DELTA_FACTS, **current_facts}


def snapshot_from_confirmed_intake(
    intake: dict[str, Any],
    authorized_business_facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project only revision fields from confirmed, authorized inputs."""

    combined = {**intake, **(authorized_business_facts or {})}
    return {
        field: combined[field]
        for field in _FIELD_RULES
        if field in combined and combined[field] is not None
    }


def detect_revision_candidate(
    *,
    case_id: str,
    parent_revision_id: str,
    source: RevisionSource,
    before_facts: dict[str, Any],
    after_facts: dict[str, Any],
    evidence_map: dict[str, list[str]],
) -> RevisionCandidate:
    changes = []
    for field, after in after_facts.items():
        if field not in _FIELD_RULES or field not in before_facts:
            continue
        before = before_facts[field]
        if before == after:
            continue
        change_type, unit = _FIELD_RULES[field]
        changes.append(
            FactChange(
                change_type=change_type,
                field=field,
                before=before,
                after=after,
                unit=unit,
                source_refs=evidence_map.get(field, []),
            )
        )
    changes = validate_candidate(changes, before_facts)
    return RevisionCandidate(
        case_id=case_id,
        parent_revision_id=parent_revision_id,
        source=source,
        changes=changes,
    )


def validate_candidate(
    changes: list[FactChange],
    current_facts: dict[str, Any],
) -> list[FactChange]:
    if not changes:
        raise ValueError("A revision candidate requires at least one change.")
    seen = set()
    normalized_changes: list[FactChange] = []
    for raw_change in changes:
        change = normalize_change(raw_change)
        rule = _FIELD_RULES.get(change.field) or _INTERNAL_FIELD_RULES.get(
            change.field
        )
        if rule is None:
            raise ValueError(f"Unsupported revision fact field: {change.field}")
        expected_type, expected_unit = rule
        if change.change_type != expected_type:
            raise ValueError(
                f"{change.field} must use change type {expected_type}, not {change.change_type}."
            )
        if change.unit != expected_unit:
            raise ValueError(f"{change.field} must use unit {expected_unit}.")
        if change.field in seen:
            raise ValueError(f"Duplicate change field: {change.field}")
        seen.add(change.field)
        spec = SPECS_BY_FIELD.get(change.field)
        current_value = normalize_fact_value(
            facts_for_revision_input(current_facts).get(change.field),
            expected_unit,
        )
        if spec and spec.requires_baseline and current_value is None:
            raise ValueError(
                f"{change.field} needs a verified baseline before it can be changed."
            )
        if change.field in {"payment_percentage", "province_count", "quantity", "provinces", "orders"}:
            if current_value is None or float(current_value) <= 0:
                raise ValueError(
                    f"{change.field} needs a positive verified baseline before it can be changed."
                )
        if change.field == "cost_change_percent" and float(change.before) <= -100:
            raise ValueError("cost_change_percent baseline must be greater than -100%.")
        if current_value != change.before:
            raise ValueError(
                f"Before value for {change.field} does not match the current revision."
            )
        if current_value == change.after:
            raise ValueError(
                f"After value for {change.field} does not change the current revision."
            )
        normalized_changes.append(change)
    return normalized_changes


def apply_fact_changes(
    current_facts: dict[str, Any],
    changes: list[FactChange],
) -> dict[str, Any]:
    normalized_changes = validate_candidate(changes, current_facts)
    updated = dict(current_facts)
    for change in normalized_changes:
        updated[change.field] = change.after
    return updated
