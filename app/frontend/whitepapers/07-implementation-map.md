# Implementation Map

> Tài liệu tham chiếu khi cần đi từ một claim trên UI đến code, test hoặc artefact tương ứng. Các đường dẫn tính từ repository root.

## 1. Graph & orchestration

| Claim | Module chính | Evidence kỹ thuật |
|---|---|---|
| Workflow state graph | `app/backend/core/opc_mis/graph.py` | Nodes, conditional edges và terminal routes. |
| A2A handoff contract | `app/backend/core/opc_mis/workflow_contract.py` | Required/produced artifact, `artifact_id`, `evidence_refs`. |
| Typed artifacts | `app/backend/core/opc_mis/artifacts.py` | FinanceAssessment, RiskAssessment, DecisionDraft. |
| Founder Gate | `app/backend/core/opc_mis/approval_gate.py` | Deterministic HITL evaluation. |

## 2. Agent modules

| Agent | Production wrapper | Input / tool loop | Tools |
|---|---|---|---|
| Data & Finance | `agents/finance/production.py` | `agents/finance/input_assembler.py`, `agents/finance/live_loop.py` | `agents/finance/tools.py` |
| Risk & Compliance | `agents/risk/production.py` | `agents/risk/input_assembler.py`, `agents/risk/live_loop.py` | `agents/risk/tools.py` |
| Decision & Partner | `agents/decision/production.py` | `agents/decision/input_assembler.py`, `agents/decision/live_loop.py` | Decision controls + report authoring. |

Search anchors để trình diễn nhanh:

```text
run_project_cashflow
run_risk_controls
run_decision_controls
artifact_id
evidence_refs
StateGraph
```

## 3. Finance, risk và decision controls

| Capability | Module |
|---|---|
| Workspace adapters / Team Pack drivers | `app/backend/core/opc_mis/workspace_adapter.py` |
| Cashflow calculator | Finance tools và domain calculator modules |
| Seven-rule scoring | `app/backend/core/opc_mis/decision_scoring.py` |
| Confidence evaluation | `app/backend/core/opc_mis/decision_confidence.py` |
| Decision report projection | `app/backend/core/opc_mis/decision_reporting.py` |
| Before/after comparison | `app/backend/core/opc_mis/decision_comparison.py` |

## 4. Data masking & normalization

| Claim | Module |
|---|---|
| Security Review, policy redaction | `app/backend/core/opc_mis/security_review.py` |
| Safe intake schema | `app/backend/core/opc_mis/contracts.py` |
| Structured normalization + canonicalization | `app/backend/core/opc_mis/intake_normalization.py` |
| Provider structured output | `app/backend/core/opc_mis/llm_provider.py` |
| Internal Qwen detector service | `app/backend/api/qwen_detector.py` |
| API security boundary | `app/backend/api/app.py` |

Search anchors:

```text
SafeEvidenceBlock
SafeBusinessContext
build_security_review
_qwen_visible_text
token_mapping
_canonicalize_candidate
```

## 5. Persistence, revision & audit

| Capability | Module |
|---|---|
| SQLite schema / case store | `app/backend/core/opc_mis/persistence.py` |
| Case revision + fact delta | `app/backend/core/opc_mis/case_revisions.py` |
| Revision workflow | Revision controllers and API routes in `backend/api/app.py` |
| Governance versions | `app/backend/core/opc_mis/governance.py` |
| Audit events | `app/backend/core/opc_mis/audit.py` |
| Supabase migrations | `app/infra/supabase/migrations/` |

## 6. Frontend evidence surfaces

| Surface | Source |
|---|---|
| Agent workflow terminal/transcript | `app/frontend/rooms/agent-workflow-console.js` |
| Decision report/dashboard | `app/frontend/rooms/decision-report-room.js` |
| Input, security review and extraction | `app/frontend/rooms/input-data-room.js` |
| Revision composer | `app/frontend/rooms/revision-composer.js` |
| Audit Log | `app/frontend/rooms/audit-log-room.js` |
| Documentation hub | `app/frontend/rooms/product-docs-room.js` |

## 7. Verification strategy

Code is paired with targeted regression tests in `app/tests/`. Nhóm test có thể tìm theo các prefix:

- `test_finance_*`, `test_risk_*`, `test_decision_*`;
- `test_security_review.py`, `test_masking.py`, `test_normalization_*`;
- `test_workflow_contract.py`, `test_graph_routes.py`;
- `test_case_revisions.py`, `test_revision_workflow.py`;
- `test_*dashboard*`, `test_*report*`, `test_*activity*`.

Trong demo/Q&A, đường chứng minh nên đi theo:

```text
UI claim → runtime event → artifact id → evidence reference → source module / test
```

Đây là cách nối một màn hình trực quan với hệ thống kiểm soát và bằng chứng kỹ thuật đứng phía sau.
