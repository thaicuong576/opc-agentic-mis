from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError
from dotenv import load_dotenv

from opc_mis.model_routing import ModelRoute
from opc_mis.runtime_trace import current_trace, timestamp_now
from opc_mis.runtime_events import current_runtime_emitter

load_dotenv()

T = TypeVar("T", bound=BaseModel)


@dataclass
class ProviderConfig:
    provider: str
    api_key: str
    base_url: str
    model: str
    reasoning_effort: str | None = None
    model_route: str = "standard_analysis"
    reasoning_tier: str = "standard"
    estimated_complexity: str = "medium"
    estimated_risk_level: str = "unknown"
    route_reason: str = "Default provider configuration."
    max_output_tokens: int | None = None
    request_timeout_seconds: float | None = None


def _route_env_suffix(route: ModelRoute | None) -> str:
    return (route.model_route if route else "standard_analysis").upper()


def _optional_int(value: str | None) -> int | None:
    if not value:
        return None
    return int(value)


def _optional_float(value: str | None) -> float | None:
    if not value:
        return None
    return float(value)


def load_provider_config(*, route: ModelRoute | None = None) -> ProviderConfig:
    provider = os.getenv("LLM_PROVIDER", "openai").strip().lower() or "openai"
    suffix = _route_env_suffix(route)
    route_fields = {
        "model_route": route.model_route if route else "standard_analysis",
        "reasoning_tier": route.reasoning_tier if route else "standard",
        "estimated_complexity": route.estimated_complexity if route else "medium",
        "estimated_risk_level": route.estimated_risk_level if route else "unknown",
        "route_reason": route.route_reason if route else "Default provider configuration.",
    }

    if provider == "openai":
        return ProviderConfig(
            provider="openai",
            api_key=os.getenv("OPENAI_API_KEY", ""),
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            model=os.getenv(f"OPENAI_MODEL_{suffix}")
            or os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            reasoning_effort=os.getenv(f"OPENAI_REASONING_EFFORT_{suffix}")
            or os.getenv("OPENAI_REASONING_EFFORT")
            or None,
            max_output_tokens=_optional_int(
                os.getenv(f"OPENAI_MAX_OUTPUT_TOKENS_{suffix}")
                or os.getenv("OPENAI_MAX_OUTPUT_TOKENS")
            ),
            request_timeout_seconds=_optional_float(os.getenv("OPENAI_REQUEST_TIMEOUT_SECONDS", "90")),
            **route_fields,
        )

    if provider == "minimax":
        return ProviderConfig(
            provider="minimax",
            api_key=os.getenv("MINIMAX_API_KEY", ""),
            base_url=os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1"),
            model=os.getenv(f"MINIMAX_MODEL_{suffix}")
            or os.getenv("MINIMAX_MODEL", "MiniMax-M3"),
            reasoning_effort=os.getenv(f"MINIMAX_REASONING_EFFORT_{suffix}")
            or os.getenv("MINIMAX_REASONING_EFFORT", "none"),
            max_output_tokens=_optional_int(
                os.getenv(f"MINIMAX_MAX_OUTPUT_TOKENS_{suffix}")
                or os.getenv("MINIMAX_MAX_OUTPUT_TOKENS")
            ),
            request_timeout_seconds=_optional_float(os.getenv("MINIMAX_REQUEST_TIMEOUT_SECONDS", "45")),
            **route_fields,
        )

    raise ValueError(
        f"Unsupported LLM_PROVIDER '{provider}'. Use 'openai' for competition runtime."
    )


def build_client(config: ProviderConfig | None = None) -> OpenAI:
    active_config = config or load_provider_config()
    options: dict[str, object] = {
        "api_key": active_config.api_key,
        "base_url": active_config.base_url,
        # Agent loops own their bounded retry policy. Hidden SDK retries make
        # one visible action appear frozen and can exceed the workflow budget.
        "max_retries": 0,
    }
    if active_config.request_timeout_seconds is not None:
        options["timeout"] = active_config.request_timeout_seconds
    return OpenAI(**options)


