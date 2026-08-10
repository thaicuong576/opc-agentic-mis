import pytest


@pytest.fixture(autouse=True)
def disable_access_control_by_default(monkeypatch):
    """Keep demo tests independent from the developer or deployment .env."""
    monkeypatch.setenv("OPC_ACCESS_CONTROL_ENABLED", "false")
