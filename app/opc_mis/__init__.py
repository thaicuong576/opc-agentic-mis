from pathlib import Path

# Compatibility package for callers that import from the app root.
# Domain source remains exclusively under ``backend/core/opc_mis``.
__path__ = [
    str(Path(__file__).resolve().parent.parent / "backend" / "core" / "opc_mis")
]

__all__ = [
    "contracts",
    "repository",
    "matching",
    "package_builder",
    "approval_gate",
    "graph",
    "llm_agents",
    "llm_provider",
    "run_case",
]
