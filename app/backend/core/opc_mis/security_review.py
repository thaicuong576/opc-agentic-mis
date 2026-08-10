from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.error import URLError
from urllib.request import Request, urlopen

from openpyxl import load_workbook

from opc_mis.contracts import (
    SafeBusinessContext,
    SafeBusinessFact,
    SafeEvidenceBlock,
    SafeIntakePayload,
    SecurityReviewVersion,
    SensitiveSpan,
)


POLICY_SHEETS = ("20_DATA_CLASS", "21_MASKING_EXAMPLES")
SAFE_PAYLOAD_VERSION = "safe-intake-v2"
MASKING_ENGINE_VERSION = "opc-mis-mask-v7-org-sender-identity"
SAFE_EVIDENCE_BLOCK_MAX_CHARS = 4_000
SAFE_EVIDENCE_TOTAL_MAX_CHARS = 24_000


class QwenDetectionError(RuntimeError):
    pass


class QwenDetector(Protocol):
    def detect(self, document_id: str, text: str) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class MaskingPolicy:
    """Read-only executable view of the masking policy in the Team Pack."""

    source: dict[str, str]
    classifications: dict[str, str]
    treatments: dict[str, str]

    def classification_for(self, field: str | None, fallback: str = "restricted") -> str:
        return self.classifications.get(_canonical_field(field), fallback)


_CANONICAL_FIELD_ALIASES = {
    "account_or_tax_number": "account_id",
    "company": "company_name",
    "company_id": "company_id",
    "company_name": "company_name",
    "contract_value": "contract_value",
    "estimated_contract_value": "contract_value",
    "financial_value": "contract_value",
    "customer": "customer_id",
    "customer_id": "customer_id",
    "identifier": "customer_id",
    "opportunity_id": "opportunity_id",
    "order_id": "order_id",
    "passport_number": "passport_number",
    "phone": "phone",
    "tax_code": "tax_code",
}


def _canonical_field(field: str | None) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(field or "").lower()).strip("_")
    return _CANONICAL_FIELD_ALIASES.get(normalized, normalized)


