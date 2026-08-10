from __future__ import annotations

import hmac
import os
from typing import Literal

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel

AccessRole = Literal["admin", "judge_viewer"]


class AccessPrincipal(BaseModel):
    subject: str
    role: AccessRole


class LoginResult(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: AccessRole
    subject: str


def access_control_enabled() -> bool:
    return os.getenv("OPC_ACCESS_CONTROL_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def demo_short_passwords_allowed() -> bool:
    """Permit the documented three-character credentials only for a demo host.

    This is deliberately opt-in: shared deployments keep the eight-character
    minimum unless their operator explicitly enables the demo override.
    """

    return os.getenv("OPC_ALLOW_DEMO_SHORT_PASSWORDS", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def access_configuration_ready() -> bool:
    """Return whether a shared deployment has usable, non-demo credentials."""

    if not access_control_enabled():
        return True
    admin_username = os.getenv("OPC_ADMIN_USERNAME", "")
    viewer_username = os.getenv("OPC_JUDGE_VIEWER_USERNAME", "")
    admin_password = os.getenv("OPC_ADMIN_PASSWORD", "")
    viewer_password = os.getenv("OPC_JUDGE_VIEWER_PASSWORD", "")
    admin_token = os.getenv("OPC_ADMIN_TOKEN", "")
    viewer_token = os.getenv("OPC_JUDGE_VIEWER_TOKEN", "")
    required = (
        admin_username,
        admin_password,
        admin_token,
        viewer_username,
        viewer_password,
        viewer_token,
    )
    if not all(value.strip() for value in required):
        return False
    if any(
        value.strip().lower().startswith(("replace-", "change-", "example-"))
        for value in required
    ):
        return False
    allow_demo_short_passwords = demo_short_passwords_allowed()
    minimum_password_length = 3 if allow_demo_short_passwords else 8
    tokens = (admin_token, viewer_token)
    return (
        admin_username != viewer_username
        and len(admin_password) >= minimum_password_length
        and len(viewer_password) >= minimum_password_length
        and len(admin_token) >= 32
        and len(viewer_token) >= 32
        and len(set(tokens)) == len(tokens)
        and admin_token not in {admin_password, viewer_password}
        and viewer_token not in {admin_password, viewer_password}
        and (allow_demo_short_passwords or admin_password != viewer_password)
    )


def _bearer_token(authorization: str | None) -> str:
    if not authorization:
        return ""
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def authenticate_credentials(username: str, password: str) -> LoginResult | None:
    configured = (
        (
            os.getenv("OPC_ADMIN_USERNAME", ""),
            os.getenv("OPC_ADMIN_PASSWORD", ""),
            os.getenv("OPC_ADMIN_TOKEN", ""),
            "admin",
            "opc-admin",
        ),
        (
            os.getenv("OPC_JUDGE_VIEWER_USERNAME", ""),
            os.getenv("OPC_JUDGE_VIEWER_PASSWORD", ""),
            os.getenv("OPC_JUDGE_VIEWER_TOKEN", ""),
            "judge_viewer",
            "judge-viewer",
        ),
    )
    for expected_user, expected_password, token, role, subject in configured:
        if (
            expected_user
            and expected_password
            and token
            and hmac.compare_digest(expected_user, username)
            and hmac.compare_digest(expected_password, password)
        ):
            return LoginResult(
                access_token=token,
                role=role,  # type: ignore[arg-type]
                subject=subject,
            )
    return None


def current_principal(authorization: str | None = Header(default=None)) -> AccessPrincipal:
    if not access_control_enabled():
        return AccessPrincipal(subject="local-development", role="admin")

    token = _bearer_token(authorization)
    configured = (
        (os.getenv("OPC_ADMIN_TOKEN", ""), "admin", "opc-admin"),
        (os.getenv("OPC_JUDGE_VIEWER_TOKEN", ""), "judge_viewer", "judge-viewer"),
    )
    for expected, role, subject in configured:
        if expected and token and hmac.compare_digest(expected, token):
            return AccessPrincipal(subject=subject, role=role)  # type: ignore[arg-type]

    raise HTTPException(
        status_code=401,
        detail={
            "error_code": "AUTHENTICATION_REQUIRED",
            "user_safe_message": "Cần đăng nhập để truy cập ứng dụng.",
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_admin(
    principal: AccessPrincipal = Depends(current_principal),
) -> AccessPrincipal:
    if principal.role != "admin":
        raise HTTPException(
            status_code=403,
            detail={
                "error_code": "ADMIN_ACCESS_REQUIRED",
                "user_safe_message": "Tài khoản chỉ có quyền xem, không thể thay đổi hồ sơ.",
            },
        )
    return principal


def require_viewer(
    principal: AccessPrincipal = Depends(current_principal),
) -> AccessPrincipal:
    return principal
