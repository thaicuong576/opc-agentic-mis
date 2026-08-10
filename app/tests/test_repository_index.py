from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_repository_map_indexes_live_entrypoints_and_team_pack() -> None:
    content = (ROOT / "REPOSITORY_MAP.md").read_text(encoding="utf-8")

    for path in [
        "Dockerfile",
        "docker-compose.yml",
        "app/scripts/run.ps1",
        "app/run.ps1",
        "data/MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
    ]:
        assert path in content
        assert (ROOT / path).exists()

    assert "## Canonical commands" in content
    assert "## Current-to-target map" in content
    assert "## Migration invariants" in content