@dataclass(frozen=True)
class ConfiguredQwenDetector:
    """Internal-only adapter. It never sends data to an external LLM provider."""

    endpoint: str
    timeout_seconds: float = 5.0

    def detect(self, document_id: str, text: str) -> list[dict[str, Any]]:
        request = Request(
            self.endpoint,
            data=json.dumps({"document_id": document_id, "text": text}, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, URLError, TimeoutError, ValueError) as error:
            raise QwenDetectionError("Qwen detection unavailable") from error
        spans = payload.get("spans") if isinstance(payload, dict) else None
        if not isinstance(spans, list):
            raise QwenDetectionError("Qwen detector returned an invalid span payload")
        return spans


def configured_qwen_detector() -> QwenDetector | None:
    endpoint = os.getenv("OPC_QWEN_DETECTOR_URL", "").strip()
    if not endpoint:
        return None
    return ConfiguredQwenDetector(
        endpoint=endpoint,
        timeout_seconds=float(os.getenv("OPC_QWEN_DETECTOR_TIMEOUT_SECONDS", "30")),
    )


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _workbook_policy_source(workbook: str | Path) -> dict[str, str]:
    path = Path(workbook)
    if not path.exists():
        raise ValueError("Team Pack policy workbook is unavailable.")
    with path.open("rb") as handle:
        source_hash = hashlib.sha256(handle.read()).hexdigest()
    sheet_hashes: dict[str, str] = {}
    workbook_data = load_workbook(path, read_only=True, data_only=True)
    for sheet in POLICY_SHEETS:
        if sheet not in workbook_data.sheetnames:
            raise ValueError(f"Team Pack is missing required policy sheet {sheet}.")
        rows = [tuple(row) for row in workbook_data[sheet].iter_rows(values_only=True)]
        sheet_hashes[sheet] = hashlib.sha256(
            json.dumps(rows, ensure_ascii=False, default=str, sort_keys=True).encode("utf-8")
        ).hexdigest()
    return {
        "data_class_sheet": "20_DATA_CLASS",
        "masking_examples_sheet": "21_MASKING_EXAMPLES",
        "source_workbook": path.name,
        "source_workbook_sha256": source_hash,
        "policy_sha256": hashlib.sha256(json.dumps(sheet_hashes, sort_keys=True).encode("utf-8")).hexdigest(),
        "masking_engine_version": MASKING_ENGINE_VERSION,
    }


def load_masking_policy(workbook: str | Path) -> MaskingPolicy:
    """Parse, but never mutate, the classification/masking sheets from Team Pack."""
    source = _workbook_policy_source(workbook)
    workbook_data = load_workbook(workbook, read_only=True, data_only=True)
    classifications: dict[str, str] = {}
    treatments: dict[str, str] = {}

    data_class = workbook_data["20_DATA_CLASS"]
    headers = [str(value or "").strip().lower() for value in next(data_class.iter_rows(values_only=True))]
    for row in data_class.iter_rows(min_row=2, values_only=True):
        values = dict(zip(headers, row))
        classification = str(values.get("classification") or "").strip().lower()
        treatment = str(values.get("masking_or_tokenization") or "").strip()
        if classification not in {"internal", "confidential", "restricted", "restricted-secret"}:
            continue
        for field in str(values.get("example_field") or "").split(","):
            canonical = _canonical_field(field)
            if canonical:
                classifications[canonical] = classification
                treatments[canonical] = treatment

    examples = workbook_data["21_MASKING_EXAMPLES"]
    headers = [str(value or "").strip().lower() for value in next(examples.iter_rows(values_only=True))]
    for row in examples.iter_rows(min_row=2, values_only=True):
        values = dict(zip(headers, row))
        canonical = _canonical_field(values.get("source_field"))
        if not canonical:
            continue
        # The data-class sheet remains authoritative for classification; examples
        # supplement treatment/detail only when a field is not listed there.
        if canonical not in classifications:
            classifications[canonical] = "restricted"
        treatments[canonical] = str(values.get("tokenized_example") or values.get("masked_example") or "").strip()

    return MaskingPolicy(source=source, classifications=classifications, treatments=treatments)


_RULES: tuple[tuple[re.Pattern[str], str, str | None], ...] = (
    (re.compile(r"\b(?:Bearer\s+)?(?:eyJ[a-zA-Z0-9_\-]{12,}|sk-[a-zA-Z0-9_\-]{12,})\b"), "restricted-secret", "access_token"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "restricted", "email"),
    (re.compile(r"(?<!\d)(?:\+84|0)\d{9,10}(?!\d)"), "restricted", "phone"),
    (re.compile(r"\b(?:CUS|COMP|CON|INV|ORD|TXN|ACC|OPP)-[A-Za-z0-9_\-]+\b", re.I), "restricted", "identifier"),
    (re.compile(r"\b\d{9,16}\b"), "restricted", "account_or_tax_number"),
)


def rule_based_spans(text: str) -> list[SensitiveSpan]:
    spans: list[SensitiveSpan] = []
    for pattern, classification, field in _RULES:
        for match in pattern.finditer(text):
            spans.append(SensitiveSpan(
                start=match.start(), end=match.end(), classification=classification,
                detector="rule_based", suggested_field=field, confidence=1.0,
            ))
    for match in re.finditer(r"(?im)^\s*(?:[-•]\s*)?(?:khách\s*hàng|tên\s*khách\s*hàng|company\s*name|customer)\s*:\s*(.+?)\s*$", text):
        start, end = match.span(1)
        spans.append(SensitiveSpan(
            start=start, end=end, classification="restricted", detector="rule_based",
            suggested_field="company_name", confidence=1.0,
        ))
    for match in re.finditer(r"(?im)^\s*(?:[-•]\s*)?(?:giá\s*trị\s*(?:hợp\s*đồng|ước\s*tính)|contract\s*value)\s*:\s*([^\r\n]+)", text):
        start, end = match.span(1)
        spans.append(SensitiveSpan(
            start=start, end=end, classification="confidential", detector="rule_based",
            suggested_field="contract_value", confidence=1.0,
        ))
    return _merge_spans(spans)


def validate_qwen_spans(text: str, proposed: list[dict[str, Any]]) -> list[SensitiveSpan]:
    validated: list[SensitiveSpan] = []
    allowed_classifications = {"internal", "confidential", "restricted", "restricted-secret"}
    for item in proposed:
        try:
            start, end = int(item["start"]), int(item["end"])
            classification = str(item.get("classification", "restricted"))
            confidence = float(item.get("confidence", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= start < end <= len(text)) or classification not in allowed_classifications:
            continue
        if confidence < 0 or confidence > 1:
            continue
        validated.append(SensitiveSpan(
            start=start, end=end, classification=classification, detector="qwen",
            suggested_field=str(item.get("suggested_field") or "") or None,
            confidence=confidence,
        ))
    return _merge_spans(validated)


def _merge_spans(spans: list[SensitiveSpan]) -> list[SensitiveSpan]:
    """Keep deterministic precedence: secret > restricted > confidential > internal."""
    rank = {"restricted-secret": 4, "restricted": 3, "confidential": 2, "internal": 1}
    result: list[SensitiveSpan] = []
    for span in sorted(spans, key=lambda item: (item.start, -rank[item.classification], -(item.end - item.start))):
        if result and span.start < result[-1].end:
            continue
        result.append(span)
    return result


_CLASS_RANK = {"restricted-secret": 4, "restricted": 3, "confidential": 2, "internal": 1}
_DETECTOR_RANK = {"manual": 3, "rule_based": 2, "qwen": 1}
_QWEN_MIN_CONFIDENCE = 0.0
_QWEN_ALLOWED_FIELDS = {
    "access_token", "account_id", "api_key", "biometric_reference", "cashflow", "company_id",
    "company_name", "contact_name", "contract_id", "contract_value", "counterparty_id", "customer_id",
    "email", "eligibility_score", "order_id", "passport_number", "phone", "status", "tax_code",
}
_PLAIN_MONETARY_VALUE = re.compile(
    r"^\s*(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)"
    r"\s*(?:(?:VND|VNĐ|USD|đồng|dong|tỷ|ty|triệu|trieu|billion|million)\s*){0,2}$",
    re.I,
)
_QWEN_FINANCIAL_FIELD_CONTEXT = {
    "contract_value": re.compile(
        r"(?i)(?:giá\s*trị\s*(?:hợp\s*đồng|ước\s*tính)|contract\s*value|invoice\s*value)"
    ),
    "cashflow": re.compile(r"(?i)(?:cash\s*flow|cashflow|dòng\s*tiền|ngân\s*sách|chi\s*phí)"),
    "eligibility_score": re.compile(r"(?i)(?:eligibility\s*score|điểm\s*đủ\s*điều\s*kiện)"),
}
_IDENTITY_FIELD_LABELS = {
    "from", "to", "cc", "bcc", "subject", "sender", "recipient",
    "người gửi", "người nhận", "doanh nghiệp", "đơn vị gửi",
    "khách hàng", "đối tác", "company name", "customer", "counterparty",
}

_CODE_FIELD_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bCUS-[A-Za-z0-9_-]+\b", re.I), "customer_id"),
    (re.compile(r"\bACC-[A-Za-z0-9_-]+\b", re.I), "account_id"),
    (re.compile(r"\b(?:COMP|ORG)-[A-Za-z0-9_-]+\b", re.I), "company_id"),
    (re.compile(r"\b(?:CP|PARTNER)-[A-Za-z0-9_-]+\b", re.I), "counterparty_id"),
    (re.compile(r"\bCON-[A-Za-z0-9_-]+\b", re.I), "contract_id"),
    (re.compile(r"\bORD-[A-Za-z0-9_-]+\b", re.I), "order_id"),
    (re.compile(r"\bINV-[A-Za-z0-9_-]+\b", re.I), "invoice_id"),
    (re.compile(r"\bOPP-[A-Za-z0-9_-]+\b", re.I), "opportunity_id"),
    (re.compile(r"\bTXN-[A-Za-z0-9_-]+\b", re.I), "txn_id"),
)
_SECRET_VALUE = re.compile(
    r"(?im)\b(?:access[_ -]?token|api[_ -]?key|authorization|bearer|password|secret)\b\s*[:=]\s*(?P<value>[^\s,;]+)"
)
_SECRET_TOKEN = re.compile(r"\b(?:Bearer\s+)?(?:eyJ[a-zA-Z0-9_\-]{12,}|sk-[a-zA-Z0-9_\-]{12,})\b")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\d)(?:\+84|0)(?:[\s.-]?\d){9,10}(?!\d)")
_PASSPORT = re.compile(r"\b(?:[A-Z][0-9]{7,9}|0[0-9]{11})\b")
_NUMERIC_IDENTIFIER = re.compile(r"\b\d{9,16}\b")
_MONEY = re.compile(r"(?<!\w)(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?\s*(?:tỷ|ty|triệu|trieu|billion|million)|\d+\s*(?:VND|VNĐ|USD|đồng|dong))\b", re.I)
_FINANCIAL_CONTEXT = re.compile(r"(?i)(?:giá\s*trị|ngân\s*sách|chi\s*phí|doanh\s*thu|thanh\s*toán|số\s*tiền\s*yêu\s*cầu|t\u1ed5ng|total|cash\s*flow|cashflow|requested\s*amount|amount|invoice\s*value|financial|eligibility|điểm\s*đủ\s*điều\s*kiện)")
_CONTEXTUAL_FINANCIAL_VALUES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(?:giá\s*trị\s*(?:hợp\s*đồng|ước\s*tính)|contract\s*value)\s*(?:là|is)?\s*(?P<value>(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(?:VND|VNĐ|USD|đồng|dong|tỷ|ty|triệu|trieu|billion|million))"), "contract_value"),
    (re.compile(r"(?i)(?:t\u1ed5ng|total)[^\r\n]{0,80}?(?P<value>\d{7,16})(?!\d)"), "contract_value"),
    (re.compile(r"(?i)(?:cash\s*flow|dòng\s*tiền|ngân\s*sách|chi\s*phí)[^\r\n]{0,80}?(?P<value>(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(?:VND|VNĐ|USD|đồng|dong|tỷ|ty|triệu|trieu|billion|million))"), "cashflow"),
    (re.compile(r"(?i)(?:số\s*tiền\s*yêu\s*cầu|requested\s*amount)[^0-9\r\n]{0,40}(?P<value>\d{4,16}(?:[.,]\d+)?)"), "requested_amount"),
)
_LABEL_VALUE_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    # Email headers and cover notes frequently identify the submitting
    # organisation without using the legal "Công ty" prefix.  Treat the
    # sender as an organisation candidate deterministically; Qwen remains a
    # supplementary detector rather than the only line of defence.
    (re.compile(r"(?im)^\s*(?:from|người\s*gửi|đơn\s*vị\s*gửi|doanh\s*nghiệp)\s*:\s*(?P<value>[^\r\n]+)$"), "company_name", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:tên\s*khách\s*hàng|khách\s*hàng|tên\s*công\s*ty|company\s*name|counterparty|đối\s*tác)\s*:\s*(?P<value>[^\r\n]+)$"), "company_name", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:mã\s*khách\s*hàng|customer\s*id)\s*:\s*(?P<value>[^\r\n]+)$"), "customer_id", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:mã\s*số\s*thuế|tax\s*code|mã\s*thuế)\s*:\s*(?P<value>[^\r\n]+)$"), "tax_code", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:tài\s*khoản|số\s*tài\s*khoản|account\s*(?:id|number)?)\s*:\s*(?P<value>[^\r\n]+)$"), "account_id", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:hộ\s*chiếu|passport|cccd|cmnd)\s*:\s*(?P<value>[^\r\n]+)$"), "passport_number", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:đầu\s*mối|người\s*liên\s*hệ|contact)\s*:\s*(?P<value>[^,;\r\n]+)"), "contact_name", "restricted"),
    (re.compile(r"(?im)(?:đầu\s*mối|người\s*liên\s*hệ|contact)[^\r\n,:]{0,48}\s+(?:là|is)\s+(?P<value>[^,;\r\n]+)"), "contact_name", "restricted"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:giá\s*trị\s*(?:hợp\s*đồng|ước\s*tính)|contract\s*value|invoice\s*value)\s*:\s*(?P<value>[^\r\n]+)$"), "contract_value", "confidential"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:cash\s*flow|dòng\s*tiền|ngân\s*sách|chi\s*phí)\s*:\s*(?P<value>[^\r\n]+)$"), "cashflow", "confidential"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:số\s*tiền\s*yêu\s*cầu|requested\s*amount)\s*:\s*(?P<value>[^\r\n]+)$"), "requested_amount", "confidential"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:eligibility\s*score|điểm\s*đủ\s*điều\s*kiện)(?:\s*:\s*|\s+(?:là|is)\s+|\s+)(?P<value>[^\r\n]+)$"), "eligibility_score", "confidential"),
    (re.compile(r"(?i)(?:eligibility\s*score|điểm\s*đủ\s*điều\s*kiện)(?:\s*:\s*|\s+(?:là|is)\s+|\s+)(?P<value>\d{1,3}(?:[.,]\d+)?(?:\s*/\s*\d{1,3})?)"), "eligibility_score", "confidential"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:biometric\s*reference|sinh\s*trắc\s*học|mẫu\s*khuôn\s*mặt|vân\s*tay)\s*:\s*(?P<value>[^\r\n]+)$"), "biometric_reference", "restricted-secret"),
    (re.compile(r"(?im)^\s*(?:[-•]\s*)?(?:trạng\s*thái|status)\s*:\s*(?P<value>[^\r\n]+)$"), "status", "internal"),
)
_LEGAL_COMPANY_NAME = re.compile(
    r"(?<![:\w])(?:"
    r"Công\s*ty\s*(?:TNHH|Cổ\s*phần|CP)?\s*[A-ZĐ][^,;:\n]{2,80}"
    r"|Company\s+(?:Limited|Ltd\.?|JSC|Corp\.?)[^,;:\n]{0,80}"
    r"|Liên\s*hiệp\s*(?:HTX|Hợp\s*tác\s*xã)\s+[A-ZĐ][^,;:\n]{2,80}"
    r"|Hợp\s*tác\s*xã\s+[A-ZĐ][^,;:\n]{2,80}"
    r")",
    re.I,
)