def extract_output_text(response) -> str:
    direct = getattr(response, "output_text", None)
    if direct:
        return direct

    output = getattr(response, "output", None) or []
    parts: list[str] = []
    for item in output:
        content = getattr(item, "content", None) or item.get("content", [])
        for piece in content:
            piece_type = getattr(piece, "type", None) or piece.get("type")
            if piece_type == "output_text":
                parts.append(getattr(piece, "text", None) or piece.get("text", ""))
    return "".join(parts)


def strip_json_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def safe_model_failure_code(error: Exception) -> str:
    """Classify a provider failure without retaining its raw message/output."""
    if isinstance(error, ValidationError):
        return "MODEL_OUTPUT_SCHEMA_INVALID"
    error_name = type(error).__name__
    if error_name in {"APITimeoutError", "TimeoutException", "TimeoutError", "ReadTimeout", "ConnectTimeout"}:
        return "OPENAI_TIMEOUT"
    if error_name in {"APIConnectionError", "ConnectError"}:
        return "OPENAI_CONNECTION_FAILED"
    if error_name in {"RateLimitError"}:
        return "OPENAI_RATE_LIMITED"
    if error_name in {"LengthFinishReasonError"}:
        return "MODEL_OUTPUT_TRUNCATED"
    if error_name in {"BadRequestError", "AuthenticationError", "PermissionDeniedError"}:
        return "OPENAI_REQUEST_REJECTED"
    return "OPENAI_REQUEST_FAILED"


def model_failure_retryable(error: Exception) -> bool:
    """Retry only failures that can plausibly recover with the same request."""
    return safe_model_failure_code(error) in {
        "OPENAI_TIMEOUT",
        "OPENAI_CONNECTION_FAILED",
        "OPENAI_RATE_LIMITED",
        "OPENAI_REQUEST_FAILED",
    }


def safe_model_failure_message(agent_label: str, error: Exception) -> str:
    """Return an operator-safe message that does not collapse every failure into timeout."""
    code = safe_model_failure_code(error)
    messages = {
        "OPENAI_TIMEOUT": f"{agent_label} model request timed out before the next bounded action.",
        "OPENAI_CONNECTION_FAILED": f"{agent_label} could not reach the model provider for the next bounded action.",
        "OPENAI_RATE_LIMITED": f"{agent_label} model request was temporarily rate-limited.",
        "OPENAI_REQUEST_REJECTED": f"{agent_label} model provider rejected the bounded tool request.",
        "MODEL_OUTPUT_TRUNCATED": f"{agent_label} model output ended before the bounded action was complete.",
    }
    return messages.get(code, f"{agent_label} model request failed before the next bounded action.")


def openai_json_object_format() -> dict:
    """Request syntactically valid JSON without an incompatible strict schema."""
    return {"format": {"type": "json_object"}}


