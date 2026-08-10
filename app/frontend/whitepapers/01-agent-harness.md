# Ba Agent & Harness

> **Mục đích.** OPC Agentic MIS dùng ba agent chuyên môn để xử lý một hồ sơ doanh nghiệp theo chuỗi Finance → Risk → Decision. Hệ thống không xem một lần gọi LLM là một quyết định; mỗi agent hoạt động trong một harness có quyền truy cập, công cụ, control và đầu ra riêng.

## 1. Một agent gồm những lớp nào?

Một agent trong OPC là tổ hợp của sáu lớp hoạt động cùng nhau:

1. **Nhiệm vụ nghiệp vụ** — Finance, Risk hoặc Decision.
2. **Context được cấp quyền** — dossier, Team Pack và artifact phù hợp với đúng vai trò.
3. **System prompt** — vai trò, tiêu chuẩn đầu ra, điều cấm và quy tắc citation.
4. **Bounded tool loop** — model chọn hành động kế tiếp từ tool mà harness đang mở.
5. **Deterministic controls** — calculator, rule engine, schema validator và policy do backend sở hữu.
6. **Artifact và activity stream** — kết quả có cấu trúc để bàn giao, cùng log công khai để người dùng quan sát.

```mermaid
flowchart LR
    A[Context được cấp quyền] --> B[System prompt]
    B --> C[LLM chọn tool hợp lệ]
    C --> D[Backend thực thi tool]
    D --> E[Calculator / Repository / Rule engine]
    E --> F[Tool result có cấu trúc]
    F --> C
    C --> G[Artifact đã validate]
    G --> H[Handoff cho agent kế tiếp]
```

**Nguyên tắc cốt lõi:** LLM chọn bước và diễn giải; backend quyết định tool nào được gọi, phép tính nào là chính thức, rule nào được áp dụng và khi nào Founder phải phê duyệt.

## 2. Luồng workflow end-to-end

```mermaid
flowchart LR
    A[Founder tải hồ sơ] --> B[Security Review]
    B --> C[Safe normalization]
    C --> D[Evidence Gate]
    D --> E[Data & Finance Agent]
    E --> F[Risk & Compliance Agent]
    F --> G[Decision & Partner Agent]
    G --> H[Founder Approval Gate]
    H --> I[Decision Report]
```

Evidence Gate và Founder Approval Gate là **backend control nodes**, không phải agent “suy nghĩ”. Vì vậy chúng được hiển thị trong pipeline để thể hiện trạng thái nghiệp vụ, còn live terminal chỉ có ý nghĩa với ba model-backed agent.

## 3. Bounded tool loop

Mỗi vòng tool loop chỉ mở công cụ hợp lệ cho phase đang chạy. Model không được nhận một menu toàn bộ tool rồi tự do đi tắt đến kết quả cuối.

```text
phase hiện tại
  → harness mở tool hợp lệ tiếp theo
  → LLM trả public narration + structured tool call
  → backend kiểm tra tên tool và arguments
  → tool thật chạy trên nguồn dữ liệu được cấp quyền
  → kết quả có cấu trúc quay lại conversation
  → chuyển phase hoặc tạo artifact cuối
```

Các control đáng chú ý:

- `parallel_tool_calls=False`: không chấp nhận nhiều hành động nghiệp vụ đồng thời.
- Tool name và arguments được validate trước execution.
- Khi provider gọi sai phase hoặc không gọi tool, harness recovery theo bước bắt buộc kế tiếp và ghi semantic event.
- Khi output không đạt schema hoặc provider lỗi, workflow chuyển safe failure/need-more-data; không tạo số liệu hoặc artifact giả.

## 4. Data & Finance Agent

### Phạm vi đọc

- Evidence blocks từ hồ sơ đã qua Evidence Gate.
- Intake đã được Founder xác nhận.
- Team Pack context được match theo case: hợp đồng, orders, invoices, cashflow và credit profile liên quan.
- Fact changes đã được Founder xác nhận khi đang chạy revision.

### Chuỗi công cụ

| Bước | Tool | Backend thực hiện |
|---:|---|---|
| 1 | `list_submission_documents` | Liệt kê evidence Finance được phép đọc. |
| 2 | `read_submission_evidence` | Đọc từng evidence block thuộc CasePackage. |
| 3 | `retrieve_finance_team_pack_context` | Nạp Team Pack driver có reference ổn định. |
| 4 | `run_project_cashflow` | Chạy Project Cashflow Calculator deterministic. |
| 5 | `produce_finance_assessment` | Tạo Finance Assessment có schema và citation. |

### Ownership