def _span(start: int, end: int, *, policy: MaskingPolicy, field: str, fallback: str = "restricted", confidence: float = 1.0) -> SensitiveSpan:
    return SensitiveSpan(
        start=start,
        end=end,
        classification=policy.classification_for(field, fallback),
        detector="rule_based",
        suggested_field=_canonical_field(field),
        confidence=confidence,
    )


def _resolve_spans(spans: list[SensitiveSpan]) -> list[SensitiveSpan]:
    """Preserve all non-overlapping portions, with stricter policies winning overlaps."""
    accepted: list[SensitiveSpan] = []
    occupied: list[tuple[int, int]] = []
    ordered = sorted(
        spans,
        key=lambda item: (-_CLASS_RANK[item.classification], -_DETECTOR_RANK[item.detector], item.start, item.end - item.start),
    )
    for span in ordered:
        fragments = [(span.start, span.end)]
        for start, end in occupied:
            remaining: list[tuple[int, int]] = []
            for fragment_start, fragment_end in fragments:
                if end <= fragment_start or start >= fragment_end:
                    remaining.append((fragment_start, fragment_end))
                    continue
                if fragment_start < start:
                    remaining.append((fragment_start, start))
                if end < fragment_end:
                    remaining.append((end, fragment_end))
            fragments = remaining
        for start, end in fragments:
            if start < end:
                accepted.append(span.model_copy(update={"start": start, "end": end}))
                occupied.append((start, end))
    return sorted(accepted, key=lambda item: (item.start, item.end))


