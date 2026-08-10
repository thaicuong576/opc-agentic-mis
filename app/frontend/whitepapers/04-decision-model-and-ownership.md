# Decision Model & Ownership

> **Mục đích.** Decision Dashboard không chấm điểm từ prose của LLM. Tất cả recommendation được neo vào bảy Decision Rules (`RR-001` đến `RR-007`), mỗi rule có owner agent, raw value, score 1–5, trọng số, rationale và evidence reference.

## 1. Mô hình quyết định

```text
Weighted Score = Σ(weightᵢ × scoreᵢ / 5 × 100)
```

Policy version hiện hành là `rr-weighted-v1`. LLM có thể viết rationale và tổng hợp trade-off, nhưng backend deterministic sở hữu threshold, score conversion, trọng số, hard gate và final disposition.

## 2. Bảy rule và ownership

| Rule | Tiêu chí | Weight | Owner agent | Trigger chính |
|---|---|---:|---|---|
| RR-001 | Transaction anomaly | 20% | Risk & Compliance | `transaction_risk_score >= 85` |
| RR-002 | Cash reserve breach | 15% | Data & Finance | `closing_cash < cash_reserve_minimum` |
| RR-003 | Margin below target | 10% | Data & Finance | `gross_margin < 0.28` |
| RR-004 | External document release | 10% | Risk & Compliance | `document_sent_to_partner = true` |
| RR-005 | Large financial decision | 20% | Data & Finance | `requested_amount > 300M VND` |
| RR-006 | Recommendation confidence | 15% | Decision & Partner | `confidence_score < 0.65` |
| RR-007 | Late delivery penalty | 10% | Risk & Compliance | `delivery_delay_days > 7` |

```mermaid
flowchart LR
    A[Finance: RR-002 RR-003 RR-005] --> D[Locked rule evaluations]
    B[Risk: RR-001 RR-004 RR-007] --> D
    C[Decision: RR-006] --> D
    D --> E[DecisionPolicyEngine]
    E --> F[Decision Report]
    F --> G[Founder Gate]
```

## 3. DecisionRuleEvaluation contract

Mỗi owner agent bàn giao một object có cấu trúc tương đương:

```json
{
  "rule_id": "RR-002",
  "owner_agent": "Data & Finance Agent",
  "status": "hit",
  "raw_value": -130000000,
  "threshold": 550000000,
  "score": 1,
  "weight": 0.15,
  "weighted_points": 3,
  "rationale": "Closing cash thấp hơn mức dự trữ tối thiểu.",
  "evidence_refs": ["09_CASHFLOW:2026-08"],
  "required_action": "Recommend working capital option or phase delivery",
  "hard_gate_triggered": false
}
```

`status` là taxonomy đóng: `passed`, `warning`, `hit`, `not_evaluable`, `not_applicable`. Các trạng thái này không phải cách gọi tùy ý của model; chúng xác định dashboard hiển thị gì và policy có thể tạo total score hay không.

## 4. Hard gate và score band

| Điều kiện | Hành vi policy |
|---|---|
| RR-001 hit | Tạm giữ giao dịch và yêu cầu Founder approval; tổng điểm không ghi đè hold. |
| RR-005 > 300M | Recommendation theo score band, nhưng disposition là `pending_founder_approval`. |
| RR-006 < 0.65 | `need_more_data`; confidence thấp là vấn đề chất lượng evidence, không phải xác suất “AI đúng”. |
| Rule `not_evaluable` | Không dựng tổng điểm giả; nêu rõ evidence/operand cần bổ sung. |

| Weighted Score | Recommendation | Trạng thái |
|---:|---|---|
| 85–100 | Accept | Proceed, trừ hard gate. |
| 70–<85 | Accept with conditions | Pending Founder approval. |
| 50–<70 | Accept with conditions | Founder xem xét và khóa điều kiện bảo vệ. |
| 35–<50 | Reject / no recommendation khi dữ liệu đủ | Decision ready. |
| <35 | Reject / no recommendation | Decision ready. |

Recommendation và disposition là hai trường khác nhau. Ví dụ score tốt vẫn có thể cần Founder phê duyệt vì RR-005 yêu cầu HITL.

## 5. Confidence không phải tổng điểm

**RR-006** đánh giá độ chắc chắn của recommendation dựa trên evidence coverage, Finance/Risk lineage và consistency giữa assessment. Nó đóng góp 15% vào weighted score, nhưng không thay thế tổng điểm của bảy rule.

Dashboard vì vậy tách hai phần:

- **Điểm đánh giá tổng hợp:** mức độ phù hợp theo đủ bảy RR.
- **Độ chắc chắn khuyến nghị:** chất lượng evidence và liên kết giữa assessments.

## 6. Cách Decision Agent viết report

Decision Agent nhận policy result đã khóa, hai upstream assessment và partner catalog được cấp quyền. Agent có trách nhiệm:

- chọn cấu trúc narrative ngắn, rõ thứ tự đọc;
- giải thích trade-off giữa funding, risk, margin và partner option;
- đặt citation về Finance/Risk Assessment;
- nêu điều kiện bảo vệ và action dành cho Founder;
- so sánh V1/V2 khi có revision.

Agent không được sửa raw value, rule score, weight, hard gate hoặc biến một `pending_founder_approval` thành quyết định tự động.

## 7. Minh bạch trên dashboard

Một scorecard item có thể mở để xem:

1. Rule và owner.
2. Giá trị quan sát và threshold.
3. Score 1–5, trọng số và weighted contribution.
4. Rationale dễ đọc.
5. Citation về assessment/evidence nguồn.
6. Required action và trạng thái HITL nếu có.

Nhờ vậy người xem không chỉ thấy “66/100”; họ thấy con số được tạo bởi rule nào, agent nào và dữ liệu nào.
