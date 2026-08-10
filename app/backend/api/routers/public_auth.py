import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.api.paths import FRONTEND_ROOT
from backend.api.dependencies import workbook_path
from opc_mis.access_control import LoginResult, access_configuration_ready, access_control_enabled, authenticate_credentials, require_viewer
from opc_mis.llm_provider import load_provider_config
from opc_mis.persistence import get_persistence_store


router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.get("/")
def index():
    return FileResponse(FRONTEND_ROOT / "login.html")


@router.get("/app")
def dashboard_app():
    return FileResponse(FRONTEND_ROOT / "founder_decision_workspace.html")


@router.post("/auth/login", response_model=LoginResult)
def login(request: LoginRequest) -> LoginResult:
    if not access_control_enabled():
        return LoginResult(access_token="local-development", role="admin", subject="local-development")
    result = authenticate_credentials(request.username, request.password)
    if result is None:
        raise HTTPException(status_code=401, detail={"error_code": "INVALID_CREDENTIALS", "user_safe_message": "Tên đăng nhập hoặc mật khẩu không đúng."})
    return result


@router.get("/auth/me")
def auth_me(principal=Depends(require_viewer)) -> dict[str, str]:
    return principal.model_dump()


@router.get("/health")
def health() -> dict[str, Any]:
    path = workbook_path()
    persistence_backend = os.getenv("PERSISTENCE_BACKEND", "sqlite").strip().lower() or "sqlite"
    persistence_ready = False
    persistence_schema_version = None
    persistence_message = "Persistence runtime is not ready."
    try:
        store = get_persistence_store()
        persistence_status = store.healthcheck() if hasattr(store, "healthcheck") else {"ready": True}
        persistence_ready = bool(persistence_status.get("ready"))
        persistence_schema_version = persistence_status.get("schema_version")
        persistence_message = "Persistence runtime and schema are ready." if persistence_ready else "Persistence schema validation failed."
    except Exception:
        persistence_message = "Persistence runtime could not be initialized."
    auth_ready = access_configuration_ready()
    demo_mode = os.getenv("DEMO_MODE", "false").strip().lower() == "true"
    try:
        config = load_provider_config()
    except ValueError as error:
        configured_provider = os.getenv("LLM_PROVIDER", "openai").strip().lower() or "openai"
        return {
            "status": "ok", "workbook_loaded": path.exists(), "provider_ready": False,
            "provider": configured_provider, "model": None, "provider_message": str(error),
            "workbook_path": str(path), "persistence_backend": persistence_backend,
            "persistence_ready": persistence_ready, "persistence_schema_version": persistence_schema_version,
            "persistence_message": persistence_message, "access_control_enabled": access_control_enabled(),
            "auth_ready": auth_ready, "demo_mode": demo_mode,
        }
    provider_ready = bool(config.api_key and config.model and config.base_url)
    if provider_ready:
        provider_label = "OpenAI" if config.provider == "openai" else config.provider.title()
        provider_message = f"{provider_label} runtime is ready."
    elif config.provider == "openai":
        provider_message = "OpenAI runtime is not ready: OPENAI_API_KEY is missing."
    else:
        provider_message = f"{config.provider.title()} runtime is not ready: API key is missing."
    return {
        "status": "ok", "workbook_loaded": path.exists(), "provider_ready": provider_ready,
        "provider": config.provider, "model": config.model, "provider_message": provider_message,
        "workbook_path": str(path), "persistence_backend": persistence_backend,
        "persistence_ready": persistence_ready, "persistence_schema_version": persistence_schema_version,
        "persistence_message": persistence_message, "access_control_enabled": access_control_enabled(),
        "auth_ready": auth_ready, "demo_mode": demo_mode,
    }