def _merge_spans(spans: list[SensitiveSpan]) -> list[SensitiveSpan]:
    return _resolve_spans(spans)


def rule_based_spans(
    text: str,
    policy: MaskingPolicy | None = None,
    known_entities: dict[str, set[str]] | None = None,
) -> list[SensitiveSpan]:
    policy = policy or MaskingPolicy(source={}, classifications={}, treatments={})
    spans: list[SensitiveSpan] = []
    for match in _SECRET_TOKEN.finditer(text):
        spans.append(_span(match.start(), match.end(), policy=policy, field="access_token", fallback="restricted-secret"))
    for match in _SECRET_VALUE.finditer(text):
        start, end = match.span("value")
        spans.append(_span(start, end, policy=policy, field="access_token", fallback="restricted-secret"))
    for pattern, field in _CODE_FIELD_PATTERNS:
        for match in pattern.finditer(text):
            spans.append(_span(match.start(), match.end(), policy=policy, field=field))
    for pattern, field in ((_EMAIL, "email"), (_PHONE, "phone"), (_PASSPORT, "passport_number")):
        for match in pattern.finditer(text):
            spans.append(_span(match.start(), match.end(), policy=policy, field=field))
    for pattern, field, fallback in _LABEL_VALUE_RULES:
        for match in pattern.finditer(text):
            start, end = match.span("value")
            spans.append(_span(start, end, policy=policy, field=field, fallback=fallback))
    for pattern, field in _CONTEXTUAL_FINANCIAL_VALUES:
        for match in pattern.finditer(text):
            start, end = match.span("value")
            spans.append(_span(start, end, policy=policy, field=field, fallback="confidential"))
    for match in _NUMERIC_IDENTIFIER.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        line_end = len(text) if line_end == -1 else line_end
        if _FINANCIAL_CONTEXT.search(text[line_start:line_end]):
            continue
        spans.append(_span(match.start(), match.end(), policy=policy, field="tax_code"))
    # Qwen is responsible for most company_name detection, but the 1.5B model
    # is weak at catching "Công ty..." embedded in prose, so we add a regex
    # fallback for the clearest Vietnamese legal entity pattern. The stop-word
    # lookahead must not swallow a label prefix like "Khách hàng: Công ty...".
    for match in _LEGAL_COMPANY_NAME.finditer(text):
        spans.append(_span(match.start(), match.end(), policy=policy, field="company_name"))
    for field, values in (known_entities or {}).items():
        for value in values:
            if len(value.strip()) < 3:
                continue
            for match in re.finditer(re.escape(value), text, flags=re.I):
                spans.append(_span(match.start(), match.end(), policy=policy, field=field))
    lines = text.splitlines(keepends=True)
    line_offsets: list[int] = []
    running = 0
    for line in lines:
        line_offsets.append(running)
        running += len(line)
    for index, line in enumerate(lines):
        # A table/PDF layout often puts a financial label ("Giá trị") on its
        # own line, with the amount on the very next line. Treat that
        # adjacent label as context too, not only a same-line match.
        has_context = bool(_FINANCIAL_CONTEXT.search(line)) or (
            index > 0 and bool(_FINANCIAL_CONTEXT.search(lines[index - 1]))
        )
        if not has_context:
            continue
        if any(field in {"contract_value", "cashflow", "eligibility_score"} and pattern.search(line) for pattern, field, _fallback in _LABEL_VALUE_RULES):
            continue
        offset = line_offsets[index]
        for match in _MONEY.finditer(line):
            spans.append(_span(offset + match.start(), offset + match.end(), policy=policy, field="contract_value", fallback="confidential"))
    return _merge_spans(spans)


def _qwen_field_value_is_plausible(text: str, *, start: int, end: int, field: str) -> bool:
    """Reject valid-looking Qwen spans whose value cannot belong to the field."""
    raw_value = text[start:end].strip().strip("\"'")
    # A compact detector occasionally returns an email/dossier label ("From")
    # instead of its value.  The deterministic label rule then masks the value;
    # reject the label proposal so the safe output stays readable as
    # "From: TOK-ORG-…", not "TOK-ORG-…: TOK-ORG-…".
    if field in {"company_name", "contact_name", "counterparty_id"} and (
        raw_value.lower().rstrip(":").strip() in _IDENTITY_FIELD_LABELS
        or ":" in raw_value
    ):
        return False
    if field not in _QWEN_FINANCIAL_FIELD_CONTEXT:
        return True
    if field in {"contract_value", "cashflow"} and not _PLAIN_MONETARY_VALUE.fullmatch(raw_value):
        return False
    if field == "eligibility_score" and not re.fullmatch(
        r"\d{1,3}(?:[.,]\d+)?(?:\s*/\s*\d{1,3})?",
        raw_value,
    ):
        return False
    context = text[max(0, start - 120):min(len(text), end + 120)]
    return bool(_QWEN_FINANCIAL_FIELD_CONTEXT[field].search(context))


def validate_qwen_spans(
    text: str,
    proposed: list[dict[str, Any]],
    *,
    policy: MaskingPolicy | None = None,
    min_confidence: float = _QWEN_MIN_CONFIDENCE,
) -> list[SensitiveSpan]:
    policy = policy or MaskingPolicy(source={}, classifications={}, treatments={})
    validated: list[SensitiveSpan] = []
    for item in proposed:
        try:
            start, end = int(item["start"]), int(item["end"])
            confidence = float(item["confidence"])
        except (KeyError, TypeError, ValueError):
            continue
        field = _canonical_field(item.get("suggested_field"))
        reported_classification = str(item.get("classification") or "").lower()
        expected = policy.classification_for(field, "restricted")
        if (
            not field
            or field not in _QWEN_ALLOWED_FIELDS
            or not (0 <= start < end <= len(text))
            or not text[start:end].strip()
            or confidence < min_confidence
            or reported_classification not in _CLASS_RANK
            or not _qwen_field_value_is_plausible(text, start=start, end=end, field=field)
        ):
            continue
        # The local detector may identify the right field but confuse Team Pack
        # classifications. The backend owns classification and never delegates
        # that policy decision to the model.
        classification = expected
        validated.append(SensitiveSpan(
            start=start,
            end=end,
            classification=classification,
            detector="qwen",
            suggested_field=field,
            confidence=confidence,
        ))
    return _merge_spans(validated)


