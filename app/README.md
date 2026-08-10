# Application package

The canonical application lives here. The repository-level
[README](../README.md) is the public project story and quickstart.

## Layout

- `backend/api/` â€” FastAPI composition, routers, and application services
- `backend/core/opc_mis/` â€” domain contracts, agents, workflow, persistence,
  masking, and provider routing
- `frontend/` â€” Founder workspace and static assets
- `infra/supabase/` â€” optional managed-persistence migrations
- `scripts/` â€” local launcher, migration, diagnostics, and validation tools
- `tests/` â€” unit, contract, integration, and UI-semantic tests
- `runtime/` â€” local SQLite/documents/exports; intentionally ignored by Git

## Local development

From the repository root:

```powershell
Copy-Item .env.example .env
..\app\run.ps1 -NoBrowser -Port 8010
```

Or run directly from this directory:

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
..\.venv\Scripts\python.exe -m uvicorn backend.api.app:app
```

The bundled Team Pack is at
`../data/MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx`.

Run tests from this directory so `pytest.ini` can configure the Python paths:

```powershell
..\.venv\Scripts\python.exe -m pytest -q
```

Runtime data and credentials are local deployment concerns. Do not commit
`.env`, SQLite files, uploaded documents, or generated exports.

