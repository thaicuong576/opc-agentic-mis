from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_public_deployment_contract_is_checked_in():
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "backend.api.app:app" in compose
    assert "backend.api.app:app" in dockerfile
    assert "runtime_data" in compose


def test_env_example_does_not_ship_working_credentials():
    content = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "PASSWORD=123" not in content
    assert "TOKEN=replace-" not in content


def test_python_dependencies_are_pinned():
    requirements = (REPO_ROOT / "app" / "requirements.txt").read_text(
        encoding="utf-8"
    ).splitlines()
    assert requirements
    assert all("==" in line for line in requirements if line.strip())