def _token_prefix(field: str | None, raw_value: str) -> str:
    normalized = _canonical_field(field)
    upper_value = raw_value.upper()
    if "customer" in normalized or upper_value.startswith("CUS-"):
        return "CUS"
    if "account" in normalized or upper_value.startswith("ACC-"):
        return "ACC"
    if "contract" in normalized or upper_value.startswith("CON-"):
        return "CON"
    if "company" in normalized or "org" in normalized or upper_value.startswith(("COMP-", "ORG-")):
        return "ORG"
    if "counterparty" in normalized or upper_value.startswith(("CP-", "PARTNER-")):
        return "CP"
    if "order" in normalized or upper_value.startswith("ORD-"):
        return "ORD"
    if "invoice" in normalized or upper_value.startswith("INV-"):
        return "INV"
    if "opportunity" in normalized or upper_value.startswith("OPP-"):
        return "OPP"
    if "tax" in normalized:
        return "TAX"
    if "passport" in normalized:
        return "PID"
    if "phone" in normalized:
        return "PHN"
    if "email" in normalized:
        return "EML"
    return "DAT"


def deterministic_token(case_id: str, raw_value: str, field: str | None) -> str:
    # Keep token suffixes alphabetic so an opaque digest cannot accidentally
    # reproduce a sensitive numeric fragment (for example a tax code suffix).
    digest = hashlib.sha256(f"{case_id}|{field or ''}|{raw_value}".encode("utf-8")).hexdigest()[:8]
    digest = digest.translate(str.maketrans("0123456789abcdef", "ABCDEFGHIJKLMNOP")).upper()
    return f"TOK-{_token_prefix(field, raw_value)}-{digest}"


def confidential_value_mapping_key(evidence_id: str, field: str, index: int | None = None) -> str:
    """Private persistence key for a confidential value, never an external token.

    Confidential data is represented to OpenAI by a band/threshold marker.
    The original value remains available only to the local canonicalizer under
    a stable internal key tied to approved evidence.
    """
    base = f"CONFIDENTIAL::{evidence_id}::{_canonical_field(field)}"
    return f"{base}::{index}" if index is not None else base


def _financial_band(raw_value: str) -> str:
    compact = raw_value.lower().replace(" ", "")
    multiplier = 1
    if any(unit in compact for unit in ("tỷ", "ty", "billion")):
        multiplier = 1_000_000_000
    elif any(unit in compact for unit in ("triệu", "trieu", "million")):
        multiplier = 1_000_000
    grouped_match = re.search(r"\d{1,3}(?:[.,]\d{3})+", compact)
    decimal_match = re.search(r"\d+(?:[.,]\d+)?", compact)
    if not grouped_match and not decimal_match:
        return "UNSPECIFIED"
    if multiplier == 1 and grouped_match:
        value = int(re.sub(r"[.,]", "", grouped_match.group(0)))
    else:
        number_text = decimal_match.group(0)
        value = int(float(number_text.replace(",", ".")) * multiplier)
    if value < 100_000_000:
        return "UNDER_100M"
    if value < 500_000_000:
        return "100M_TO_500M"
    if value < 1_000_000_000:
        return "500M_TO_1B"
    if value < 5_000_000_000:
        return "1B_TO_5B"
    return "OVER_5B"


def _replacement_for_span(*, case_id: str, raw_value: str, span: SensitiveSpan) -> str:
    field = _canonical_field(span.suggested_field)
    if span.classification == "restricted-secret":
        return "[SECRET]"
    if span.classification == "confidential":
        if field in {"contract_value", "cashflow"}:
            return f"[CONFIDENTIAL:{field.upper()}_{_financial_band(raw_value)}]"
        if field in {"requested_amount", "financial_value", "monetary_value"}:
            return f"[CONFIDENTIAL:FINANCIAL_VALUE_{_financial_band(raw_value)}]"
        return f"[CONFIDENTIAL:{field.upper() or 'DATA'}]"
    return deterministic_token(case_id, raw_value, field)


def _qwen_candidates_by_block(
    *, document: dict[str, Any], policy: MaskingPolicy, qwen: QwenDetector | None,
) -> tuple[dict[str, list[SensitiveSpan]], int, str]:
    if qwen is None:
        return {}, 0, "unavailable"
    ranges: list[tuple[str, int, int]] = []
    raw_parts: list[str] = []
    visible_parts: list[str] = []
    offset = 0
    for block in document.get("blocks", []):
        content = str(block.get("content", ""))
        if raw_parts:
            raw_parts.append("\n\n")
            visible_parts.append("\n\n")
            offset += 2
        start = offset
        raw_parts.append(content)
        visible_parts.append(_qwen_visible_text(content, policy))
        offset += len(content)
        ranges.append((str(block.get("evidence_id")), start, offset))
    raw_text = "".join(raw_parts)
    visible_text = "".join(visible_parts)
    if not raw_text:
        return {}, 0, "completed"
    try:
        raw_proposals = qwen.detect(document["document_id"], visible_text)
    except QwenDetectionError:
        return {}, 0, "unavailable"
    validated = validate_qwen_spans(visible_text, raw_proposals, policy=policy)
    rejected = max(0, len(raw_proposals) - len(validated))
    by_block: dict[str, list[SensitiveSpan]] = {}
    for span in validated:
        target = next((item for item in ranges if item[1] <= span.start < span.end <= item[2]), None)
        if target is None:
            rejected += 1
            continue
        evidence_id, start, _end = target
        by_block.setdefault(evidence_id, []).append(span.model_copy(update={"start": span.start - start, "end": span.end - start}))
    return by_block, rejected, "completed"


def _qwen_visible_text(text: str, policy: MaskingPolicy) -> str:
    """Remove connector-only secrets before local-model inference.

    Spaces preserve the original character offsets, so a Qwen candidate for a
    later organisation name still maps safely back to the raw evidence block.
    """
    visible = list(text)
    for span in rule_based_spans(text, policy=policy):
        if span.classification != "restricted-secret":
            continue
        visible[span.start:span.end] = " " * (span.end - span.start)
    return "".join(visible)


