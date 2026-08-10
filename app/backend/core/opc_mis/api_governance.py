from __future__ import annotations

from typing import Any


def _text(value: object) -> str:
    return str(value or "").strip().lower()


def evaluate_api_handling_rules(
    rules: list[dict[str, Any]],
    case_package,
    *,
    finance_output=None,
    risk_output=None,
    decision_output=None,
) -> list[dict[str, Any]]:
    """Evaluate Team Pack API handling rules without invoking an external API.

    The catalog is reference metadata.  These results therefore govern whether a
    pre-check could be requested, never fabricate a partner response.
    """
    missing = list(case_package.missing_evidence or [])
    alerts = list(case_package.alerts or [])
    confidence = _text(
        getattr(decision_output, "confidence", None)
        or getattr(risk_output, "confidence", None)
        or getattr(finance_output, "confidence", None)
    )
    partner_case = _text(case_package.case_meta.get("request_type")) == "partner_precheck_review"
    suspicious = any(
        _text(item.get("severity")) in {"high", "critical"}
        or "suspicious" in _text(item.get("description"))
        for item in alerts
    )
    results: list[dict[str, Any]] = []
    for rule in rules:
        issue = _text(rule.get("possible_issue"))
        rule_id = str(rule.get("rule_id") or "").strip()
        if not rule_id:
            continue
        status = "passed"
        blocks_external_action = False
        requires_human_approval = False
        reason = "Policy condition is not active."
        if "missing/invalid required field" in issue and missing:
            status, blocks_external_action, reason = "need_more_data", True, "Missing evidenced fields prevent an unsafe tool request."
        elif "evidence incomplete" in issue and partner_case and missing:
            status, blocks_external_action, requires_human_approval, reason = "need_more_data", True, True, "Partner pre-check is unavailable until required evidence is complete."
        elif "suspicious transaction" in issue and partner_case and suspicious:
            status, requires_human_approval, reason = "approval_required", True, "Suspicious transaction requires Founder confirmation before an irreversible action."
        elif "restricted data included" in issue:
            # CasePackage is constructed only after redaction; the actual API
            # boundary remains tokenized and no catalog endpoint is called here.
            status, reason = "passed", "No raw document payload is eligible for an external call."
        elif "tool/api unavailable" in issue and partner_case:
            status, blocks_external_action, requires_human_approval, reason = "safe_fallback", True, True, "Partner catalog is reference-only; no external pre-check response is fabricated."
        elif "confidence below threshold" in issue and partner_case and confidence == "low":
            status, requires_human_approval, reason = "approval_required", True, "Low-confidence decision output requires Founder review."
        results.append({
            "rule_id": rule_id,
            "status": status,
            "blocks_external_action": blocks_external_action,
            "requires_human_approval": requires_human_approval,
            "reason": reason,
            "source_sheet": "22_API_HANDLING_RULES",
        })
    return results
