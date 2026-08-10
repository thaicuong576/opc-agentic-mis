from __future__ import annotations

import hashlib
import re
from typing import Any

from opc_mis.contracts import CasePackage

SENSITIVE_ID_PREFIXES = {
    "case_id": "case",
    "customer_id": "customer",
    "contract_id": "contract",
    "opportunity_id": "opportunity",
    "order_id": "order",
    "invoice_id": "invoice",
    "account_id": "account",
    "credit_case_id": "credit",
    "txn_id": "transaction",
}
SENSITIVE_TEXT_FIELDS = {
    "tax_code": "tax",
    "email": "email",
    "phone": "phone",
    "customer_name": "customer_name",
    "company_name": "company_name",
    "contact_information": "contact",
    # 02_OPC_PROFILE is controlled baseline evidence.  Its founder field is
    # still a personal identifier and must not cross the model boundary raw.
    "founder": "founder",
}
MASKING_POLICY_VERSION = "opc-mis-mask-v1"
RAW_FIELDS_EXCLUDED_FROM_LOG = [
    "api_key",
    "authorization",
    "raw_document_text",
    "document_bytes",
    "full_prompt",
]
AGENT_EXCLUDED_PACKAGE_FIELDS = {
    "source_documents",
    "external_case_evidence",
    "internal_opc_context",
    "api_governance_snapshot",
}
_SECRET_TEXT_RE = re.compile(r"\b(?:Bearer\s+)?(?:eyJ[a-zA-Z0-9_\-]{12,}|sk-[a-zA-Z0-9_\-]{12,})\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+84|0)\d{9,10}(?!\d)")
_IDENTIFIER_RE = re.compile(r"\b(?:CUS|COMP|CON|INV|ORD|TXN|ACC|OPP)-[A-Za-z0-9_\-]+\b", re.IGNORECASE)
_SYSTEM_TRACE_FIELDS = {"trace_id", "run_id", "span_id", "call_id"}


def sanitize_display_text(value: str) -> str:
    """Last-line defense for logs, audit metadata and externally rendered events."""
    result = _SECRET_TEXT_RE.sub("[SECRET]", value)
    result = _EMAIL_RE.sub("[MASKED_EMAIL]", result)
    result = _PHONE_RE.sub("[MASKED_PHONE]", result)
    return _IDENTIFIER_RE.sub("[MASKED_IDENTIFIER]", result)


def mask_identifier(value: str, prefix: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return normalized
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}_{digest}"


def _collect_identifier_map(value: Any, identifier_map: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            field_prefix = SENSITIVE_ID_PREFIXES.get(key) or SENSITIVE_TEXT_FIELDS.get(key)
            if field_prefix and isinstance(item, str) and item:
                identifier_map.setdefault(item, mask_identifier(item, field_prefix))
            if key in SENSITIVE_ID_PREFIXES and isinstance(item, list):
                for identifier in item:
                    if isinstance(identifier, str) and identifier:
                        identifier_map.setdefault(
                            identifier,
                            mask_identifier(identifier, SENSITIVE_ID_PREFIXES[key]),
                        )
            _collect_identifier_map(item, identifier_map)
        return

    if isinstance(value, list):
        for item in value:
            _collect_identifier_map(item, identifier_map)


def _replace_identifiers(text: str, identifier_map: dict[str, str]) -> str:
    masked_text = text
    for raw_value, masked_value in sorted(
        identifier_map.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        masked_text = masked_text.replace(raw_value, masked_value)
    return masked_text


def _mask_value(value: Any, identifier_map: dict[str, str], *, field_name: str | None = None) -> Any:
    if isinstance(value, dict):
        return {
            key: _mask_value(item, identifier_map, field_name=key)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_mask_value(item, identifier_map, field_name=field_name) for item in value]
    if isinstance(value, str):
        if field_name in _SYSTEM_TRACE_FIELDS:
            return value
        return sanitize_display_text(_replace_identifiers(value, identifier_map))
    return value


def mask_case_package_for_llm(case_package: CasePackage) -> dict[str, object]:
    # Agents must work from a structured, safe CasePackage.  Source documents,
    # internal matching context and the normalized-intake record can contain
    # document text or reviewer free text, so none of them cross this boundary.
    raw_payload = {
        key: value
        for key, value in case_package.model_dump().items()
        if key not in AGENT_EXCLUDED_PACKAGE_FIELDS
    }
    identifier_map: dict[str, str] = {}
    _collect_identifier_map(raw_payload, identifier_map)
    return _mask_value(raw_payload, identifier_map)


def mask_sensitive_payload(payload: Any) -> tuple[Any, dict[str, object]]:
    identifier_map: dict[str, str] = {}
    _collect_identifier_map(payload, identifier_map)
    masked_payload = _mask_value(payload, identifier_map)
    fields_present_and_masked = sorted(
        {
            key
            for key in SENSITIVE_ID_PREFIXES
            if _payload_contains_key(payload, key)
        }
    )
    return masked_payload, {
        "masking_policy_version": MASKING_POLICY_VERSION,
        "masked_fields": sorted(SENSITIVE_ID_PREFIXES),
        "fields_present_and_masked": fields_present_and_masked,
        "masked_identifier_count": len(identifier_map),
        "masking_method": "deterministic SHA-256 aliases preserving cross-event linkage",
        # Keep the submission artifact free of both raw payloads and the
        # sensitive technical field names themselves.  The policy remains
        # enforceable in code, while the export only needs this safe outcome.
        "raw_payload_exclusion_applied": True,
    }


def _payload_contains_key(value: Any, target_key: str) -> bool:
    if isinstance(value, dict):
        return target_key in value or any(
            _payload_contains_key(item, target_key) for item in value.values()
        )
    if isinstance(value, list):
        return any(_payload_contains_key(item, target_key) for item in value)
    return False