def _mask_document(
    *, case_id: str, document: dict[str, Any], policy: MaskingPolicy, qwen: QwenDetector | None,
    known_entities: dict[str, set[str]] | None = None,
    manual_spans: dict[str, list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, Any], dict[str, str], int, int, int, str]:
    token_mapping: dict[str, str] = {}
    redacted_blocks: list[dict[str, Any]] = []
    rule_count = qwen_count = qwen_rejected_count = 0
    # A detector that is not configured is not evidence that a document is safe.
    # Keep the case at the security gate until a Founder has completed the
    # explicit manual review path.
    qwen_by_block, qwen_rejected_count, qwen_status = _qwen_candidates_by_block(document=document, policy=policy, qwen=qwen)
    for block in document.get("blocks", []):
        raw = str(block.get("content", ""))
        rule_spans = rule_based_spans(raw, policy, known_entities)
        proposed = qwen_by_block.get(str(block.get("evidence_id")), [])
        manual = []
        for item in (manual_spans or {}).get(str(block.get("evidence_id")), []):
            try:
                classification = str(item.get("classification", "restricted"))
                if classification not in {"internal", "confidential", "restricted", "restricted-secret"}:
                    continue
                manual.append(SensitiveSpan(
                    start=int(item["start"]), end=int(item["end"]),
                    classification=classification,
                    detector="manual", suggested_field=str(item.get("suggested_field") or "") or None,
                ))
            except (KeyError, TypeError, ValueError):
                continue
        manual = [span for span in manual if 0 <= span.start < span.end <= len(raw)]
        spans = _merge_spans([*rule_spans, *proposed, *manual])
        safe_parts: list[str] = []
        safe_spans: list[dict[str, Any]] = []
        confidential_counts: dict[str, int] = {}
        cursor = 0
        safe_cursor = 0
        for span in spans:
            unchanged = raw[cursor:span.start]
            safe_parts.append(unchanged)
            safe_cursor += len(unchanged)
            raw_value = raw[span.start:span.end]
            replacement = _replacement_for_span(case_id=case_id, raw_value=raw_value, span=span)
            field = _canonical_field(span.suggested_field)
            if span.classification == "confidential":
                confidential_counts[field] = confidential_counts.get(field, 0) + 1
                token_mapping.setdefault(
                    confidential_value_mapping_key(
                        str(block.get("evidence_id") or ""),
                        field,
                        confidential_counts[field],
                    ),
                    raw_value,
                )
            else:
                for token in re.findall(r"\bTOK-[A-Z]+-[A-P]{8}\b", replacement):
                    token_mapping.setdefault(token, raw_value)
            safe_parts.append(replacement)
            safe_spans.append({
                **span.model_dump(),
                "safe_start": safe_cursor,
                "safe_end": safe_cursor + len(replacement),
            })
            safe_cursor += len(replacement)
            cursor = span.end
        safe_parts.append(raw[cursor:])
        safe_content = "".join(safe_parts)
        rule_count += sum(item.detector == "rule_based" for item in spans)
        qwen_count += sum(item.detector == "qwen" for item in spans)
        redacted_blocks.append({
            "document_id": document["document_id"],
            "evidence_id": block.get("evidence_id"),
            "source_location": block.get("source_location", {}),
            "safe_content": safe_content,
            "spans": safe_spans,
            "redaction_count": len(spans),
        })
    return (
        {"document_id": document["document_id"], "filename": document.get("filename"), "blocks": redacted_blocks},
        token_mapping,
        rule_count,
        qwen_count,
        qwen_rejected_count,
        qwen_status,
    )


_FACT_LABELS = {
    "request_type": ("loại yêu cầu", "request type"),
    "requested_action": ("hành động cần xem xét", "mục tiêu rà soát", "requested action"),
    "customer_name": ("khách hàng", "tên khách hàng", "customer"),
    "tax_code": ("mã số thuế", "tax code"),
    "estimated_contract_value": ("giá trị ước tính", "giá trị hợp đồng", "contract value"),
    "location_scope": ("địa bàn", "tỉnh", "province", "location"),
    "payment_terms": ("điều khoản thanh toán", "payment terms"),
    "expected_start_date": ("ngày bắt đầu", "start date", "deadline"),
}


def _structured_facts(redacted_documents: list[dict[str, Any]], *, case: Any) -> list[dict[str, Any]]:
    """Local parser converts labelled facts; it never forwards a raw document block."""
    facts: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for document in redacted_documents:
        for block in document["blocks"]:
            for line in str(block["safe_content"]).splitlines():
                compact = line.strip().lstrip("-• ")
                if not compact or ":" not in compact:
                    continue
                label, raw_value = (part.strip() for part in compact.split(":", 1))
                label_lower = label.lower()
                field = next((key for key, labels in _FACT_LABELS.items() if any(item in label_lower for item in labels)), None)
                if not field or not raw_value:
                    continue
                # Avoid forwarding unbounded prose: a labelled value is a safe structured fact only.
                if len(raw_value) > 240:
                    continue
                key = (field, raw_value)
                if key in seen:
                    continue
                seen.add(key)
                facts.append({"field": field, "value": raw_value, "evidence_id": block.get("evidence_id")})
    for field in ("request_type", "requested_action"):
        value = getattr(case, field, None)
        if value:
            facts.append({"field": field, "value": value, "evidence_id": None, "source": "case_metadata"})
    return facts


def _safe_evidence_blocks(redacted_documents: list[dict[str, Any]]) -> list[SafeEvidenceBlock]:
    """Build the bounded external evidence view exclusively from safe content."""
    safe_blocks: list[SafeEvidenceBlock] = []
    remaining = SAFE_EVIDENCE_TOTAL_MAX_CHARS
    for document in redacted_documents:
        for block in document.get("blocks", []):
            if remaining <= 0:
                return safe_blocks
            safe_content = str(block.get("safe_content") or "").strip()
            evidence_id = str(block.get("evidence_id") or "")
            if not safe_content or not evidence_id:
                continue
            limit = min(SAFE_EVIDENCE_BLOCK_MAX_CHARS, remaining)
            if len(safe_content) > limit:
                safe_content = f"{safe_content[:max(1, limit - 14)].rstrip()} [TRUNCATED]"
            safe_blocks.append(SafeEvidenceBlock(
                evidence_id=evidence_id,
                document_id=str(block.get("document_id") or document.get("document_id") or ""),
                filename=str(document.get("filename") or "document"),
                source_location=block.get("source_location") or {},
                safe_content=safe_content,
            ))
            remaining -= len(safe_content)
    return safe_blocks


