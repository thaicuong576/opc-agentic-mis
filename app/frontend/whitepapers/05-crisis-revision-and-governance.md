# Crisis, Revision & Founder Governance

> **Mục đích.** Một thay đổi về thanh toán, tiến độ, chi phí, điều kiện tài chính hay phạm vi không tạo ra một case lạ. OPC giữ nguyên Case ID, tạo revision mới và chạy lại đúng phần workflow chịu tác động.

## 1. Hai cách tạo revision

### Upload evidence mới

Founder đưa thêm hoặc thay thế tài liệu trong cùng case. Hệ thống tạo preview khác biệt, chạy Security Review/normalization cho nguồn mới và yêu cầu Founder xác nhận trước khi rerun.

### Yêu cầu điều chỉnh từ Decision Report

Founder trao đổi ngắn với Decision Agent. Agent diễn giải yêu cầu thành các business fact có cấu trúc, xác nhận lại với Founder và chỉ tạo revision sau khi Founder xác nhận.

Hai luồng cùng đi đến một hợp đồng chung: fact change có type, field, before, after, unit và source reference.

## 2. Fact change taxonomy

| Loại thay đổi | Ví dụ | Agent thường chịu tác động |
|---|---|---|
| `deadline_change` | Lùi mốc nhận thanh toán / giao hàng. | Finance, Risk, Decision |
| `cost_change` | Tăng direct cost hoặc opex. | Finance, Decision |
| `payment_change` | Dời kỳ thu, thay payment term. | Finance, Risk, Decision |
| `finance_condition_change` | Hạn mức, collateral, product condition. | Finance, Decision |
| `scope_change` | Mở rộng/thu hẹp phạm vi hợp đồng. | Finance, Risk, Decision |

```mermaid
flowchart LR
    A[Founder request] --> B[Decision Agent interprets]
    B --> C[Founder confirms facts]
    C --> D[Create revision V2]
    D --> E[Revision router]
    E --> F[Affected agent rerun]
    F --> G[Downstream handoff]
    G --> H[V2 Decision Report]
```

## 3. Selective rerun

Revision router không rerun vô điều kiện mọi component. Router đánh giá type change, owner agent của data driver và dependency graph.

Ví dụ payment change:

1. Finance hydrate V1 fact snapshot + confirmed payment delta.
2. Finance chạy calculator mới và tạo Finance Assessment V2.
3. Risk nhận Finance Assessment V2 và kiểm tra liệu risk rule có bị ảnh hưởng.
4. Decision nhận assessment phiên bản mới và viết report V2.
5. Dashboard hiển thị before/after, impact và điều kiện còn hiệu lực.

Artifact không chịu tác động chỉ được kế thừa khi revision router và workflow contract xác nhận upstream dependency không đổi. UI hiển thị trạng thái “kế thừa kết quả” thay vì mô phỏng agent đang chạy.

## 4. Before/after có rationale

Decision Report V2 không chỉ đặt hai con số cạnh nhau. Report ghi rõ:

- fact nào đã thay đổi và Founder đã xác nhận;
- Finance/Risk indicator nào thay đổi;
- rule nào được đánh giá lại;
- recommendation/condition có thay đổi hay không;
- tại sao thay đổi mới có hoặc không vượt qua threshold kiểm soát.

Nếu V2 không thay đổi kết luận, report nói rõ thay đổi đã được đánh giá và không tạo rule/policy impact mới. Nếu V3 tiếp tục không đổi, report gom lịch sử liên quan một cách ngắn gọn thay vì lặp lại narrative dài.

## 5. Founder Approval Gate

Founder Gate là lớp HITL ở cuối luồng. Agent có thể đề xuất nhưng không thay Founder quyết định cuối.

| Founder action | Hệ thống thực hiện |
|---|---|
| Phê duyệt có điều kiện | Lưu approval action, note và decision version; workflow đóng theo policy. |
| Từ chối | Lưu reason, case status và audit action. |
| Yêu cầu điều chỉnh | Mở revision conversation; không xóa V1/report cũ. |

Approval action được liên kết với `case_id`, `run_id`, `revision_id` và `decision_version`, giúp audit trả lời chính xác ai đã quyết định gì dựa trên report nào.

## 6. Governance snapshot

Mỗi run dùng một snapshot governance rule set. Khi rule version được publish, run đã bắt đầu giữ nguyên policy snapshot; không có áp dụng hồi tố làm thay đổi report cũ.

Audit trail ghi case event, run/stage, artefact, security review, rule set và Founder action dưới dạng metadata an toàn. Đây là cơ sở để replay một flow và giải thích tại sao V2 khác V1.

## 7. Safe failure

Revision là đánh giá lại có kiểm soát, không phải quyền “bịa dữ kiện”. Nếu evidence không đủ hoặc fact chưa được Founder xác nhận:

- Evidence Gate dừng ở trạng thái cần xử lý;
- owner agent nêu driver còn thiếu;
- Decision không tự ghép giá trị giả để tạo recommendation;
- Founder có thể bổ sung evidence vào cùng Case ID và chạy revision mới.

Quy tắc này giữ vai trò của crisis: kiểm thử tác động thay đổi thật trên lineage thật, thay vì chạy một demo tách rời.
