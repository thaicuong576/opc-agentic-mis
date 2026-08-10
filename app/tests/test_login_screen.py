from pathlib import Path


LOGIN_PATH = Path(__file__).resolve().parents[1] / "frontend" / "login.html"
EXPECTED_TITLE = "OPC Agentic MIS | MIS Talent 2026 | Team Roblox"
EXPECTED_SECONDARY_BRAND = "MIS Talent 2026 - Team Roblox"


def test_login_screen_is_standalone_and_uses_existing_auth_contract():
    html = LOGIN_PATH.read_text(encoding="utf-8")

    assert 'id="login-form"' in html
    assert 'id="login-username"' in html
    assert 'id="login-password"' in html
    assert 'id="login-error"' in html
    assert 'fetch("/auth/login"' in html
    assert 'fetch("/auth/me"' in html
    assert 'window.localStorage.setItem(TOKEN_KEY, session.access_token)' in html
    assert 'window.localStorage.setItem(ROLE_KEY, session.role)' in html
    assert 'window.location.replace("/app")' in html


def test_login_screen_does_not_expose_dashboard_controls_or_case_data():
    html = LOGIN_PATH.read_text(encoding="utf-8")

    for forbidden in [
        'id="room-navigation"',
        'id="case-selector"',
        'id="run-case-button"',
        "/run-case",
        "DashboardPayload",
        "Preset cases",
    ]:
        assert forbidden not in html


def test_login_screen_uses_product_first_branding():
    html = LOGIN_PATH.read_text(encoding="utf-8")

    assert f"<title>{EXPECTED_TITLE}</title>" in html
    assert "<strong>OPC Agentic MIS</strong>" in html
    assert f"<small>{EXPECTED_SECONDARY_BRAND}</small>" in html
    assert "<strong>MIS TALENT</strong>" not in html