_SAFE_CONTEXT_LABELS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("customer id", "customer reference", "mã khách hàng"), "customer_id"),
    (("contract id", "contract reference", "mã hợp đồng"), "contract_id"),
    (("opportunity id", "opportunity reference", "mã cơ hội"), "opportunity_id"),
    (("loại yêu cầu", "request type"), "request_type"),
    (("hành động cần xem xét", "requested action", "mục tiêu rà soát"), "requested_action"),
    (("khách hàng", "tên khách hàng", "customer"), "customer_name"),
    (("mã số thuế", "tax code"), "tax_code"),
    (("phạm vi", "scope", "cơ hội", "opportunity"), "opportunity_description"),
    (("điều khoản thanh toán", "payment terms", "thanh toán"), "payment_terms"),
    (("ngày bắt đầu", "start date", "deadline"), "expected_start_date"),
)
_SAFE_TOKEN = re.compile(r"\bTOK-[A-Z0-9-]+\b", re.I)
_SAFE_IDENTITY_TOKEN = re.compile(
    r"\bTOK-(?P<kind>CUS|CON|OPP)-[A-Z0-9-]+\b",
    re.I,
)
_SAFE_IDENTITY_TOKEN_FIELDS = {
    "CUS": "customer_id",
    "CON": "contract_id",
    "OPP": "opportunity_id",
}
_SAFE_CONFIDENTIAL = re.compile(
    r"\[CONFIDENTIAL:(?P<marker>CONTRACT_VALUE|MONETARY_VALUE|FINANCIAL_VALUE|[A-Z_]+?)(?:_(?P<band>[A-Z0-9]+(?:_[A-Z0-9]+)*))?\]",
    re.I,
)


def build_safe_business_context(
    safe_blocks: list[SafeEvidenceBlock],
    *,
    policy_source: dict[str, str],
) -> SafeBusinessContext:
    """Derive minimal business facts from redacted blocks, never their raw source.

    Every item retains the evidence ID and the method by which it was made safe.
    This deliberately keeps context small and semantic, so OpenAI receives no
    filename, raw extraction, token mapping, or unrestricted document body.
    """
    facts: list[SafeBusinessFact] = []
    seen: set[tuple[str, str, str]] = set()
    for block in safe_blocks:
        for raw_line in block.safe_content.splitlines():
            line = " ".join(raw_line.split()).strip("-• ")
            if not line or "[SECRET]" in line:
                continue
            line_folded = line.casefold()
            label, value = (line.split(":", 1) + [""])[:2] if ":" in line else ("", line)
            field = next(
                (
                    candidate
                    for aliases, candidate in _SAFE_CONTEXT_LABELS
                    if any(alias in label.casefold() for alias in aliases)
                ),
                "semantic_clause",
            )
            confidential = _SAFE_CONFIDENTIAL.search(line)
            # TOK-CON can also be a legacy safe-value placeholder beside a
            # confidential monetary band.  That line is financial evidence,
            # not proof of a contract identifier.
            identity_tokens = [] if confidential else list(_SAFE_IDENTITY_TOKEN.finditer(line))
            if identity_tokens:
                for identity_token in identity_tokens:
                    context_field = _SAFE_IDENTITY_TOKEN_FIELDS[identity_token.group("kind").upper()]
                    context_value = identity_token.group(0).upper()
                    key = (context_field, context_value, block.evidence_id)
                    if key in seen:
                        continue
                    seen.add(key)
                    facts.append(SafeBusinessFact(
                        field=context_field,
                        value=context_value,
                        evidence_id=block.evidence_id,
                        field_classification="restricted",
                        transformation_method="tokenized",
                    ))
                # Keep the surrounding business clause too; the identity
                # facts above let normalization restore exact IDs later.
                clause_key = ("semantic_clause", line, block.evidence_id)
                if clause_key not in seen and len(line) <= 480:
                    seen.add(clause_key)
                    facts.append(SafeBusinessFact(
                        field="semantic_clause",
                        value=line,
                        evidence_id=block.evidence_id,
                        field_classification="restricted",
                        transformation_method="semantic_clause",
                    ))
                continue
            token = _SAFE_TOKEN.search(line)
            if confidential:
                marker = confidential.group("marker").upper()
                band = confidential.group("band")
                context_field = (
                    "contract_value_band"
                    if marker == "CONTRACT_VALUE"
                    else "financial_value_band"
                    if marker in {"MONETARY_VALUE", "FINANCIAL_VALUE"}
                    else field
                )
                context_value = band or marker
                transformation = "band"
                classification = "confidential"
            elif token:
                context_field = field
                context_value = token.group(0).upper()
                transformation = "tokenized"
                classification = "restricted"
            else:
                context_field = field
                context_value = value.strip() if field != "semantic_clause" else line
                transformation = "semantic_clause" if field == "semantic_clause" else "passthrough"
                classification = "public"
            if not context_value or len(str(context_value)) > 480:
                continue
            key = (context_field, str(context_value), block.evidence_id)
            if key in seen:
                continue
            seen.add(key)
            facts.append(SafeBusinessFact(
                field=context_field,
                value=context_value,
                evidence_id=block.evidence_id,
                field_classification=classification,
                transformation_method=transformation,
            ))
            # A restricted token or confidential band must not erase the
            # business clause around it (for example, "gia hạn dịch vụ 12
            # tháng"). Preserve that semantic sentence as a separate safe fact.
            if transformation in {"tokenized", "band"}:
                clause_key = ("semantic_clause", line, block.evidence_id)
                if clause_key not in seen and len(line) <= 480:
                    seen.add(clause_key)
                    facts.append(SafeBusinessFact(
                        field="semantic_clause",
                        value=line,
                        evidence_id=block.evidence_id,
                        field_classification=classification,
                        transformation_method="semantic_clause",
                    ))
    return SafeBusinessContext(
        policy_version=str(policy_source.get("policy_sha256") or "unknown"),
        taxonomy_version="normalization-taxonomy-v1",
        facts=facts,
    )


def _known_entities_from_documents(documents: list[dict[str, Any]], policy: MaskingPolicy) -> dict[str, set[str]]:
    """Carry labelled company/contact entities across blocks without retaining new raw output."""
    entities: dict[str, set[str]] = {"company_name": set(), "contact_name": set()}
    for document in documents:
        for block in document.get("blocks", []):
            raw = str(block.get("content", ""))
            for span in rule_based_spans(raw, policy):
                field = _canonical_field(span.suggested_field)
                if field not in entities:
                    continue
                value = raw[span.start:span.end].strip()
                if len(value) >= 3:
                    entities[field].add(value)
    return {field: values for field, values in entities.items() if values}


