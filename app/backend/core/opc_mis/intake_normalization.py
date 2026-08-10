from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from opc_mis.contracts import (
    CaseDocument,
    IntakeDraftPayload,
    NormalizationModelOutput,
    NormalizedIntakeDraft,
    RawCaseSubmission,
    SafeBusinessContext,
    SafeIntakePayload,
)
from opc_mis.document_extraction import document_sha256, extract_document_blocks
from opc_mis.llm_provider import build_client, load_provider_config, request_structured_output
from opc_mis.model_routing import select_model_route
from opc_mis.security_review import build_safe_business_context, confidential_value_mapping_key

NORMALIZATION_POLICY = """
You normalize an approved SafeIntakePayload into an intake draft. Return only
JSON matching the schema. Never invent identifiers, financial values, or
evidence references that are absent from the approved payload.
Use null for internal identifiers unless an approved structured fact explicitly
contains that identifier. Evidence map values must contain evidence_id values,
never only a filename. Extract natural customer identity and opportunity scope;
entity matching happens later. List every required field that cannot be
established in missing_fields. The output is a draft for human confirmation,
never a final approved intake. For every conflicting_fields item, return field,
values, evidence_ids, note, conflict_type, requires_resolution,
recommended_value, and recommendation. Use conflict_type=true_conflict only
when sources assert incompatible values for the same business meaning. Use
semantic_scope or compatible_context when one source is a range, cap, period,
or additional context for another source; set requires_resolution=false for
those non-blocking differences. Never invent a recommendation or evidence.
Use only safe_business_context as the source of truth. Each field you extract
must cite an evidence_id from that context. Do not ask for, infer, or
reconstruct any original raw text behind an opaque token. The backend will
canonicalize every candidate against its policy and evidence after this call.
"OPC" is this system's own operating company, never the customer. In an email
or letter, OPC is always the recipient or the party signing off internally
(e.g. "Kính gửi OPC", "account@opc..."); the customer_name is the external
party raising the request — typically the sender, or the company named as
the requesting/renewing party in the body. Never set customer_name to "OPC"
or an OPC-affiliated address.
For request_type and requested_action, use only the supported taxonomy and
include the supporting evidence_id in evidence_map. In particular, clear
renewal, extension, continuation, or contract-addendum evidence maps to
contract_continuation_review and decide_continue_or_renegotiate. Clear new
opportunity or new-contract evidence maps to opportunity_acceptance_review and
decide_go_to_contracting. Leave the field null when the safe evidence is
ambiguous rather than guessing.
If a confidential numeric value is represented by a band or threshold marker,
leave the numeric field null. Do not request, invent, or return a token for
that value: the backend resolves a single approved private value only after
this response returns.
When evidence mentions both a total annual/monthly value AND a unit price
(e.g. 480.000.000 VND for 12 months AND 40.000.000 VND/month), set
estimated_contract_value to the total annual amount (480.000.000). This is
deterministic arithmetic, not private reconstruction — both values are
explicit safe evidence. Use null only when no monetary value is present at all.
"customer_name" is the legal company / organization name (e.g. "Công ty Dược An Khang"), never a personal name. "contact_information" is the individual contact person (e.g. "Nguyễn Lệ Chi"), never the company. Never swap them.
Never treat an organization type or category (for example "Cooperative", "SME", or "Enterprise") as a customer_name. It describes the organization; it is not a competing legal name and must never create a customer identity conflict.
Write note and recommendation in Vietnamese.
""".strip()

SUPPORTED_TEXT_SUFFIXES = {".txt", ".md", ".json", ".csv"}

