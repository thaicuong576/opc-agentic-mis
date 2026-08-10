# Data Masking & Safe Normalization

> **Mục đích.** Chuẩn hóa hồ sơ doanh nghiệp mà không đưa raw dossier, token mapping hoặc secret qua ranh giới provider. Hệ thống giữ đủ ngữ nghĩa để OpenAI trả typed JSON đúng schema, đồng thời backend giữ quyền kiểm soát dữ liệu nhạy cảm.

## 1. Vì sao dữ liệu đã che vẫn chuẩn hóa được?

Masking không xóa toàn bộ ý nghĩa của tài liệu. Hệ thống thay **giá trị nhạy cảm** bằng token hoặc value band, nhưng giữ lại label trường, quan hệ nghiệp vụ và evidence reference.

```text
Customer reference: CUS-005
Contract value: 4,200,000,000 VND
Performance bond required: true
```

trở thành safe context:

```text
Customer reference: TOK-CUS-4HAFGA00
Contract value band: 1B–5B VND
Performance bond required: true
Evidence: EVD-...
```

OpenAI biết `TOK-CUS-*` là customer reference, nhưng không biết khách hàng gốc là ai. Nó có thể map semantic fact vào schema và kèm `evidence_refs`; backend mới kiểm tra và restore có kiểm soát các giá trị được policy cho phép.

## 2. Trust boundary

```mermaid
flowchart LR
    A[Raw extracted documents] --> B[Policy + deterministic detection]
    B --> C[Optional local Qwen detector]
    C --> D[Backend span validation]
    D --> E[SafeEvidenceBlock]
    E --> F[SafeBusinessContext]
    F --> G[OpenAI structured normalization]
    G --> H[Schema + citation + taxonomy validation]
    H --> I[Founder review]
```

| Boundary | Dữ liệu được phép tồn tại |
|---|---|
| Private boundary | raw extraction, document hash, token mapping, secret metadata. |
| Safe model boundary | SafeEvidenceBlock, SafeBusinessContext, evidence refs, token/value band. |
| Founder confirmation boundary | normalized intake draft, field confidence, conflict/missing field. |

## 3. Policy và classification

Security Review dùng policy Team Pack để xử lý các lớp dữ liệu:

- `internal` — metadata nội bộ có thể dùng theo policy.
- `confidential` — cần band/aggregate hoặc disclosure tối thiểu.
- `restricted` — cần tokenization hoặc masking.
- `restricted-secret` — che hoàn toàn; không vào prompt, activity stream hay export.

Khi nhiều detector đề xuất cùng một vùng, precedence được resolve deterministic: `restricted-secret` → `restricted` → `confidential` → `internal`.

## 4. Pipeline kỹ thuật

### 4.1 Local extraction

Backend trích text/table từ PDF, DOCX, XLSX, CSV, TXT, Markdown và JSON. Giai đoạn này vẫn nằm trong private boundary; chưa có external model request.

### 4.2 Deterministic detection

Detector rule-based xử lý identifier, contract/order/invoice code, company/contact data, email/phone, tax/account number, API key/JWT/bearer token và pattern giá trị theo policy. Secret pattern được xử lý trước các lớp disclosure khác.

### 4.3 Qwen candidate detection

Qwen là detector **nội bộ** và chỉ đề xuất candidate span khó nhận ra bằng regex, ví dụ proper name trong câu tự nhiên. Qwen không tự quyết định masking policy.

Trước khi gọi Qwen, known `restricted-secret` span được thay bằng khoảng trắng cùng độ dài. Backend sau đó kiểm tra substring, offset, allowlisted field/classification và overlap. Qwen không thể hạ classification hoặc yêu cầu dữ liệu ngoài allowlist.

### 4.4 Deterministic redaction

Backend áp handling theo policy:

- identifier/company name → stable `TOK-*`;
- financial value → band hoặc aggregate khi cần giữ business semantics;
- restricted secret → redaction hoàn toàn;
- manual phrase → tìm toàn bộ occurrence trong dossier, preview và tạo redaction version mới.

Mỗi operation sinh redacted block, token mapping private, detection summary và stable evidence id.

### 4.5 SafeEvidenceBlock và SafeBusinessContext

`SafeEvidenceBlock` giữ evidence id, safe text/fact, source locator an toàn, classification và masked preview. `SafeBusinessContext` là tập fact tối thiểu cho intake normalization; nó không phải dump toàn bộ document đã che.

```json
{
  "customer_id": "TOK-CUS-4HAFGA00",
  "customer_type": "cooperative",
  "estimated_contract_value_band": "1B–5B VND",
  "performance_bond_required": true,
  "evidence_refs": ["EVD-..."]
}
```

## 5. OpenAI làm gì và không làm gì?

| OpenAI làm | Backend làm |
|---|---|
| Map safe fact vào typed intake schema. | Tạo safe payload, authorize request và validate output. |
| Chuẩn hóa taxonomy/format. | Kiểm evidence ref, type, taxonomy và field-level confidence. |
| Giữ null/missing khi không đủ evidence. | Restore approved value/token ở server-side. |
| Trả structured output có citation. | Lưu draft, conflict và redaction version. |

OpenAI không nhận raw dossier, token mapping, secret, hoặc quyền tự đặt policy. Vì vậy mô hình không “verify mapping gốc-masked”; validation đó thuộc deterministic backend.

## 6. Validation sau provider

Output provider không được persist trực tiếp. Canonicalization chạy theo thứ tự:

1. Validate Pydantic schema và kiểu dữ liệu.
2. Chỉ nhận evidence ref có trong safe payload.
3. Loại field không có nguồn hoặc ref không hợp lệ.
4. Chuẩn hóa request type, action và taxonomy theo allowlist.
5. Phát hiện conflict/missing field.
6. Tính field confidence từ chất lượng evidence, không tin confidence model tự khai.
7. Restore approved context token tại server boundary.
8. Lưu intake draft để Founder kiểm tra.

## 7. Founder controls

Founder có hai quyền nghiệp vụ khác nhau:

- **Sửa extraction:** chỉnh normalized field để khớp hồ sơ gốc; không tạo fact kinh doanh mới.
- **Che bổ sung:** nhập cụm cần che; backend preview và masking toàn dossier.

Sau khi Founder xác nhận, `confirmed_intake` trở thành đầu vào nghiệp vụ cho Evidence Gate. Dữ liệu chưa xác nhận không được xem như case fact chính thức.

## 8. Trace và bảo vệ mapping

`security_redaction_versions` lưu policy source, document hash, review payload, masked metadata, token count và private token mapping. API role-safe và audit export loại token mapping, raw content và restricted secret khỏi response công khai.

Điều này cho phép replay một intake cùng redaction version mà không yêu cầu model phải ghi nhớ bất kỳ mapping nào.
