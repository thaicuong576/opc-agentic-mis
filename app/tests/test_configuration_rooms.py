from pathlib import Path


ROOT = Path(__file__).parents[1]
FRONTEND = ROOT / "frontend"


def test_sidebar_has_six_rooms_in_three_always_visible_groups() -> None:
    shell = (FRONTEND / "founder_decision_workspace.html").read_text(encoding="utf-8")
    expected = [
        ('data-room="overview"', "01"),
        ('data-room="input"', "02"),
        ('data-room="agents"', "03"),
        ('data-room="governance"', "04"),
        ('data-room="partners"', "05"),
        ('data-room="audit"', "06"),
    ]
    positions = []
    for marker, number in expected:
        assert marker in shell
        positions.append(shell.index(marker))
        assert f'class="nav-icon">{number}' in shell
    assert positions == sorted(positions)
    assert "HỒ SƠ" in shell
    assert "QUY TẮC &amp; ĐỐI TÁC" in shell
    assert "NHẬT KÝ" in shell
    assert "submenu" not in shell.lower()
    assert "accordion" not in shell.lower()


def test_configuration_rooms_are_modular_and_do_not_hardcode_catalog_records() -> None:
    for room in ("governance-rules-room", "financial-partners-room", "audit-log-room"):
        source = (FRONTEND / "rooms" / f"{room}.js").read_text(encoding="utf-8")
        styles = (FRONTEND / "styles" / "rooms" / f"{room}.css").read_text(encoding="utf-8")
        assert "fetch(" not in source
        assert "11_BANK_PRODUCTS" not in source
        assert "RR-005" not in source
        assert "window.OPCMISRooms" in source
        assert styles.strip()


def test_router_and_shared_state_own_all_six_rooms() -> None:
    router = (FRONTEND / "app" / "router.js").read_text(encoding="utf-8")
    state = (FRONTEND / "app" / "state.js").read_text(encoding="utf-8")
    api_client = (FRONTEND / "app" / "api-client.js").read_text(encoding="utf-8")
    for room in ("governance", "partners", "audit"):
        assert f"{room}:" in router
    for marker in ("governanceRules", "financialPartners", "auditEvents"):
        assert marker in state
    for endpoint in ("/configuration/governance-rules", "/configuration/financial-partners", "/audit-events"):
        assert endpoint in api_client