Finance Agent diễn giải và bàn giao input cho ba rule:

- **RR-002** — cash reserve breach;
- **RR-003** — gross margin below target;
- **RR-005** — large financial decision.

Calculator là nguồn chính thức cho inflow, outflow, closing cash, reserve gap và peak funding gap. Model có thể diễn giải giới hạn coverage hoặc đề xuất dữ liệu cần bổ sung, nhưng không thể thay thế phép tính đã khóa.

### Finance Assessment

Finance Assessment gồm `artifact_id`, version, evidence references, cashflow result, Finance rule evaluations, coverage, assumptions được phê duyệt và các điều kiện cần Founder xem xét. Risk Agent nhận artefact này ở chế độ read-only; không tự tính lại hay sửa peak funding gap.

## 5. Risk & Compliance Agent

### Phạm vi đọc

- Finance Assessment hợp lệ và evidence lineage của nó.
- Risk-specific Team Pack context: rules, alerts, transaction dữ liệu trong đúng case scope và trạng thái release.
- Crisis facts liên quan đến risk, nếu có.

### Chuỗi công cụ

| Bước | Tool | Backend thực hiện |
|---:|---|---|
| 1 | `list_submission_documents` | Xác định evidence Risk được cấp quyền. |
| 2 | `read_submission_evidence` | Đọc evidence cần cho risk control. |
| 3 | `retrieve_risk_team_pack_context` | Nạp rules/alerts/context cùng Finance Assessment reference. |
| 4 | `run_risk_controls` | Chạy deterministic exposure, governance và capacity controls. |

Risk Agent sở hữu rationale cho **RR-001 transaction anomaly**, **RR-004 external document release** và **RR-007 late delivery penalty**. Ngưỡng và score conversion vẫn thuộc backend policy, nên một lời giải thích hay không thể làm thay đổi kết quả rule.

## 6. Decision & Partner Agent

### Quyền truy cập có chủ đích

Decision Agent không đọc trực tiếp toàn bộ raw dossier. Workspace của agent này nhận:

- Finance Assessment và Risk Assessment đã được validate;
- Decision policy/governance snapshot;
- credit profile, bank product và partner catalog được phép đọc;
- citation lineage từ các handoff.

Thiết kế này bảo đảm report có thể trỏ một con số về Finance Assessment, rồi drill-down tiếp về Team Pack/evidence gốc mà không phải cấp lại raw dossier cho agent tổng hợp.

### Chuỗi công cụ

| Bước | Tool | Backend thực hiện |
|---:|---|---|
| 1 | `retrieve_decision_context` | Nạp hai handoff, policy và catalog read-only. |
| 2 | `run_decision_controls` | Tính score, policy, recommendation và protection conditions. |
| 3 | Author report | Viết Decision Report từ policy result đã khóa. |

Decision Agent sở hữu **RR-006 banking recommendation confidence**. Agent tổng hợp trade-off và viết narrative, nhưng không được sửa điểm upstream, threshold hoặc trạng thái Founder approval.

## 7. Artifact contract và A2A trace

Handoff không phải là chuỗi text tự do. Mỗi handoff phải có artifact kind phù hợp, `artifact_id`, `evidence_refs` và schema hợp lệ.

```mermaid
flowchart LR
    A[Finance Assessment] --> B[Schema + lineage validation]
    B --> C[Risk Assessment]
    C --> D[Schema + lineage validation]
    D --> E[Decision Draft]
    E --> F[Founder Approval Gate]
```

Trace được chứng minh bằng run id, event sequence, artifact id và citation lineage. Đây là dữ liệu kiểm toán được; hệ thống không dựa vào private chain-of-thought của provider làm bằng chứng.

## 8. Public stream và audit evidence

Agent Live Terminal chỉ hiển thị:

- public narration do agent tạo;
- tool request và tool result đã lọc;
- evidence/context quan sát được;
- artifact creation và handoff;
- trạng thái lỗi có thể hành động.

Private reasoning fields và nội dung `<think>`, `<analysis>`, `<reasoning>` không được chuyển ra UI. Tách lớp này giúp người xem quan sát agent thực thi thật, đồng thời giữ audit dựa trên hành động, nguồn và output có thể kiểm chứng.

## 9. Founder Approval Gate

Founder Gate áp dụng Human-in-the-Loop (HITL). Khi policy yêu cầu phê duyệt, hệ thống không tự chuyển recommendation thành quyết định cuối. Founder có thể phê duyệt có điều kiện, từ chối hoặc yêu cầu điều chỉnh; mọi action đều được ghi theo case, revision và run.
