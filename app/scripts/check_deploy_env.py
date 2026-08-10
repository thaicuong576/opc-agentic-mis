"""Fail-fast validation for the container deployment contract."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from opc_mis.access_control import (
    access_configuration_ready,
    access_control_enabled,
)
from opc_mis.llm_provider import load_provider_config
from opc_mis.persistence import get_persistence_store


def deployment_status() -> dict[str, Any]:
    errors: list[str] = []
    workbook = Path(os.getenv("OPC_WORKBOOK_PATH", "")).resolve()
    if not workbook.is_file():
        errors.append("OPC_WORKBOOK_PATH does not point to the bundled Team Pack.")

    try:
        provider = load_provider_config()
        provider_ready = bool(provider.api_key and provider.model and provider.base_url)
        provider_name = provider.provider
    except ValueError:
        provider_ready = False
        provider_name = os.getenv("LLM_PROVIDER", "openai").strip().lower()
    if provider_name != "openai":
        errors.append(
            "The VPS release requires LLM_PROVIDER=openai; MiniMax is local-only."
        )
    if not provider_ready:
        errors.append("The selected LLM provider is missing a key, model, or base URL.")

    if not access_control_enabled():
        errors.append("OPC_ACCESS_CONTROL_ENABLED must be true on the VPS.")
    if not access_configuration_ready():
        errors.append(
            "Admin/Judge credentials must be unique, non-placeholder values; "
            "passwords require 8+ characters (or explicit demo override) and bearer tokens require 32+ characters."
        )

    persistence_backend = (
        os.getenv("PERSISTENCE_BACKEND", "sqlite").strip().lower() or "sqlite"
    )
    if persistence_backend not in {"sqlite", "supabase"}:
        errors.append("PERSISTENCE_BACKEND must be sqlite or supabase.")
    persistence_ready = False
    if not errors or persistence_backend in {"sqlite", "supabase"}:
        try:
            store = get_persistence_store()
            persistence_status = (
                store.healthcheck()
                if hasattr(store, "healthcheck")
                else {"ready": True}
            )
            persistence_ready = bool(persistence_status.get("ready"))
        except Exception:
            persistence_ready = False
    if not persistence_ready:
        errors.append(
            "Persistence could not be opened or does not match the required schema."
        )

    return {
        "ready": not errors,
        "provider": provider_name,
        "provider_ready": provider_ready,
        "workbook_ready": workbook.is_file(),
        "access_control_enabled": access_control_enabled(),
        "auth_ready": access_configuration_ready(),
        "persistence_backend": persistence_backend,
        "persistence_ready": persistence_ready,
        "errors": errors,
    }


def main() -> int:
    result = deployment_status()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
