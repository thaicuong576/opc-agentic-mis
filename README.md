# MIS Talent Finals â€” Agentic MIS Decision Workspace

> The competition port behind a national MIS Talent champion project.

This repository is both a technical implementation and a post-competition
recap. It shows how an agentic decision system can move from messy business
documents to a governed, evidence-backed decision that a Founder can review,
challenge, approve, revise, and audit.

![Decision workflow](assets/workflow-orchestration.png)

## The competition story

The live case follows **LiÃªn hiá»‡p HTX Xanh (CUS-005)** and **CON-004**: a
cooperative-network rollout across 20 provinces.

- Contract value: **4.2B VND**
- Financial need: **CR-002**, a 420M VND performance bond requiring human approval
- Operational warning: **AL-003**, a 20-province rollout may exceed the current contractor capacity
- Input pack: six source files across TXT, PDF, DOCX, XLSX, CSV, and Markdown
- Crisis Card: a payment expected in August 2026 moves to October 2026 without changing total contract value

The system turns that scenario into a versioned Decision Report. The final
demonstration shows V1, a crisis-triggered selective rerun, and V2 with
before/after rationale and traceable evidence.

## What the system does

The workflow is deliberately more than a single LLM call:

1. Ingest documents and extract Evidence Blocks with source references.
2. Run deterministic masking and an optional self-hosted Qwen detector.
3. Let the Founder review and confirm the safe payload.
4. Use OpenAI to normalize the confirmed intake into typed structures.
5. Resolve entities and enforce an Evidence Gate.
6. Run the three bounded agents in sequence:
   **Data & Finance â†’ Risk & Compliance â†’ Decision & Partner**.
7. Apply seven Governance Rules, calculate Decision Score and Recommendation Confidence.
8. Stop at a Founder Approval Gate when the case needs a human decision.
9. Persist version lineage, runtime trace, and a submission-safe audit export.

## Product walkthrough

### 1. Start from real evidence

The Founder uploads the six-file case pack. Files remain linked to their source
locations while the backend turns them into evidence that later conclusions can
cite.

![Input Data workspace](assets/input-data.png)

### 2. Protect the external boundary

The original document view and the safe view are intentionally separate.
Rule-based detection and the optional Qwen detector propose sensitive spans;
the backend validates them, and the Founder confirms the redaction version
before any external normalization call.

![Founder Security Review](assets/security-review.png)

### 3. Make agent handoffs visible

Each agent receives a bounded CasePackage and produces a typed artifact for the
next stage. The console shows the handoff, tool calls, evidence counts, and
safe runtime events without exposing private chain-of-thought.

![Agent Workflow console](assets/agent-workflow.png)

### 4. Explain the decision

The Decision Report shows the recommendation, seven-rule score, cashflow
pressure, risk level, funding need, partner options, and the evidence behind
each conclusion. A high-impact financial condition places the case at the
Founder Gate instead of silently auto-approving it.

![Decision Report V1](assets/decision-report-v1.png)

### 5. Handle change as a fact delta

The Crisis Card is not a direct dashboard edit. The Founder confirms a
structured `payment_change` fact delta, and the Revision Router identifies the
first affected stage.

![Crisis Card revision dialog](assets/crisis-card.png)

For this case, only **Finance â†’ Risk â†’ Decision** reruns. Intake, masking, and
normalization remain unchanged; V1 artifacts are preserved and V2 is linked
back to its parent.

![Decision Report V2 / before-after](assets/decision-report-v2.png)

### 6. Keep the trail reviewable

Every run carries a Case ID, Run ID, Trace ID, Security Review version, agent
handoffs, Founder action, and Decision Report version. Runtime exports contain
safe metadata rather than raw document text, credentials, or token mappings.

![Audit Log](assets/audit-log.png)

## Design decisions

<details>
<summary>Full data-boundary architecture</summary>

![Full data-boundary architecture](assets/architecture-data-boundaries.png)

</details>

The central boundary is simple:

- **Backend** owns policy, calculations, masking validation, persistence,
  access control, version lineage, and safe failure.
- **Qwen (self-hosted, optional)** proposes sensitive spans; it does not decide
  what may leave the internal boundary.
- **OpenAI** normalizes and explains already-controlled data using structured
  outputs.
- **Agents** are bounded by allowed tools, schemas, evidence scope, and
  handoff contracts.
- **Founder** confirms sensitive-data handling, intake, revisions, and
  high-impact decisions.

Safe failure is a first-class result: unmatched entities, missing evidence,
provider/schema errors, low confidence, and governance breaches stop or route
to human review instead of becoming confident-looking output.

## Repository layout

- `app/backend/api/` â€” FastAPI composition, routers, and application services
- `app/backend/core/opc_mis/` â€” domain contracts, agents, workflow,
  persistence, masking, and provider routing
- `app/frontend/` â€” Founder workspace and static assets
- `app/tests/` â€” unit, contract, integration, and UI-semantic tests
- `data/` â€” bundled Team Pack workbook
- `app/infra/supabase/` â€” optional managed-persistence migrations
- `Dockerfile` / `docker-compose.yml` â€” reproducible container deployment
- `app/runtime/` â€” local SQLite/documents/exports; intentionally ignored by Git

## Run locally

From the repository root:

```powershell
Copy-Item .env.example .env
# Fill provider and access-control values in .env
.\app\run.ps1 -NoBrowser -Port 8010
```

The bundled Team Pack is loaded from
`data/MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx`.

For direct development:

```powershell
cd app
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
..\.venv\Scripts\python.exe -m uvicorn backend.api.app:app
```

Run tests from `app/` so `pytest.ini` configures the import paths:

```powershell
..\.venv\Scripts\python.exe -m pytest -q
```

## Limitations

This is a competition-grade prototype, not a production banking system. It
does not yet provide OCR for scanned PDFs, live bank APIs, automatic email
ingestion, enterprise MFA/KMS/token-vault controls, malware scanning,
penetration testing, disaster recovery, retention policy automation, or model
drift monitoring. Supabase deployment also requires applying the migrations and
configuring real credentials.

## License

MIT. See [LICENSE](LICENSE).