# A deliberately small, generic taxonomy. These patterns inspect only
# SafeIntakePayload v2 evidence, never a case id, title, folder, fixture, or
# test contract. A match therefore remains replayable across new cases.
_EVIDENCE_BACKED_REQUEST_TAXONOMY = (
    {
        "rule_id": "NORM-FALLBACK-CONTINUATION-001",
        "patterns": (
            "gia hạn", "gia han", "phụ lục", "phu luc", "gia hạn dịch vụ",
            "service renewal", "renewal", "extension", "contract continuation",
            "continue the contract", "tiếp tục hợp đồng", "tiep tuc hop dong",
        ),
        "request_type": "contract_continuation_review",
        "requested_action": "decide_continue_or_renegotiate",
    },
    {
        "rule_id": "NORM-FALLBACK-OPPORTUNITY-001",
        "patterns": (
            "rfq", "request for quotation", "báo giá", "bao gia", "đề xuất mới",
            "de xuat moi", "cơ hội mới", "co hoi moi", "new opportunity", "new contract",
        ),
        "request_type": "opportunity_acceptance_review",
        "requested_action": "decide_go_to_contracting",
    },
    {
        "rule_id": "NORM-FALLBACK-PARTNER-PRECHECK-001",
        "patterns": (
            "pre-check", "precheck", "trade finance", "factoring", "tài trợ thương mại",
            "tai tro thuong mai", "đối tác tài chính", "doi tac tai chinh",
        ),
        "request_type": "partner_precheck_review",
        "requested_action": "decide_external_precheck_or_hold",
    },
    {
        "rule_id": "NORM-FALLBACK-FINANCE-ASSESSMENT-001",
        "patterns": (
            "finance assessment", "cash exposure", "funding exposure",
            "working capital assessment", "đánh giá dòng tiền", "đánh giá nhu cầu vốn",
        ),
        "request_type": "finance_assessment_request",
        "requested_action": "assess_cash_exposure",
    },
)

