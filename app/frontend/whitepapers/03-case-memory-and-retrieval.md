# Case Memory & Team Pack Retrieval

> **Mục đích.** LLM API là stateless; memory đáng tin cậy của hệ thống nằm ở persistence layer. OPC dùng `CASE-*` làm identity lâu dài, lưu lineage theo revision/run/artifact và hydrate đúng context có quyền cho mỗi lần workflow chạy.

## 1. Bốn mục tiêu của persistence

1. **Continuity** — mở lại đúng hồ sơ bằng `case_id`.
2. **Lineage** — biết run, revision, artefact và report sinh từ nguồn nào.
3. **Audit** — replay event, masking decision, tool/API metadata và Founder action.
4. **Revision** — tạo V1/V2/V3, lưu delta fact và phân tích before/after.

Database phục vụ vòng đời case và decision trace. Model không được phép query database tùy ý hoặc mang context của case này sang case khác.

## 2. Identity model

```mermaid
flowchart LR
    A[CASE ID] --> B[Revision V1 / V2 / V3]
    A --> C[Workflow Run]
    B --> D[Agent Artifacts]
    C --> E[Semantic Events]
    C --> F[Decision Report]
    A --> G[Security Redaction Version]
    F --> H[Founder Approval Action]
```

| Identity | Ý nghĩa |
|---|---|
| `case_id` | Khoá lâu dài của hồ sơ; không phụ thuộc customer/contract id có thể thay đổi hoặc bị mask. |
| `revision_id` | Snapshot fact của V1/V2/V3 và parent revision. |
| `run_id` | Một lần workflow thực thi trên revision xác định. |
| `artifact_id` | Output typed của Finance/Risk/Decision dùng cho A2A handoff. |
| `decision_version` | Report Founder có thể chuyển tab để xem lại. |

## 3. Agent stateless, workflow có memory

```mermaid
flowchart LR
    A[Founder mở Case] --> B[Persistence query]
    B --> C[Confirmed intake]
    B --> D[Fact snapshot + deltas]
    B --> E[Validated parent artifacts]
    B --> F[Governance + approval history]
    C --> G[Context hydrator]
    D --> G
    E --> G
    F --> G
    G --> H[Bounded agent run]
    H --> I[New events + artifact + report]
```

Context hydrator biết agent hiện tại, case, revision và scope tool. Nó dựng một input contract tối thiểu thay vì copy toàn bộ lịch sử vào prompt. Đây là memory harness: traceable, permissioned và replayable.

## 4. Data model đã dùng trong runtime

| Layer | Records | Vai trò |
|---|---|---|
| Case | `cases`, `case_documents` | Danh tính hồ sơ, document metadata, extracted evidence và hash. |
| Intake | `intake_drafts`, `confirmed_intakes` | Bản normalized draft, evidence map, correction và trạng thái xác nhận. |
| Security | `security_redaction_versions` | Policy snapshot, redaction state, masked metadata và token mapping private. |
| Run | `workflow_runs`, `workflow_events`, `api_calls` | Trạng thái run, semantic/technical trace và provider metadata. |
| Agent | `agent_outputs`, `agent_artifacts` | Public output và typed artefact cho handoff. |
| Decision | `decision_cards`, `decision_reports`, `approval_actions` | Recommendation, report version và HITL action. |
| Revision | `case_revisions`, `case_fact_snapshots`, `case_fact_deltas` | V1/V2/V3 và before/after fact. |
| Conversation | `revision_conversations`, `revision_conversation_messages` | Trao đổi Founder ↔ Decision Agent khi yêu cầu điều chỉnh. |
| Governance | `governance_rule_sets`, `audit_events` | Policy snapshot và audit trail append-only. |

`case_id` là foreign key logic xuyên suốt. Mỗi revision và run giữ liên kết tới artefact/report tương ứng, nên hành động trong một case có thể được truy vết mà không trộn với case khác.

## 5. Versioning và immutable artifacts

Khi founder upload evidence mới hoặc xác nhận crisis fact, backend tạo revision mới thay vì ghi đè V1. Revision mới có parent revision, snapshot fact và deltas có `before`, `after`, unit, source refs.

Artefact được versioned theo `kind`, `case_id`, `revision_id`, `run_id` và `supersedes_artifact_id`. Điều này giúp dashboard nói chính xác thay đổi nào là do payment delay, cost change hay scope change — không phải chỉ so sánh hai đoạn prose.

## 6. Team Pack retrieval

Team Pack là nguồn nghiệp vụ read-only. Runtime dùng `WorkbookRepository` để nạp workbook bất biến và `workspace_adapter` để chuyển các record đã match vào typed workspace của từng agent.

```mermaid
flowchart LR
    A[Team Pack XLSX] --> B[WorkbookRepository]
    B --> C[CasePackage matcher]
    C --> D[Workspace adapter]
    D --> E[Finance workspace]
    D --> F[Risk workspace]
    D --> G[Decision workspace]
```

Ba nguyên tắc retrieval:

- **Read-only source:** agent không sửa Team Pack.
- **Exact-case match:** customer, contract, order, period và record scope được đối chiếu theo key nghiệp vụ; không dùng similarity search cho đường quyết định.
- **Citation-preserving:** context trả về record reference để assessment/report có thể truy về đúng Team Pack source.

## 7. Database deployment và backup

Finals runtime dùng SQLite isolation cho deployment đơn instance. Health contract kiểm tra integrity, schema version, bảng/cột bắt buộc, Team Pack và access control trước khi app nhận traffic.

Migrate runtime có ba nguyên tắc:

1. Tạo backup nhất quán trước khi thay schema.
2. Chạy migration idempotent và kiểm `PRAGMA quick_check`.
3. Không thay volume/DB của bản semifinal; finals có runtime volume và document storage riêng.

Supabase/Postgres adapter và migration được hỗ trợ cho môi trường có concurrency cao hơn. Secret service role chỉ nằm ở backend secret store; document bucket và runtime export luôn private.

## 8. Truy vết một kết luận

Khi BGK hỏi một số liệu xuất hiện ở Decision Report, đường truy vết chuẩn là:

```text
Decision Report citation
  → Finance/Risk Assessment
  → artifact_id + evidence_refs
  → Team Pack record hoặc dossier evidence block
  → document hash / source locator
```

Khi hỏi một workflow action, đường truy vết là:

```text
Case ID → Revision → Run ID → event sequence → tool result → artifact → Founder action
```

Hai đường này tạo thành case memory có thể kiểm tra: vừa trả lời được “hệ thống dựa vào đâu”, vừa trả lời được “hệ thống đã làm gì”.
