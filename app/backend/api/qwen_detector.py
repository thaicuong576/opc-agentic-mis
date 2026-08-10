"""Internal-only Qwen span detector for Founder Security Review.

This service is intentionally separate from the public application.  It accepts
raw extracted text only over the Docker network and returns candidate spans; the
main backend validates every offset/classification and performs all masking.
"""
from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


app = FastAPI(title="OPC Internal Qwen Detector", docs_url=None, redoc_url=None)


_DETECTION_PROMPT = """You are an internal, local-only sensitive-data candidate detector for Vietnamese and English business documents.
The deterministic backend already applies the final Team Pack policy. Your only job is to copy exact candidate values that the backend may have missed. Apply minimum necessary disclosure: do not return ordinary business prose, labels, or values outside the allowlist.

Return JSON only, with this exact shape:
{"matches":[{"value":"exact copied value from TEXT","classification":"restricted","suggested_field":"company_name","confidence":0.85}]}

Copy each candidate value exactly from TEXT, preserving characters and spaces. Return the value itself, never the label, a whole sentence, an offset, or an explanation. Do not return duplicate matches. Do not decide how a value is transformed; the backend validates classification and applies masking, tokenization, aggregation, or connector-only handling.

Key policy examples:
- customer_id: Tokenized only. Detect a source identifier only when it is actually present.
- account_id: Tokenized only. Detect a restricted financial identifier only when it is actually present.
- company_name: Masked/tokenized. Detect the complete organisation identity, not a generic prefix.
- contract_value: Aggregated when possible. Detect the exact amount only when it is explicitly tied to contract value; the backend converts it to a band.
- access_token: Connector only and must never reach an LLM prompt or audit log. The backend removes it before this local detector; never infer, reconstruct, or request it.

Use only these field/classification pairs:
- restricted-secret: access_token, api_key, biometric_reference
- restricted: account_id, company_id, company_name, contact_name, counterparty_id, customer_id, email, passport_number, phone, tax_code
- confidential: cashflow, contract_value, eligibility_score
- internal: contract_id, order_id, status

Detect Vietnamese and English variants. In particular cover people/contact names, companies, email addresses, phones with spaces/dots/dashes, tax IDs, bank/account numbers, passport/CCCD-like identifiers, bearer/API credentials, biometric references, contract/order codes, monetary amounts, cash-flow amounts, and eligibility scores. Preserve the precise policy classification above. Do not invent a field outside the allowlist, do not guess a span, and do not classify generic document headings or ordinary non-sensitive prose.

For company_name specifically: detect an explicit organisation phrase containing "Công ty", "TNHH", "Tập đoàn", "Doanh nghiệp", "Liên hiệp", "Hợp tác xã", "HTX", "Ngân hàng", "Quỹ", "Company", "Inc", "Ltd", "Corp", or "Cty" and a proper name. Also inspect email headers such as "From:" and dossier labels such as "Doanh nghiệp:" when their value is an organisation. The full company name is the complete organisation identifier, not just the prefix word — include the full name (e.g. "Công ty Dược An Khang" or "Liên hiệp HTX Xanh", not just the prefix).

TEXT:\n"""


class DetectionRequest(BaseModel):
    document_id: str = Field(min_length=1, max_length=160)
    text: str = Field(max_length=int(os.getenv("QWEN_DETECTOR_MAX_TEXT_CHARS", "50000")))


def _spans_from_model_result(text: str, result: Any) -> list[dict[str, Any]]:
    """Resolve model-copied values to exact offsets without persisting raw output.

    Weak local models are much more reliable at copying a short value than
    counting Unicode character offsets. The detector remains a span API and
    the application still validates every returned span against the Team Pack.
    """
    if not isinstance(result, dict):
        return []
    matches = result.get("matches")
    if not isinstance(matches, list):
        legacy = result.get("spans")
        return [item for item in legacy if isinstance(item, dict)] if isinstance(legacy, list) else []

    spans: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str, str, float]] = set()
    for item in matches:
        if not isinstance(item, dict):
            continue
        value = str(item.get("value") or "")
        if not value or len(value) > 512:
            continue
        try:
            confidence = float(item.get("confidence", 0))
        except (TypeError, ValueError):
            continue
        start = text.find(value)
        while start >= 0:
            end = start + len(value)
            key = (start, end, str(item.get("classification") or ""), str(item.get("suggested_field") or ""), confidence)
            if key not in seen:
                seen.add(key)
                spans.append({
                    "start": start,
                    "end": end,
                    "classification": item.get("classification"),
                    "suggested_field": item.get("suggested_field"),
                    "confidence": confidence,
                })
            start = text.find(value, end)
    return sorted(spans, key=lambda item: (int(item["start"]), int(item["end"])))


def _ollama_request(text: str) -> list[dict[str, Any]]:
    endpoint = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/") + "/api/generate"
    model = os.getenv("OPC_QWEN_MODEL", "qwen2.5:1.5b")
    prompt = _DETECTION_PROMPT + text
    request = Request(
        endpoint,
        data=json.dumps({
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": 1200},
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "30"))) as response:
            envelope = json.loads(response.read().decode("utf-8"))
        result = json.loads(str(envelope.get("response", "{}")))
    except (URLError, TimeoutError, ValueError, OSError) as error:
        raise HTTPException(status_code=503, detail="Internal Qwen detector is unavailable.") from error
    if not isinstance(result, dict) or not isinstance(result.get("matches", result.get("spans")), list):
        raise HTTPException(status_code=502, detail="Internal Qwen detector returned an invalid span payload.")
    # This service deliberately does not log or persist text/model output.
    return _spans_from_model_result(text, result)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": os.getenv("OPC_QWEN_MODEL", "qwen2.5:1.5b")}


@app.post("/detect")
def detect(request: DetectionRequest) -> dict[str, Any]:
    return {"document_id": request.document_id, "spans": _ollama_request(request.text)}
