from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ALLOWED_FIELDS = {
    "transaction_risk_score",
    "closing_cash",
    "cash_reserve_minimum",
    "gross_margin",
    "document_sent_to_partner",
    "requested_amount",
    "confidence_score",
    "delivery_delay_days",
}
ALLOWED_OPERATORS = {">", ">=", "<", "<=", "=", "!="}
ALLOWED_OWNERS = {
    "Data & Finance Agent",
    "Risk & Compliance Agent",
    "Decision & Partner Agent",
    "System Governance Gate",
}
ALLOWED_SEVERITIES = {"Low", "Medium", "High", "Critical"}
OWNER_MAPPING = {
    "Finance Agent": "Data & Finance Agent",
    "Risk & Compliance Agent": "Risk & Compliance Agent",
    "Document Agent": "Risk & Compliance Agent",
    "CEO/Planner Agent": "Data & Finance Agent",
    "Decision Agent": "Decision & Partner Agent",
    "Operations Agent": "Risk & Compliance Agent",
}
TRIGGER_RE = re.compile(
    r"^\s*([a-z_][a-z0-9_]*)\s*(>=|<=|!=|=|>|<)\s*(.+?)\s*$",
    flags=re.IGNORECASE,
)


class GovernanceConfigurationError(ValueError):
    pass


class GovernanceVersionConflict(GovernanceConfigurationError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _clean_json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _clean_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json_value(item) for item in value]
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        _clean_json_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def rules_sha256(rules: list[dict[str, Any]]) -> str:
    return canonical_sha256(rules)


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _literal(value: str) -> tuple[str, Any]:
    normalized = value.strip()
    lowered = normalized.lower()
    if lowered == "true":
        return "literal", True
    if lowered == "false":
        return "literal", False
    if re.fullmatch(r"-?\d+", normalized):
        return "literal", int(normalized)
    if re.fullmatch(r"-?(?:\d+\.\d*|\d*\.\d+)", normalized):
        return "literal", float(normalized)
    if (
        len(normalized) >= 2
        and normalized[0] == normalized[-1]
        and normalized[0] in {"'", '"'}
    ):
        return "literal", normalized[1:-1]
    if normalized in ALLOWED_FIELDS:
        return "field", normalized
    raise GovernanceConfigurationError(f"Unsupported right operand: {normalized}")


def parse_trigger_condition(expression: str) -> dict[str, Any]:
    match = TRIGGER_RE.fullmatch(str(expression or ""))
    if not match:
        raise GovernanceConfigurationError("Trigger condition must contain one allowed comparison.")
    left_operand, operator, right_raw = match.groups()
    left_operand = left_operand.lower()
    if left_operand not in ALLOWED_FIELDS:
        raise GovernanceConfigurationError(f"Unsupported left operand: {left_operand}")
    if operator not in ALLOWED_OPERATORS:
        raise GovernanceConfigurationError(f"Unsupported operator: {operator}")
    right_operand_type, right_operand = _literal(right_raw)
    return {
        "left_operand": left_operand,
        "operator": operator,
        "right_operand_type": right_operand_type,
        "right_operand": right_operand,
    }


