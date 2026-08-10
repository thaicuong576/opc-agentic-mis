import importlib
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parents[1]


def test_target_structure_and_public_entrypoints_exist():
    expected = [
        "backend/api/app.py",
        "backend/core/opc_mis",
        "frontend/login.html",
        "frontend/founder_decision_workspace.html",
        "frontend/rooms/overview-room.js",
        "frontend/rooms/input-data-room.js",
        "frontend/rooms/agent-workflow-room.js",
        "frontend/styles/rooms/overview-room.css",
        "frontend/styles/rooms/input-data-room.css",
        "frontend/styles/rooms/agent-workflow-room.css",
        "runtime/db",
        "runtime/documents",
        "runtime/exports",
        "infra/supabase/migrations/001_opc_mis_runtime.sql",
        "scripts/run.ps1",
        "run.ps1",
    ]

    assert all((APP_ROOT / path).exists() for path in expected)
    assert not (APP_ROOT / "data").exists()


def test_canonical_app_is_the_only_application_entrypoint():
    canonical_module = importlib.import_module("backend.api.app")

    assert canonical_module.app.title == "OPC MIS Live App"
    assert not (APP_ROOT / "api.py").exists()
    assert not (APP_ROOT / "backend" / "api" / "api.py").exists()


def test_public_and_auth_endpoints_are_owned_by_public_auth_router():
    from backend.api.routers.public_auth import router

    owners = {route.path: route.endpoint.__module__ for route in router.routes}

    assert owners == {
        "/": "backend.api.routers.public_auth",
        "/app": "backend.api.routers.public_auth",
        "/auth/login": "backend.api.routers.public_auth",
        "/auth/me": "backend.api.routers.public_auth",
        "/health": "backend.api.routers.public_auth",
    }


def test_configuration_endpoints_are_owned_by_configuration_router():
    from backend.api.routers.configuration import router

    assert {
        route.path: route.endpoint.__module__
        for route in router.routes
    } == {
        "/configuration/governance-rules": "backend.api.routers.configuration",
        "/configuration/governance-rules/validate": "backend.api.routers.configuration",
        "/configuration/governance-rules/versions": "backend.api.routers.configuration",
        "/configuration/financial-partners": "backend.api.routers.configuration",
    }


def test_audit_endpoints_are_owned_by_audit_router():
    from backend.api.routers.audit import router

    assert {
        route.path: route.endpoint.__module__
        for route in router.routes
    } == {
        "/audit-events": "backend.api.routers.audit",
        "/audit-events/export": "backend.api.routers.audit",
        "/audit-events/{audit_event_id}": "backend.api.routers.audit",
    }


def test_persisted_case_endpoints_are_owned_by_cases_router():
    from backend.api.routers.cases import router

    routes = {
        (route.path, next(iter(route.methods - {"HEAD"}))): route.endpoint.__module__
        for route in router.routes
    }
    assert {
        ("/cases", "GET"): "backend.api.routers.cases",
        ("/cases", "POST"): "backend.api.routers.cases",
        ("/cases/{case_id}", "DELETE"): "backend.api.routers.cases",
    }.items() <= routes.items()


def test_canonical_app_has_no_data_backed_demo_or_rehearsal_routes():
    from backend.api.app import app

    paths = set(app.openapi()["paths"])

    assert "/api/dev/finance-rehearsal" not in paths


def test_run_event_endpoint_is_owned_by_runs_router():
    from backend.api.routers.runs import router

    assert {
        route.path: route.endpoint.__module__
        for route in router.routes
    } == {
        "/runs/{run_id}/events": "backend.api.routers.runs",
        "/runs/{run_id}": "backend.api.routers.runs",
        "/runs/{run_id}/runtime-log": "backend.api.routers.runs",
        "/runs/{run_id}/runtime-log.txt": "backend.api.routers.runs",
    }


def test_document_endpoints_are_owned_by_documents_router():
    from backend.api.routers.documents import router

    routes = {
        (route.path, next(iter(route.methods - {"HEAD"}))): route.endpoint.__module__
        for route in router.routes
    }
    assert {
        ("/cases/{case_id}/documents", "POST"): "backend.api.routers.documents",
        ("/cases/{case_id}/documents", "GET"): "backend.api.routers.documents",
        ("/cases/{case_id}/documents/{document_id}/extraction", "GET"): "backend.api.routers.documents",
        ("/cases/{case_id}/documents/{document_id}/original", "GET"): "backend.api.routers.documents",
    }.items() <= routes.items()


def test_security_review_endpoints_are_owned_by_security_review_router():
    from backend.api.routers.security_review import router

    routes = {
        (route.path, next(iter(route.methods - {"HEAD"}))): route.endpoint.__module__
        for route in router.routes
    }
    assert {
        ("/cases/{case_id}/security-review", "GET"): "backend.api.routers.security_review",
        ("/cases/{case_id}/security-review/redactions", "POST"): "backend.api.routers.security_review",
        ("/cases/{case_id}/security-review/redaction-previews", "POST"): "backend.api.routers.security_review",
        ("/cases/{case_id}/security-review/redactions/by-text", "POST"): "backend.api.routers.security_review",
        ("/cases/{case_id}/security-review/confirm", "POST"): "backend.api.routers.security_review",
        ("/cases/{case_id}/security-review/defer", "POST"): "backend.api.routers.security_review",
    }.items() <= routes.items()


def test_revision_read_endpoints_are_owned_by_revisions_router():
    from backend.api.routers.revisions import router

    routes = {
        (route.path, next(iter(route.methods - {"HEAD"}))): route.endpoint.__module__
        for route in router.routes
    }
    assert {
        ("/cases/{case_id}/revisions", "GET"): "backend.api.routers.revisions",
        ("/cases/{case_id}/revisions/{revision_id}", "GET"): "backend.api.routers.revisions",
        ("/cases/{case_id}/decision-reports", "GET"): "backend.api.routers.revisions",
        ("/cases/{case_id}/decision-reports/{decision_version}", "GET"): "backend.api.routers.revisions",
    }.items() <= routes.items()


def test_default_runtime_paths_use_new_structure(monkeypatch):
    from backend.api import test_support as api
    from opc_mis.persistence import default_database_path

    monkeypatch.delenv("OPC_DOCUMENT_STORAGE_PATH", raising=False)
    monkeypatch.delenv("OPC_RUNTIME_DB_PATH", raising=False)

    assert api.document_storage_root() == (
        APP_ROOT / "runtime" / "documents" / "case-documents"
    )
    assert default_database_path() == APP_ROOT / "runtime" / "db" / "opc_mis.db"


def test_relative_runtime_paths_are_anchored_to_app_root(monkeypatch):
    from backend.api import test_support as api
    from opc_mis.persistence import default_database_path

    monkeypatch.setenv("OPC_RUNTIME_DB_PATH", "runtime/db/opc_mis.db")
    monkeypatch.setenv(
        "OPC_DOCUMENT_STORAGE_PATH",
        "runtime/documents/case-documents",
    )

    assert default_database_path() == APP_ROOT / "runtime" / "db" / "opc_mis.db"
    assert api.document_storage_root() == (
        APP_ROOT / "runtime" / "documents" / "case-documents"
    )