def request_structured_output(
    schema: type[T],
    *,
    system_prompt: str,
    payload: dict,
    client=None,
    config: ProviderConfig | None = None,
    purpose: str | None = None,
    input_reference: str | None = None,
    json_object: bool = False,
) -> T:
    active_config = config or load_provider_config()
    active_client = client or build_client(active_config)

    serialized_payload = json.dumps(payload, ensure_ascii=False, default=str)
    request_input = serialized_payload
    # Responses API validates this requirement against `input` itself (not the
    # developer instructions). Keep the business payload unchanged and do not
    # add any internal/raw context to satisfy the JSON-object contract.
    if json_object and active_config.provider == "openai":
        request_input = "Return only one valid JSON object for this safe payload:\n" + serialized_payload

    request_kwargs = {
        "model": active_config.model,
        "instructions": system_prompt,
        "input": request_input,
    }
    if active_config.provider == "minimax":
        request_kwargs["reasoning"] = {"effort": active_config.reasoning_effort or "none"}
    elif active_config.provider == "openai" and active_config.reasoning_effort:
        request_kwargs["reasoning"] = {"effort": active_config.reasoning_effort}
    if json_object and active_config.provider == "openai":
        request_kwargs["text"] = openai_json_object_format()
    if active_config.max_output_tokens:
        request_kwargs["max_output_tokens"] = active_config.max_output_tokens

    active_purpose = purpose or schema.__name__
    active_input_reference = input_reference or f"masked-input:{active_purpose}"
    trace = current_trace()
    emitter = current_runtime_emitter()
    call_timestamp = timestamp_now()
    started_at = time.perf_counter()
    if emitter:
        emitter.emit(
            "openai_call_started",
            stage=active_purpose,
            node_name=active_purpose,
            status="running",
            summary=f"Structured model call started for {active_purpose}.",
            input_reference=active_input_reference,
            output_reference=f"schema:{schema.__name__}",
            provider=active_config.provider,
            model=active_config.model,
            model_route=active_config.model_route,
            openai_used=active_config.provider == "openai",
            masked_fields=["customer_id", "contract_id", "opportunity_id", "bank_txn"],
        )
    try:
        response = active_client.responses.create(**request_kwargs)
        response_text = strip_json_fence(extract_output_text(response))
        result = schema.model_validate_json(response_text)
    except Exception as error:
        duration_ms = round((time.perf_counter() - started_at) * 1000)
        failure_code = safe_model_failure_code(error)
        if trace:
            trace.record_api_call(
                provider=active_config.provider,
                tool_or_endpoint="Responses API /responses",
                purpose=active_purpose,
                input_reference=active_input_reference,
                output_reference=f"schema:{schema.__name__}",
                status="failed",
                model=active_config.model,
                model_route=active_config.model_route,
                reasoning_tier=active_config.reasoning_tier,
                estimated_complexity=active_config.estimated_complexity,
                estimated_risk_level=active_config.estimated_risk_level,
                timestamp=call_timestamp,
                duration_ms=duration_ms,
                masked_fields=["customer_id", "contract_id", "opportunity_id", "bank_txn"],
            )
        if emitter:
            emitter.emit(
                "openai_call_failed",
                stage=active_purpose,
                node_name=active_purpose,
                status="failed",
                summary=f"Structured model call failed for {active_purpose} ({failure_code}).",
                input_reference=active_input_reference,
                output_reference=f"schema:{schema.__name__}",
                provider=active_config.provider,
                model=active_config.model,
                model_route=active_config.model_route,
                openai_used=active_config.provider == "openai",
                masked_fields=["customer_id", "contract_id", "opportunity_id", "bank_txn"],
            )
        raise

    duration_ms = round((time.perf_counter() - started_at) * 1000)
    usage = getattr(response, "usage", None)
    token_usage = {
        key: int(value)
        for key in ("input_tokens", "output_tokens", "total_tokens")
        if (value := getattr(usage, key, None)) is not None
    }
    if trace:
        trace.record_api_call(
            provider=active_config.provider,
            tool_or_endpoint="Responses API /responses",
            purpose=active_purpose,
            input_reference=active_input_reference,
            output_reference=f"schema:{schema.__name__}",
            status="completed",
            model=active_config.model,
            model_route=active_config.model_route,
            reasoning_tier=active_config.reasoning_tier,
            estimated_complexity=active_config.estimated_complexity,
            estimated_risk_level=active_config.estimated_risk_level,
            timestamp=call_timestamp,
            duration_ms=duration_ms,
            token_usage=token_usage,
            masked_fields=["customer_id", "contract_id", "opportunity_id", "bank_txn"],
        )
    if emitter:
        emitter.emit(
            "openai_call_completed",
            stage=active_purpose,
            node_name=active_purpose,
            status="completed",
            summary=f"Structured model call completed for {active_purpose} in {duration_ms} ms.",
            input_reference=active_input_reference,
            output_reference=f"schema:{schema.__name__}",
            provider=active_config.provider,
            model=active_config.model,
            model_route=active_config.model_route,
            openai_used=active_config.provider == "openai",
            tool_calls=[
                {
                    "tool_or_endpoint": "Responses API /responses",
                    "purpose": active_purpose,
                    "duration_ms": duration_ms,
                    "status": "completed",
                    "token_usage": token_usage,
                }
            ],
            masked_fields=["customer_id", "contract_id", "opportunity_id", "bank_txn"],
        )
    return result