def normalize_rule(source: dict[str, Any]) -> dict[str, Any]:
    source_condition = str(source.get("source_trigger_condition") or source.get("trigger_condition") or "")
    if source.get("left_operand"):
        left_operand = str(source["left_operand"])
        operator = str(source.get("operator") or "")
        right_type = str(source.get("right_operand_type") or "literal")
        right_operand = source.get("right_operand")
        if left_operand not in ALLOWED_FIELDS:
            raise GovernanceConfigurationError(f"Unsupported left operand: {left_operand}")
        if operator not in ALLOWED_OPERATORS:
            raise GovernanceConfigurationError(f"Unsupported operator: {operator}")
        if right_type not in {"literal", "field"}:
            raise GovernanceConfigurationError(f"Unsupported right operand type: {right_type}")
        if right_type == "field" and right_operand not in ALLOWED_FIELDS:
            raise GovernanceConfigurationError(f"Unsupported right operand: {right_operand}")
        parsed = {
            "left_operand": left_operand,
            "operator": operator,
            "right_operand_type": right_type,
            "right_operand": right_operand,
        }
    else:
        parsed = parse_trigger_condition(source_condition)
    severity = str(source.get("severity") or "Medium").title()
    if severity not in ALLOWED_SEVERITIES:
        raise GovernanceConfigurationError(f"Unsupported severity: {severity}")
    source_owner = str(source.get("source_owner_agent") or source.get("owner_agent") or "")
    owner = OWNER_MAPPING.get(source_owner, source_owner)
    if owner not in ALLOWED_OWNERS:
        raise GovernanceConfigurationError(f"Unsupported owner agent: {source_owner}")
    return {
        "rule_id": str(source.get("rule_id") or "").strip(),
        "risk_type": str(source.get("risk_type") or "").strip(),
        **parsed,
        "severity": severity,
        "required_action": str(source.get("required_action") or "").strip(),
        "owner_agent": owner,
        "enabled": bool(source.get("enabled", True)),
        "source_trigger_condition": source_condition,
        "source_owner_agent": source_owner,
    }