_SAFE_CONTRACT_VALUE_MARKER = re.compile(
    r"\[CONFIDENTIAL:(?:CONTRACT_VALUE|MONETARY_VALUE|FINANCIAL_VALUE)[^\]]*\]",
    re.IGNORECASE,
)
_SAFE_TOKEN_PATTERN = re.compile(r"\bTOK-[A-Z0-9-]+\b", re.IGNORECASE)
_SAFE_TOTAL_VALUE_CONTEXT = re.compile(
    r"(?:\btổng\s*(?:giá\s*trị|\d+\s*tháng)?\b|\btotal\s*(?:value|\d+\s*months?)?\b|"
    r"\bngân\s*sách\b|\bgiá\s*trị\s*hợp\s*đồng\b|\bcontract\s*value\b)",
    re.IGNORECASE,
)
_SAFE_THRESHOLD_COMPARISON_CONTEXT = re.compile(
    r"(?:\bvượt|\btrên|\bdưới|\bhơn|\bover|\babove|\bbelow|\bunder|"
    r"\bgreater\s+than|\bless\s+than)\s*$",
    re.IGNORECASE,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def safe_filename(filename: str) -> str:
    normalized = Path(filename or "document").name
    return re.sub(r"[^A-Za-z0-9._-]+", "_", normalized) or "document"


def extract_document_text(filename: str, mime_type: str, content: bytes) -> tuple[str, str]:
    blocks, _extractor, warnings = extract_document_blocks(
        "DOC-COMPAT", filename, mime_type, content
    )
    text = "\n\n".join(block.content for block in blocks)
    if text:
        return text, "extracted"
    if any("Unsupported" in warning for warning in warnings):
        return "", "unsupported"
    return "", "no_text_layer"


def document_text_summary(text: str, status: str) -> str:
    if not text:
        if status == "ocr_not_supported":
            return "Stored successfully; OCR is not enabled for this document type."
        return "No extractable text layer was found."
    compact = " ".join(text.split())
    return f"Extracted {len(text)} characters: {compact[:240]}"


def store_document(
    *,
    case: RawCaseSubmission,
    filename: str,
    mime_type: str,
    content: bytes,
    document_role: str,
    uploaded_by: str,
    storage_root: Path,
    store: Any,
) -> CaseDocument:
    document_id = f"DOC-{uuid.uuid4().hex[:12].upper()}"
    object_path = f"{case.case_submission_id}/{document_id}-{safe_filename(filename)}"
    target_path = storage_root / object_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(content)
    if hasattr(store, "store_binary"):
        store.store_binary("case-documents", object_path, content, mime_type)

    warnings: list[str] = []
    try:
        blocks, extractor, warnings = extract_document_blocks(
            document_id,
            filename,
            mime_type,
            content,
        )
        extracted_text = "\n\n".join(block.content for block in blocks)
        extraction_status = "extracted" if blocks else "extraction_failed"
    except Exception as error:
        blocks = []
        extractor = "failed"
        extracted_text = ""
        extraction_status = "extraction_failed"
        warnings = [f"{type(error).__name__}: {error}"]
    document = CaseDocument(
        document_id=document_id,
        case_submission_id=case.case_submission_id,
        filename=safe_filename(filename),
        mime_type=mime_type or "application/octet-stream",
        storage_path=object_path,
        document_role=document_role,
        uploaded_by=uploaded_by,
        uploaded_at=utc_now(),
        extraction_status=extraction_status,
        extracted_text_summary=document_text_summary(extracted_text, extraction_status),
        sha256=document_sha256(content),
        extractor=extractor,
        blocks=blocks,
        warnings=warnings,
    )
    store.add_document(document.model_dump(), extracted_text)
    store.update_case_status(case.case_submission_id, "documents_uploaded")
    return document


def reextract_document(
    document: dict[str, Any],
    content: bytes,
    *,
    store: Any,
) -> CaseDocument:
    blocks, extractor, warnings = extract_document_blocks(
        document["document_id"],
        document["filename"],
        document["mime_type"],
        content,
    )
    extracted_text = "\n\n".join(block.content for block in blocks)
    updated = CaseDocument.model_validate(
        {
            **document,
            "extraction_status": "extracted" if blocks else "extraction_failed",
            "extracted_text_summary": document_text_summary(
                extracted_text, "extracted" if blocks else "extraction_failed"
            ),
            "sha256": document_sha256(content),
            "extractor": extractor,
            "blocks": blocks,
            "warnings": warnings,
        }
    )
    store.add_document(updated.model_dump(), extracted_text)
    store.update_case_status(document["case_submission_id"], "documents_uploaded")
    return updated


def _require_safe_evidence_payload(
    safe_payload: SafeIntakePayload | dict[str, Any] | None,
) -> SafeIntakePayload:
    if safe_payload is None:
        raise ValueError("SafeIntakePayload v2 is required before normalization.")
    payload = SafeIntakePayload.model_validate(safe_payload)
    if payload.safe_payload_version != "safe-intake-v2" or not payload.safe_evidence_blocks:
        raise ValueError(
            "Security Review này chưa có safe evidence v2. Hãy tạo và xác nhận Security Review mới trước khi chuẩn hóa."
        )
    return payload


def _normalization_payload(safe_payload: SafeIntakePayload | dict[str, Any]) -> dict[str, Any]:
    payload = _require_safe_evidence_payload(safe_payload)
    context = _safe_business_context(payload)
    return {
        "safe_business_context": context.model_dump(mode="json"),
        "normalization_boundary": "SafeBusinessContext only; raw document text, raw extracted text, safe blocks, and token mapping are excluded.",
    }


def _safe_business_context(payload: SafeIntakePayload) -> SafeBusinessContext:
    return payload.safe_business_context or build_safe_business_context(
        payload.safe_evidence_blocks,
        policy_source=payload.policy_source,
    )


def _restore_approved_context_tokens(
    payload: SafeIntakePayload,
    draft: IntakeDraftPayload,
    evidence_map: dict[str, list[str]],
    internal_token_mapping: dict[str, str] | None,
) -> tuple[IntakeDraftPayload, dict[str, list[str]]]:
    """Restore omitted identity facts only from approved tokenized context.

    The model never receives the mapping.  This is a backend-side recovery for
    an omission, not an inference: every recovered value must have both a
    token mapping and the source fact's evidence reference.
    """
    mapping = internal_token_mapping or {}
    updates: dict[str, str] = {}
    resolved_map = {field: list(references) for field, references in evidence_map.items()}
    for field in ("customer_id", "customer_name", "tax_code", "contract_id", "opportunity_id"):
        for fact in _safe_business_context(payload).facts:
            if fact.field != field:
                continue
            # A tokenized identity is an approved internal exact value. Prefer
            # it over any model spelling/guess; non-tokenized facts only fill
            # a genuinely missing field.
            if getattr(draft, field) and fact.transformation_method != "tokenized":
                continue
            restored = mapping.get(str(fact.value or ""))
            if not restored:
                continue
            updates[field] = restored
            resolved_map[field] = list(dict.fromkeys([
                *resolved_map.get(field, []), fact.evidence_id,
            ]))
            break
    return draft.model_copy(update=updates), resolved_map


def _taxonomy_candidate(context: SafeBusinessContext) -> dict[str, str] | None:
    for fact in context.facts:
        if fact.transformation_method not in {"semantic_clause", "passthrough"}:
            continue
        content = str(fact.value or "").casefold()
        for rule in _EVIDENCE_BACKED_REQUEST_TAXONOMY:
            if any(pattern in content for pattern in rule["patterns"]):
                return {
                    "rule_id": str(rule["rule_id"]),
                    "evidence_id": fact.evidence_id,
                    "request_type": str(rule["request_type"]),
                    "requested_action": str(rule["requested_action"]),
                }
    return None


_SYSTEM_METADATA_FIELDS = frozenset({"case_id", "submission_channel", "attached_documents"})


def _resolve_field_source(
    evidence_map: dict[str, list[str]],
    canonicalization_events: list[dict[str, str]],
    normalization_fallbacks: list[dict[str, str]],
) -> dict[str, str]:
    """Classify each field's provenance for the Input Data source label.

    A field with a taxonomy or fallback event is a deterministic inference
    from evidence, not a direct extraction, even though it also carries an
    evidence_id — it must render "Suy ra từ hồ sơ", not an ambiguous
    "Có nguồn". System metadata fields never carry evidence and are labeled
    separately from "no source found".
    """
    inferred_fields = {event["field"] for event in canonicalization_events} | {
        fallback["field"] for fallback in normalization_fallbacks
    }
    source: dict[str, str] = {}
    for field in _SYSTEM_METADATA_FIELDS:
        source[field] = "system"
    for field in inferred_fields:
        source[field] = "inferred"
    for field, references in evidence_map.items():
        if references and field not in inferred_fields:
            source[field] = "evidence"
    return source


def _company_line_in_blocks(evidence_ids: list[str], documents: list[dict[str, Any]]) -> str | None:
    """Scan raw document blocks for a Vietnamese / English legal entity name
    and return just the name itself (max 50 chars, stops at "là" or "tại" or ",").
    Runs on the backend side — content is never exposed externally."""
    _COMPANY_PAT = re.compile(
        r"(?i)(Công\s*ty\s+(?:TNHH\s+)?[A-ZÀ-ỴĐ][^\n,]{1,50}?)(?=\s(?:là|tại|trong|hoạt|đã|có|và|–|—|$)|,|\.)"
    )
    for doc in documents:
        for block in doc.get("blocks", []):
            if block.get("evidence_id") not in evidence_ids:
                continue
            raw = str(block.get("content", ""))
            match = _COMPANY_PAT.search(raw)
            if match:
                return match.group(1).strip()
    return None


def _canonicalize_candidate(
    payload: SafeIntakePayload,
    output: NormalizationModelOutput,
) -> tuple[IntakeDraftPayload, dict[str, list[str]], list[dict[str, str]], list[dict[str, str]]]:
    """Resolve candidate fields against safe, evidence-backed facts deterministically."""
    context = _safe_business_context(payload)
    # Historic v2 records can predate SafeBusinessContext.  The complete
    # approved evidence-id set remains valid provenance; raw/safe contents
    # never cross this boundary.
    valid_evidence_ids = {
        *payload.evidence_references,
        *(fact.evidence_id for fact in context.facts),
        *(block.evidence_id for block in payload.safe_evidence_blocks),
    }
    evidence_map = {
        field: list(dict.fromkeys(reference for reference in references if reference in valid_evidence_ids))
        for field, references in output.evidence_map.items()
    }
    draft = output.normalized_intake.model_copy(deep=True)
    events: list[dict[str, str]] = []
    fallbacks: list[dict[str, str]] = []
    taxonomy = _taxonomy_candidate(context)
    if taxonomy:
        for field in ("request_type", "requested_action"):
            candidate_value = getattr(draft, field)
            canonical_value = taxonomy[field]
            if candidate_value and candidate_value != canonical_value:
                events.append({"field": field, "source": "deterministic_taxonomy", "evidence_id": taxonomy["evidence_id"]})
            if candidate_value != canonical_value:
                fallbacks.append({"field": field, "rule_id": taxonomy["rule_id"], "evidence_id": taxonomy["evidence_id"]})
            setattr(draft, field, canonical_value)
            evidence_map[field] = [taxonomy["evidence_id"]]
            # Taxonomy is a deterministic, evidence-backed match: the field is
            # no longer only as certain as the model's own confidence claim.
            output.field_confidence[field] = "high"
    else:
        for field in ("request_type", "requested_action"):
            if getattr(draft, field) and not evidence_map.get(field):
                setattr(draft, field, None)

    evidence_required = (
        "customer_id", "contract_id", "opportunity_id", "customer_name", "tax_code",
        "opportunity_description", "estimated_contract_value", "location_scope",
        "expected_start_date", "payment_terms", "financing_requirements",
        "performance_bond_required", "lc_required",
    )
    for field in evidence_required:
        if getattr(draft, field) is not None and not evidence_map.get(field):
            setattr(draft, field, None)
    return draft, evidence_map, fallbacks, events


# These are standalone organization categories, not legal entity names.  The
# LLM may see both "Liên hiệp HTX Xanh" and "Customer type: Cooperative" in
# a dossier.  Treating them as two values for customer_name creates a false
# blocking conflict and forces a Founder to resolve a distinction that already
# has a clear business meaning in the source document.
_GENERIC_CUSTOMER_TYPES = frozenset({
    "cooperative", "co-op", "hợp tác xã", "sme", "enterprise",
    "company", "corporation", "ngo", "government", "individual",
})


def _canonicalize_conflicting_fields(
    output: NormalizationModelOutput,
    *,
    valid_evidence_ids: set[str],
) -> list[dict[str, Any]]:
    """Keep only evidence-backed conflicts between comparable business values.

    Conflict detection is useful only after semantic typing.  Model output is
    advisory: the backend owns the final list that can block readiness.
    """
    accepted: list[dict[str, Any]] = []
    supported_fields = set(IntakeDraftPayload.model_fields)
    for raw_conflict in output.conflicting_fields:
        conflict = dict(raw_conflict)
        field = str(conflict.get("field") or "").strip()
        if field not in supported_fields:
            continue
        values = conflict.get("values") or []
        if not isinstance(values, list):
            continue
        normalized_values = {
            str(value).strip().casefold()
            for value in values
            if str(value).strip()
        }
        # A standalone type is categorically different from a legal name. It
        # must not be displayed as, or block on, a customer-name conflict.
        if field == "customer_name" and normalized_values & _GENERIC_CUSTOMER_TYPES:
            continue
        evidence_ids = [
            str(evidence_id)
            for evidence_id in conflict.get("evidence_ids") or []
            if str(evidence_id) in valid_evidence_ids
        ]
        # An unresolved conflict without any approved evidence is an LLM claim,
        # not a business fact. Preserve a non-blocking note only when possible.
        if conflict.get("requires_resolution", True) and not evidence_ids:
            continue
        conflict["field"] = field
        conflict["evidence_ids"] = list(dict.fromkeys(evidence_ids))
        accepted.append(conflict)
    return accepted


def _required_missing_fields(draft: IntakeDraftPayload) -> list[str]:
    missing = []
    for field in ("request_type", "requested_action"):
        if not getattr(draft, field):
            missing.append(field)
    if not any((draft.customer_name, draft.tax_code, draft.customer_id)):
        missing.append("customer_identity")
    if not any((draft.opportunity_description, draft.contract_id, draft.opportunity_id)):
        missing.append("opportunity_scope")
    return missing


def _reconcile_missing_fields(
    model_missing_fields: list[str],
    draft: IntakeDraftPayload,
) -> list[str]:
    populated_fields = {
        field
        for field in (
            "case_id",
            "request_type",
            "requested_action",
            "customer_id",
            "contract_id",
            "opportunity_id",
            "submission_channel",
            "customer_name",
            "tax_code",
            "opportunity_description",
        )
        if getattr(draft, field)
    }
    has_business_reference = bool(
        draft.contract_id or draft.opportunity_id or draft.opportunity_description
    )
    reconciled = []
    for raw_field in model_missing_fields:
        field = str(raw_field).strip()
        if not field or field in populated_fields:
            continue
        if has_business_reference and field in {
            "contract_id",
            "opportunity_id",
            "contract_id_or_opportunity_id",
        }:
            continue
        reconciled.append(field)
    return list(
        dict.fromkeys([*reconciled, *_required_missing_fields(draft)])
    )


def _parse_safe_money(raw_value: str) -> float | None:
    compact = raw_value.lower().replace(" ", "")
    number = re.search(r"\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?", compact)
    if number is None:
        return None
    if re.search(r"[.,]\d{3}(?:[.,]\d{3})+", number.group(0)):
        value = float(re.sub(r"[.,]", "", number.group(0)))
    else:
        value = float(number.group(0).replace(",", "."))
    if any(unit in compact for unit in ("tỷ", "ty", "billion")):
        value *= 1_000_000_000
    elif any(unit in compact for unit in ("triệu", "trieu", "million")):
        value *= 1_000_000
    return value


def _restore_safe_value_tokens(
    draft: IntakeDraftPayload,
    safe_value_tokens: dict[str, str],
    *,
    safe_evidence_text: str,
    internal_token_mapping: dict[str, str] | None,
) -> IntakeDraftPayload:
    token = safe_value_tokens.get("estimated_contract_value")
    raw_value = (internal_token_mapping or {}).get(token or "")
    if token and token in safe_evidence_text and raw_value and draft.estimated_contract_value is None:
        parsed = _parse_safe_money(raw_value)
        if parsed is not None:
            return draft.model_copy(update={"estimated_contract_value": parsed})
    return draft


def _evidence_backed_request_fallback(
    payload: SafeIntakePayload,
    draft: IntakeDraftPayload,
    evidence_map: dict[str, list[str]],
) -> tuple[IntakeDraftPayload, dict[str, list[str]], list[dict[str, str]]]:
    """Fill only empty routing fields when one safe evidence block is explicit.

    This is intentionally a classifier, not a second LLM call or a preset. Its
    compact provenance is safe to persist and later emit as a runtime event.
    """
    candidate: dict[str, str] | None = None
    for block in payload.safe_evidence_blocks:
        content = block.safe_content.casefold()
        for rule in _EVIDENCE_BACKED_REQUEST_TAXONOMY:
            if any(pattern in content for pattern in rule["patterns"]):
                candidate = {
                    "rule_id": str(rule["rule_id"]),
                    "evidence_id": block.evidence_id,
                    "request_type": str(rule["request_type"]),
                    "requested_action": str(rule["requested_action"]),
                }
                break
        if candidate:
            break
    if candidate is None:
        return draft, evidence_map, []

    updates: dict[str, str] = {}
    fallbacks: list[dict[str, str]] = []
    resolved_map = {field: list(references) for field, references in evidence_map.items()}
    if not draft.request_type:
        updates["request_type"] = candidate["request_type"]
        resolved_map["request_type"] = list(dict.fromkeys([
            *resolved_map.get("request_type", []), candidate["evidence_id"],
        ]))
        fallbacks.append({
            "field": "request_type",
            "rule_id": candidate["rule_id"],
            "evidence_id": candidate["evidence_id"],
        })
    # Do not fill an action that could conflict with a non-empty model/user
    # request type. This preserves safe failure for ambiguous evidence.
    if not draft.requested_action and (not draft.request_type or draft.request_type == candidate["request_type"]):
        updates["requested_action"] = candidate["requested_action"]
        resolved_map["requested_action"] = list(dict.fromkeys([
            *resolved_map.get("requested_action", []), candidate["evidence_id"],
        ]))
        fallbacks.append({
            "field": "requested_action",
            "rule_id": candidate["rule_id"],
            "evidence_id": candidate["evidence_id"],
        })
    return draft.model_copy(update=updates) if updates else draft, resolved_map, fallbacks


def _evidence_backed_contract_value_fallback(
    payload: SafeIntakePayload,
    draft: IntakeDraftPayload,
    evidence_map: dict[str, list[str]],
    internal_token_mapping: dict[str, str] | None,
) -> tuple[IntakeDraftPayload, dict[str, list[str]], list[dict[str, str]]]:
    """Restore one policy-classified contract value when the model omitted it.

    The classifier only considers a token in a block that Security Review has
    already classified as a contract/financial value, then requires exactly
    one parseable mapped value. It does not inspect a case key, fixture, title,
    or any raw document. The raw mapped value never leaves this function.
    """
    if draft.estimated_contract_value is not None or not internal_token_mapping:
        return draft, evidence_map, []

    candidates: list[tuple[float, str, str]] = []
    total_value_candidates: list[tuple[float, str, str]] = []
    for block in payload.safe_evidence_blocks:
        markers = list(_SAFE_CONTRACT_VALUE_MARKER.finditer(block.safe_content))
        if not markers:
            continue
        # New policy: confidential monetary values are banded in the safe
        # payload, never tokenized.  The exact value remains only in the
        # private reviewed-evidence mapping for deterministic backend use.
        internal_key = confidential_value_mapping_key(block.evidence_id, "contract_value")
        private_entries = [
            (key, raw_value)
            for key, raw_value in (internal_token_mapping or {}).items()
            if key == internal_key or key.startswith(f"{internal_key}::")
        ]
        private_entries.sort(key=lambda item: int(item[0].rsplit("::", 1)[-1]) if item[0].rsplit("::", 1)[-1].isdigit() else 0)
        parsed_entries: list[tuple[float, str, str]] = []
        for key, raw_value in private_entries:
            private_value = _parse_safe_money(raw_value)
            if private_value is not None:
                parsed_entries.append((private_value, key, block.evidence_id))
        candidates.extend(parsed_entries)

        # A sheet can legitimately carry both a monthly service fee and a
        # contract total.  Pair stable internal mapping indexes with the
        # corresponding safe markers, then prefer a marker whose surrounding
        # *safe* clause explicitly says total/budget/contract value.  The raw
        # number remains private; if the pairing is not exact, the old
        # ambiguity-safe path below still applies.
        if len(parsed_entries) == len(markers):
            for marker, candidate in zip(markers, parsed_entries):
                # Labels in the current table row/sentence precede the masked
                # value. Looking only left prevents a later "Total value" row
                # from accidentally qualifying an earlier monthly-fee marker.
                context = block.safe_content[max(0, marker.start() - 96):marker.start()]
                if (
                    _SAFE_TOTAL_VALUE_CONTEXT.search(context)
                    and not _SAFE_THRESHOLD_COMPARISON_CONTEXT.search(context)
                ):
                    total_value_candidates.append(candidate)
        if private_entries:
            continue
        # Read historic v2/v3 records without changing their external
        # boundary. Newly-created reviews do not generate these TOK values.
        for token in _SAFE_TOKEN_PATTERN.findall(block.safe_content):
            value = _parse_safe_money(internal_token_mapping.get(token, ""))
            if value is not None:
                candidates.append((value, token, block.evidence_id))

    # Explicit total-value context is stronger than a monthly-fee marker. It
    # can still be used only when all selected evidence agrees on one value.
    if total_value_candidates:
        candidates = total_value_candidates

    # The same commercial value may be repeated in several documents. Treat
    # that as one evidence-backed value, while still failing safely when there
    # are genuinely different monetary values.
    evidence_by_value: dict[float, list[str]] = {}
    for value, _token, evidence_id in candidates:
        evidence_by_value.setdefault(value, []).append(evidence_id)
    if len(evidence_by_value) != 1:
        return draft, evidence_map, []
    value, evidence_ids = next(iter(evidence_by_value.items()))
    resolved_map = {field: list(references) for field, references in evidence_map.items()}
    resolved_map["estimated_contract_value"] = list(dict.fromkeys([
        *resolved_map.get("estimated_contract_value", []), *evidence_ids,
    ]))
    return (
        draft.model_copy(update={"estimated_contract_value": value}),
        resolved_map,
        [{
            "field": "estimated_contract_value",
            "rule_id": "NORM-FALLBACK-CONTRACT-VALUE-001",
            "evidence_id": evidence_ids[0],
        }],
    )


def normalize_case_submission(
    case: RawCaseSubmission,
    documents: list[dict[str, Any]],
    *,
    store: Any,
    client=None,
    safe_payload: SafeIntakePayload | dict[str, Any] | None = None,
    internal_token_mapping: dict[str, str] | None = None,
) -> NormalizedIntakeDraft:
    payload = _require_safe_evidence_payload(safe_payload)
    ambiguity = "low" if payload.safe_evidence_blocks and case.customer_hint else "high"
    route = select_model_route("normalize_intake", ambiguity=ambiguity)
    config = load_provider_config(route=route)
    active_client = client or build_client(config)
    output = request_structured_output(
        NormalizationModelOutput,
        system_prompt="\n\n".join(
            [
                NORMALIZATION_POLICY,
                json.dumps(NormalizationModelOutput.model_json_schema(), ensure_ascii=False),
            ]
        ),
        payload=_normalization_payload(payload),
        client=active_client,
        config=config,
        purpose="normalize_intake",
        input_reference=f"SafeIntakePayload:{payload.redaction_version_id}",
        json_object=True,
    )

    context = _safe_business_context(payload)
    valid_evidence_ids = {
        *payload.evidence_references,
        *(fact.evidence_id for fact in context.facts),
        *(block.evidence_id for block in payload.safe_evidence_blocks),
    }
    canonical_conflicts = _canonicalize_conflicting_fields(
        output,
        valid_evidence_ids=valid_evidence_ids,
    )

    draft_payload, evidence_map, normalization_fallbacks, canonicalization_events = _canonicalize_candidate(
        payload,
        output,
    )
    if internal_token_mapping:
        restored = draft_payload.model_dump()
        for field, value in restored.items():
            if isinstance(value, str):
                for token, raw in internal_token_mapping.items():
                    restored[field] = restored[field].replace(token, raw)
        draft_payload = IntakeDraftPayload.model_validate(restored)
    safe_evidence_text = " ".join(block.safe_content for block in payload.safe_evidence_blocks)
    draft_payload = _restore_safe_value_tokens(
        draft_payload,
        output.safe_value_tokens,
        safe_evidence_text=safe_evidence_text,
        internal_token_mapping=internal_token_mapping,
    )
    draft_payload, evidence_map = _restore_approved_context_tokens(
        payload,
        draft_payload,
        evidence_map,
        internal_token_mapping,
    )
    draft_payload.case_id = draft_payload.case_id or f"INTAKE-{case.case_submission_id[-8:]}"
    draft_payload.case_title = draft_payload.case_title or case.case_title
    draft_payload.request_type = draft_payload.request_type or case.request_type
    draft_payload.requested_action = draft_payload.requested_action or case.requested_action
    draft_payload.operator_note = draft_payload.operator_note or case.operator_note
    draft_payload.attached_documents = list(
        dict.fromkeys(
            draft_payload.attached_documents
            or [item["document_role"] for item in documents]
        )
    )
    draft_payload, evidence_map, value_fallbacks = _evidence_backed_contract_value_fallback(
        payload,
        draft_payload,
        evidence_map,
        internal_token_mapping,
    )
    normalization_fallbacks.extend(value_fallbacks)
    for fallback in value_fallbacks:
        output.field_confidence[fallback["field"]] = "medium"
    # The OpenAI model sees masked safe content (tokens/bands), so it cannot
    # resolve a legal company name from "TOK-ORG-...".  Backend fallback:
    # scan every unredacted evidence block the evidence_map points to for a
    # company/organisation pattern, then set customer_name directly.
    existing_name = str(draft_payload.customer_name or "")
    is_just_personal_name = existing_name and not re.search(r"(?i)(Công ty|Company|Inc\b|Ltd\b|TNHH|Tập đoàn|Doanh nghiệp)", existing_name)
    if not draft_payload.customer_name or is_just_personal_name:
        any_ids = evidence_map.get("customer_name") or [b.get("evidence_id") for doc in documents for b in doc.get("blocks", [])]
        company = _company_line_in_blocks(any_ids, documents)
        if company:
            draft_payload.customer_name = company
            output.field_confidence["customer_name"] = "medium"
    for identifier_field in ("customer_id", "contract_id", "opportunity_id"):
        value = getattr(draft_payload, identifier_field)
        token_present = any(
            raw == value and token in safe_evidence_text
            for token, raw in (internal_token_mapping or {}).items()
        )
        if value and value not in safe_evidence_text and not token_present:
            setattr(draft_payload, identifier_field, None)
            output.confidence_flags.append(
                f"{identifier_field}_removed_without_evidence"
            )
    missing_fields = _reconcile_missing_fields(output.missing_fields, draft_payload)
    field_source = _resolve_field_source(evidence_map, canonicalization_events, normalization_fallbacks)
    created_at = utc_now()
    draft = NormalizedIntakeDraft(
        draft_id=f"DRAFT-{uuid.uuid4().hex[:12].upper()}",
        case_submission_id=case.case_submission_id,
        version=store.next_draft_version(case.case_submission_id),
        normalized_intake=draft_payload,
        evidence_map=evidence_map,
        missing_fields=missing_fields,
        confidence_flags=output.confidence_flags,
        field_confidence=output.field_confidence,
        field_source=field_source,
        conflicting_fields=canonical_conflicts,
        extraction_notes=output.extraction_notes,
        normalization_fallbacks=normalization_fallbacks,
        canonicalization_events=canonicalization_events,
        created_by_model=config.model,
        created_at=created_at,
        status="needs_review",
    )
    store.save_draft(draft.model_dump())
    store.update_case_status(case.case_submission_id, "intake_review_required")
    return draft
