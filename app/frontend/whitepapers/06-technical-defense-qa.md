# Technical Defense Q&A

> Các câu trả lời ngắn cho phần Q&A. Mỗi câu có thể drill xuống Agent Workflow, Decision Report, Audit Log hoặc Implementation Map khi cần chứng minh thêm.

## Kiến trúc & multi-agent

### Đây có phải prompt chaining không?

Không. Mỗi agent có context assembler, system prompt, allowlisted tools, bounded loop và artifact schema riêng. Model gọi tool thật; backend thực thi repository/calculator/rule engine rồi trả structured result trước khi tạo handoff.

### Ba agent có bắt buộc là ba model khác nhau không?

Không. Agent là runtime boundary, không phải tên model. Cùng provider vẫn có thể tạo ba agent vì input, tool scope, output contract và ownership khác nhau.

### Vì sao không dùng một super-agent đọc tất cả?

Tách agent giảm quyền truy cập dư thừa, giảm context noise và làm rõ trách nhiệm: Finance sở hữu calculation, Risk sở hữu exposure/governance, Decision sở hữu synthesis và partner rationale.

### A2A handoff được thực hiện thế nào?

Qua typed artifacts. Finance tạo `FinanceAssessment`, Risk tạo `RiskAssessment`, Decision tạo `DecisionDraft`. Workflow contract kiểm `artifact_id`, kind, `evidence_refs` và upstream dependency trước khi cho node sau chạy.

### Nếu Finance và Risk khác quan điểm thì sao?

Hai agent không được sửa artifact của nhau. Decision nhận cả hai, nêu trade-off/conflict trong report và policy layer kiểm consistency. Nếu conflict làm thiếu input rule, workflow yêu cầu evidence phù hợp thay vì chọn tuỳ ý.

## Tool loop, streaming & audit

### Tool calling khác một API text response ở đâu?

Text response chỉ tạo câu trả lời. Tool calling cho model biểu đạt ý định có cấu trúc như `run_project_cashflow`; backend kiểm quyền, chạy calculation/retrieval thật và trả kết quả có cấu trúc trở lại loop.

### Live terminal có phải chain-of-thought không?

Không. Terminal là public narration, tool activity, observation, artifact và handoff. Provider private reasoning bị lọc; audit dựa trên action/evidence/result có thể kiểm chứng.

### Vì sao vừa có Terminal vừa có Execution Transcript?

Terminal giúp quan sát nhịp agent làm việc. Transcript đưa progress nghiệp vụ ổn định, dễ đọc. Audit Log là lớp technical trace sâu hơn. Ba lớp này không lặp nguyên event list.

### Nếu model gọi sai tool hoặc timeout?

Harness chỉ mở tool hợp lệ theo phase, validate request và recovery có giới hạn. Provider failure không sinh số liệu giả; workflow chuyển diagnostic/safe failure hoặc yêu cầu dữ liệu phù hợp.

## Tài chính, rule & quyết định

### LLM có tính peak funding gap không?

Không. Project Cashflow Calculator deterministic tính inflow/outflow/closing cash/reserve gap/peak gap từ driver có nguồn. Model diễn giải ý nghĩa và coverage của kết quả.

### Nếu timeline dòng tiền không đủ thì sao?

Không tự phân bổ phần chưa có lịch. Official projection chỉ dùng phần scheduled; dashboard nêu coverage và khoản chưa có lịch. Scenario minh họa chỉ tồn tại khi assumption được nêu rõ và không trở thành official score.

### Ai chấm bảy Decision Rules?

Owner agent tạo interpretation/rationale trong phạm vi của mình; backend policy chấm threshold, score conversion, weight, hard gate và disposition. Finance: RR-002/003/005. Risk: RR-001/004/007. Decision: RR-006.

### RR-006 có phải tổng điểm không?

Không. RR-006 là confidence criterion. Weighted Score là tổng đóng góp của bảy RR. Dashboard hiển thị riêng để tránh đánh đồng chất lượng evidence với điểm quyết định.

### Decision Agent có thể đổi điểm để report đẹp hơn không?

Không. Decision report được viết quanh policy result đã khóa. Backend validation không chấp nhận output lệch score, hard gate hay disposition.

## Data protection

### OpenAI có thấy raw customer data không?

Không. Normalization nhận SafeBusinessContext với token/value band/evidence reference. Raw extraction và token mapping ở private server boundary.

### Tại sao OpenAI vẫn map được token vào đúng field?

Vì safe payload giữ field label, taxonomy và relationship. Model hiểu `Customer reference: TOK-*` là customer reference nhưng không biết giá trị gốc; backend kiểm citation và restore approved value sau đó.

### Qwen có quyền che hay bỏ che dữ liệu không?

Không. Qwen nội bộ chỉ đề xuất candidate span. Deterministic backend kiểm substring, offset, classification và policy; Founder Security Review là human confirmation boundary.

## Memory, revision & HITL

### Agent có memory không?

Model không sở hữu memory bền vững. Backend lưu case/revision/artifact/report/event rồi hydrate đúng snapshot theo `case_id`. Đây là application memory có audit.

### Founder yêu cầu điều chỉnh có tạo case mới không?

Không. Case giữ nguyên `CASE-*`, hệ thống tạo V2/V3, fact delta, selective rerun và Decision Report mới. Report V1 luôn còn để so sánh.

### Evidence Gate chặn thì bổ sung và chạy lại thế nào?

Founder bổ sung vào cùng case, xác nhận intake/review mới và tạo run mới cùng lineage. Resume diễn ra ở cấp nghiệp vụ bằng revision/run có snapshot rõ ràng, không tiếp tục một stack frame cũ.

### Ai quyết định cuối?

Founder Approval Gate. Agent đề xuất, deterministic policy kiểm soát và Founder phê duyệt/từ chối/yêu cầu điều chỉnh khi cần HITL.