def normalize_rules(sources: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    rules: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, source in enumerate(sources):
        try:
            rule = normalize_rule(_clean_json_value(source))
            if not rule["rule_id"] or rule["rule_id"] in seen:
                raise GovernanceConfigurationError("rule_id is missing or duplicated")
            seen.add(rule["rule_id"])
            rules.append(rule)
        except (GovernanceConfigurationError, TypeError, ValueError) as error:
            errors.append({
                "rule_id": str(source.get("rule_id") or f"row_{index + 1}"),
                "message": str(error),
            })
    return rules, errors


def validate_rules(sources: list[dict[str, Any]]) -> dict[str, Any]:
    rules, errors = normalize_rules(sources)
    enabled_ids = {str(item.get("rule_id")) for item in sources if item.get("enabled", True)}
    invalid_enabled = [item for item in errors if item["rule_id"] in enabled_ids]
    return {
        "valid": not invalid_enabled and len(rules) == len(sources),
        "rules": rules,
        "errors": errors,
        "rules_sha256": rules_sha256(rules) if not errors else "",
    }


def evaluate_rule(rule: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    left = values.get(rule["left_operand"])
    right = (
        values.get(rule["right_operand"])
        if rule.get("right_operand_type") == "field"
        else rule.get("right_operand")
    )
    if left is None or right is None:
        missing = rule["left_operand"] if left is None else str(rule.get("right_operand"))
        return {
            "rule_id": rule.get("rule_id"),
            "status": "not_evaluable",
            "passed": False,
            "hit": False,
            "reason": f"Missing evidenced value for {missing}.",
        }
    operators = {
        ">": lambda a, b: a > b,
        ">=": lambda a, b: a >= b,
        "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b,
        "=": lambda a, b: a == b,
        "!=": lambda a, b: a != b,
    }
    try:
        hit = bool(operators[rule["operator"]](left, right))
    except (TypeError, ValueError) as error:
        return {
            "rule_id": rule.get("rule_id"),
            "status": "not_evaluable",
            "passed": False,
            "hit": False,
            "reason": f"Values are not comparable: {error}.",
        }
    return {
        "rule_id": rule.get("rule_id"),
        "status": "hit" if hit else "passed",
        "passed": not hit,
        "hit": hit,
        "left_value": left,
        "right_value": right,
        "severity": rule.get("severity"),
        "required_action": rule.get("required_action"),
    }


def major_financial_threshold(rules: list[dict[str, Any]]) -> float:
    for rule in rules:
        if rule.get("rule_id") != "RR-005" or not rule.get("enabled", True):
            continue
        if (
            rule.get("left_operand") != "requested_amount"
            or rule.get("right_operand_type") != "literal"
            or rule.get("operator") not in {">", ">="}
            or not isinstance(rule.get("right_operand"), (int, float))
        ):
            raise GovernanceConfigurationError("RR-005 is not a supported financial threshold rule.")
        return float(rule["right_operand"])
    raise GovernanceConfigurationError("Enabled RR-005 is required for the financial approval gate.")


def seed_rule_set_record(
    rules: list[dict[str, Any]],
    *,
    workbook_sha256: str,
    actor: str = "system",
) -> dict[str, Any]:
    created_at = now_iso()
    return {
        "id": f"GRS-{uuid.uuid4().hex[:12].upper()}",
        "version": 1,
        "status": "active",
        "rules_payload": rules,
        "source_workbook_sha256": workbook_sha256,
        "rules_sha256": rules_sha256(rules),
        "created_by": actor,
        "created_at": created_at,
        "published_by": actor,
        "published_at": created_at,
        "change_note": "Seed from Team Pack 13_RISK_RULES",
    }


def normalized_partner_catalog(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_clean_json_value(product) for product in products]


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _max_number(values: list[Any]) -> float | None:
    numbers = [number for value in values if (number := _number(value)) is not None]
    return max(numbers) if numbers else None


def governance_field_values(
    case_package,
    finance_output=None,
    risk_output=None,
    decision_output=None,
) -> dict[str, Any]:
    cashflow = case_package.cashflow or {}
    transactions = case_package.bank_txn or []
    orders = case_package.orders or []
    credit_profiles = case_package.credit_profiles or ([] if case_package.credit_profile is None else [case_package.credit_profile])
    # RR-006 is owned by Decision & Partner Agent.  A Risk confidence label is
    # not a substitute for the final recommendation confidence, so keep the
    # rule not-evaluable until a Decision output exists.
    confidence = getattr(decision_output, "confidence", None)
    confidence_score = {"high": 0.9, "medium": 0.7, "low": 0.5}.get(str(confidence or "").lower())
    gross_margin = _number(case_package.derived_metrics.get("gross_margin"))
    if gross_margin is None and finance_output is not None:
        for metric in getattr(finance_output, "key_metrics", []) or []:
            if str(metric.get("metric") or metric.get("name") or "").lower() == "gross_margin":
                gross_margin = _number(metric.get("value"))
                break
    requested_amount = _max_number([
        getattr(finance_output, "funding_need", None),
        *[profile.get("requested_amount") for profile in credit_profiles],
    ])
    return {
        "transaction_risk_score": _max_number([
            item.get("transaction_risk_score", item.get("risk_score")) for item in transactions
        ]),
        "closing_cash": _number(cashflow.get("projected_closing_cash", cashflow.get("closing_cash"))),
        "cash_reserve_minimum": _number(cashflow.get("cash_reserve_minimum")),
        "gross_margin": gross_margin,
        "document_sent_to_partner": case_package.case_meta.get("document_sent_to_partner"),
        "requested_amount": requested_amount,
        "confidence_score": confidence_score,
        "delivery_delay_days": _max_number([
            item.get("delivery_delay_days", item.get("delay_days")) for item in orders
        ]),
    }


def evaluate_governance_rules(
    rules: list[dict[str, Any]],
    case_package,
    finance_output=None,
    risk_output=None,
    decision_output=None,
) -> list[dict[str, Any]]:
    values = governance_field_values(case_package, finance_output, risk_output, decision_output)
    evaluations: list[dict[str, Any]] = []
    for source in rules:
        if not source.get("enabled", True):
            continue
        try:
            rule = source if source.get("left_operand") else normalize_rule(source)
            evaluations.append(evaluate_rule(rule, values))
        except (GovernanceConfigurationError, TypeError, ValueError) as error:
            evaluations.append({
                "rule_id": source.get("rule_id"),
                "status": "not_evaluable",
                "passed": False,
                "hit": False,
                "reason": f"Invalid rule snapshot: {error}",
            })
    return evaluations
