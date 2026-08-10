"""Canonical test seams for API integration tests.

This module deliberately exposes only the current application composition and
service seams; it is not a compatibility layer for the removed demo app.
"""

from __future__ import annotations

import time

from backend.api.app import app
from backend.api.dependencies import workbook_path
from backend.api.paths import DEFAULT_WORKBOOK_PATH
from backend.api.services.case_storage import document_storage_root
from backend.api.services.workflow_execution import (
    RunCaseRequest,
    execute_run as run_case,
    persisted_upload_revision_candidate,
    providers,
)
from backend.api.services.runtime_state import RUN_EVENTS, RUN_TRACE_IDS
from opc_mis.access_control import require_admin
from opc_mis.graph import AgentBundle
from opc_mis.persistence import get_persistence_store

__all__ = [
    "AgentBundle", "DEFAULT_WORKBOOK_PATH", "RUN_EVENTS",
    "RUN_TRACE_IDS", "RunCaseRequest", "app", "document_storage_root",
    "get_persistence_store", "persisted_upload_revision_candidate", "providers",
    "require_admin", "run_case", "time", "workbook_path",
]