def evidence_fingerprint(documents: list[dict[str, Any]]) -> str:
    """Hash the extracted evidence shape without persisting its raw content.

    A document binary can be unchanged while its parser output changes (for
    example, after XLSX rows are grouped into table blocks). Security Review
    and its private mappings are tied to evidence IDs, so that change must
    require a fresh Founder confirmation.
    """
    normalized = []
    for document in sorted(documents, key=lambda item: str(item.get("document_id", ""))):
        normalized.append({
            "document_id": document.get("document_id", ""),
            "sha256": document.get("sha256", ""),
            "blocks": [
                {
                    "evidence_id": block.get("evidence_id", ""),
                    "content_type": block.get("content_type", ""),
                    "content": block.get("content", ""),
                    "source_location": block.get("source_location", {}),
                }
                for block in document.get("blocks", [])
            ],
        })
    serialized = json.dumps(normalized, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def build_security_review(
    *, case: Any, documents: list[dict[str, Any]], workbook: str | Path, qwen: QwenDetector | None = None,
    manual_spans: dict[str, list[dict[str, Any]]] | None = None,
) -> tuple[SecurityReviewVersion, dict[str, str]]:
    policy = load_masking_policy(workbook)
    policy_source = {**policy.source, "evidence_fingerprint": evidence_fingerprint(documents)}
    known_entities = _known_entities_from_documents(documents, policy)
    redacted_documents: list[dict[str, Any]] = []
    token_mapping: dict[str, str] = {}
    rule_count = qwen_count = qwen_rejected_count = redaction_count = 0
    qwen_statuses: set[str] = set()
    for document in documents:
        redacted, mapping, rules, proposed, rejected, qwen_status = _mask_document(
            case_id=case.case_submission_id, document=document, policy=policy, qwen=qwen,
            known_entities=known_entities, manual_spans=manual_spans,
        )
        redacted_documents.append(redacted)
        token_mapping.update(mapping)
        rule_count += rules
        qwen_count += proposed
        qwen_rejected_count += rejected
        qwen_statuses.add(qwen_status)
        redaction_count += sum(block["redaction_count"] for block in redacted["blocks"])
    qwen_status = "unavailable" if "unavailable" in qwen_statuses else "completed"
    facts = _structured_facts(redacted_documents, case=case)
    all_spans = [
        span
        for document in redacted_documents
        for block in document["blocks"]
        for span in block["spans"]
    ]
    safe_blocks = _safe_evidence_blocks(redacted_documents)
    safe = SafeIntakePayload(
        safe_payload_version=SAFE_PAYLOAD_VERSION,
        redaction_version_id=f"RED-{uuid.uuid4().hex[:12].upper()}",
        case_reference=deterministic_token(case.case_submission_id, case.case_submission_id, "case_id"),
        request_type=case.request_type or None,
        requested_action=case.requested_action or None,
        structured_facts=facts,
        evidence_references=[
            block["evidence_id"] for document in redacted_documents for block in document["blocks"] if block.get("evidence_id")
        ],
        safe_evidence_blocks=safe_blocks,
        safe_business_context=build_safe_business_context(safe_blocks, policy_source=policy_source),
        missing_or_ambiguous_facts=[],
        masked_fields=sorted({span["suggested_field"] or "sensitive_data" for document in redacted_documents for block in document["blocks"] for span in block["spans"]}),
        policy_source=policy_source,
    )
    review = SecurityReviewVersion(
        redaction_version_id=safe.redaction_version_id,
        case_id=case.case_submission_id,
        status="security_review_required",
        policy_source=policy_source,
        document_sha256={item["document_id"]: item.get("sha256", "") for item in documents},
        redacted_documents=redacted_documents,
        safe_intake_payload=safe,
        masked_fields=safe.masked_fields,
        detection_summary={
            "rule_based_count": rule_count,
            "qwen_proposed_count": qwen_count,
            "qwen_rejected_count": qwen_rejected_count,
            "qwen_model": "configured-self-hosted-qwen" if qwen else None,
            "qwen_status": qwen_status,
            "classification_counts": {
                classification: sum(span["classification"] == classification for span in all_spans)
                for classification in ("internal", "confidential", "restricted", "restricted-secret")
            },
            "field_counts": {
                field: sum((span.get("suggested_field") or "sensitive_data") == field for span in all_spans)
                for field in sorted({span.get("suggested_field") or "sensitive_data" for span in all_spans})
            },
        },
        token_count=len(token_mapping),
        redaction_count=redaction_count,
        created_at=_now(),
    )
    return review, token_mapping


def review_matches_documents(review: dict[str, Any], documents: list[dict[str, Any]]) -> bool:
    return (
        review.get("document_sha256") == {item["document_id"]: item.get("sha256", "") for item in documents}
        and review.get("policy_source", {}).get("masking_engine_version") == MASKING_ENGINE_VERSION
        and review.get("policy_source", {}).get("evidence_fingerprint") == evidence_fingerprint(documents)
        and review.get("safe_intake_payload", {}).get("safe_payload_version") == SAFE_PAYLOAD_VERSION
    )


def role_safe_security_review(review: dict[str, Any], documents: list[dict[str, Any]], *, role: str) -> dict[str, Any]:
    raw_by_document = {item["document_id"]: item for item in documents}
    response = {key: value for key, value in review.items() if key not in {"token_mapping"}}
    document_views = []
    for document in review.get("redacted_documents", []):
        raw_document = raw_by_document.get(document["document_id"], {})
        raw_blocks = {item.get("evidence_id"): item for item in raw_document.get("blocks", [])}
        blocks = []
        for block in document.get("blocks", []):
            safe = {key: value for key, value in block.items() if key != "spans"}
            # Only Admin sees raw content and raw character coordinates. Judge
            # can still highlight the safe replacement using safe_start/end.
            excluded = set() if role == "admin" else {"start", "end"}
            safe["spans"] = [{key: value for key, value in span.items() if key not in excluded} for span in block.get("spans", [])]
            if role == "admin":
                safe["raw_content"] = raw_blocks.get(block.get("evidence_id"), {}).get("content", "")
            blocks.append(safe)
        document_views.append({"document_id": document["document_id"], "filename": document.get("filename"), "blocks": blocks})
    response["documents"] = document_views
    response.pop("redacted_documents", None)
    return response
