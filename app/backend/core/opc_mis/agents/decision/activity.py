from typing import Any

from pydantic import BaseModel, Field

from opc_mis.agents.decision.events import DecisionAgentEvent


class DecisionActivityEvent(BaseModel):
    version: str = "decision-activity-v1"
    activity_id: str
    phase: str
    status: str
    title: str
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)


class DecisionActivityProjector:
    _recommendation_labels = {
        "accept": "chấp nhận",
        "accept_with_conditions": "chấp nhận kèm điều kiện",
        "reject": "từ chối",
        "need_more_data": "yêu cầu bổ sung dữ liệu",
    }
    _tool_metadata = {
        "list_submission_documents": ("evidence", "Kiểm kê hồ sơ doanh nghiệp"),
        "read_submission_evidence": ("evidence", "Đọc hồ sơ doanh nghiệp"),
        "retrieve_decision_context": ("policy", "Đối chiếu policy và partner catalog"),
        "run_decision_controls": ("decision", "Chạy kiểm soát quyết định"),
    }

    def start(self):
        return [DecisionActivityEvent(activity_id="decision.input_validation", phase="intake", status="completed", title="Kiểm tra input Decision", summary="Finance Assessment và Risk Assessment đã được xác thực, sẵn sàng bàn giao.")]

    def consume(self, event: DecisionAgentEvent):
        if event.kind == "tool_result":
            phase, title = self._tool_metadata.get(event.payload_ref or "", ("decision", "Tạo Decision Draft"))
            activity_id = f"decision.{event.payload_ref}"
            summary = event.summary
            evidence_refs = list(event.metadata.get("decision_context_refs") or [])
            if event.payload_ref == "read_submission_evidence":
                title = str(event.metadata.get("document_label") or title)
                document_id = str(event.metadata.get("document_id") or "document")
                activity_id = f"decision.evidence:{document_id}"
                summary = f"Đã đọc {title} và đưa vào phạm vi tổng hợp quyết định."
                evidence_refs = [str(event.metadata.get("evidence_id") or "")]
            elif event.payload_ref == "list_submission_documents":
                activity_id = "decision.evidence_inventory"
                summary = "Đã kiểm kê danh sách tài liệu doanh nghiệp được cấp quyền."
            elif event.payload_ref == "retrieve_decision_context":
                activity_id = "decision.context"
                summary = (
                    f"Đã nạp Finance Assessment, Risk Assessment và "
                    f"{len(evidence_refs)} nguồn policy/đối tác được phép."
                )
            elif event.payload_ref == "run_decision_controls":
                activity_id = "decision.controls"
                raw_recommendation = str(
                    event.metadata.get("recommendation") or ""
                )
                recommendation = self._recommendation_labels.get(
                    raw_recommendation,
                    "chuyển Founder xem xét",
                )
                action_count = int(event.metadata.get("required_action_count") or 0)
                weighted_score = event.metadata.get("weighted_score")
                summary = (
                    f"Đã tổng hợp khuyến nghị {recommendation} với "
                    f"{action_count} điều kiện/hành động bắt buộc."
                )
                if weighted_score is not None:
                    summary += f" Weighted Score: {float(weighted_score):.1f}/100."
            return [DecisionActivityEvent(
                activity_id=activity_id,
                phase=phase,
                status="completed",
                title=title,
                summary=summary,
                evidence_refs=[ref for ref in evidence_refs if ref],
                result={
                    key: value
                    for key, value in event.metadata.items()
                    if key in {
                        "evidence_id", "document_id", "document_label",
                        "recommendation", "partner_recommendation",
                        "risk_level", "required_action_count",
                        "weighted_score", "disposition",
                    }
                },
            )]
        if event.kind == "artifact":
            return [DecisionActivityEvent(activity_id="decision.draft", phase="decision", status="completed", title="Tạo Decision Draft", summary="Decision Draft đã được kiểm chứng và sẵn sàng cho Founder Gate.", evidence_refs=event.evidence_refs, result={"artifact_id": event.payload_ref})]
        if event.kind == "blocked":
            return [DecisionActivityEvent(
                activity_id="decision.draft",
                phase="decision",
                status="blocked",
                title="Tạo Decision Draft",
                summary=event.summary,
                result={
                    "validation_category": event.metadata["validation_category"],
                } if event.metadata.get("validation_category") else {},
            )]
        return []
