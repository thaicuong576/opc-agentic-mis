from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from opc_mis.agents.risk.events import RiskAgentEvent


class RiskActivityEvent(BaseModel):
    version: str = "risk-activity-v1"
    activity_id: str
    phase: str
    status: str
    title: str
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)


class RiskActivityProjector:
    _tool_metadata = {
        "list_submission_documents": ("evidence", "Kiểm kê hồ sơ doanh nghiệp"),
        "read_submission_evidence": ("evidence", "Đọc hồ sơ doanh nghiệp"),
        "retrieve_risk_team_pack_context": ("team_pack", "Đối chiếu Team Pack rủi ro"),
        "run_risk_controls": ("controls", "Chạy kiểm soát rủi ro"),
    }

    def start(self) -> list[RiskActivityEvent]:
        return [RiskActivityEvent(
            activity_id="risk.input_validation", phase="intake", status="completed",
            title="Kiểm tra input Risk", summary="Finance Assessment đã được xác thực và sẵn sàng bàn giao.",
        )]

    def consume(self, event: RiskAgentEvent) -> list[RiskActivityEvent]:
        if event.kind == "tool_result":
            phase, title = self._tool_metadata.get(event.payload_ref or "", ("assessment", "Tạo Risk Assessment"))
            activity_id = f"risk.{event.payload_ref}"
            summary = event.summary
            evidence_refs = list(event.metadata.get("team_pack_refs") or [])
            if event.payload_ref == "read_submission_evidence":
                title = str(event.metadata.get("document_label") or title)
                document_id = str(event.metadata.get("document_id") or "document")
                activity_id = f"risk.evidence:{document_id}"
                summary = f"Đã đọc {title} và đưa vào phạm vi kiểm tra rủi ro."
                evidence_refs = [str(event.metadata.get("evidence_id") or "")]
            elif event.payload_ref == "list_submission_documents":
                activity_id = "risk.evidence_inventory"
                summary = "Đã kiểm kê danh sách tài liệu doanh nghiệp được cấp quyền."
            elif event.payload_ref == "retrieve_risk_team_pack_context":
                activity_id = "risk.team_pack_context"
                summary = (
                    f"Đã nạp {len(evidence_refs)} nguồn Team Pack cùng Finance "
                    "Assessment để đối chiếu rủi ro."
                )
            elif event.payload_ref == "run_risk_controls":
                activity_id = "risk.controls"
                risk_level = str(event.metadata.get("risk_level") or "chưa xác định")
                rule_count = len(event.metadata.get("rule_codes") or [])
                alert_count = int(event.metadata.get("alert_count") or 0)
                summary = (
                    f"Đã chạy kiểm soát xác định: mức {risk_level}, "
                    f"{rule_count} quy tắc kích hoạt và {alert_count} cảnh báo."
                )
                score_text = ", ".join(
                    f"{item.get('rule_id')} {item.get('score')}/5"
                    for item in event.metadata.get("rule_scores") or []
                )
                if score_text:
                    summary += f" Risk đã chấm {score_text}."
            return [RiskActivityEvent(
                activity_id=activity_id, phase=phase, status="completed",
                title=title, summary=summary,
                evidence_refs=[ref for ref in evidence_refs if ref],
                result={key: value for key, value in event.metadata.items() if key in {"rule_codes", "rule_scores", "alert_count", "risk_level", "evidence_id", "document_id", "document_label"}},
            )]
        if event.kind == "artifact":
            return [RiskActivityEvent(
                activity_id="risk.assessment", phase="assessment", status="completed",
                title="Tạo Risk Assessment", summary="Risk Assessment đã được kiểm chứng và sẵn sàng cho Decision Agent.",
                evidence_refs=event.evidence_refs, result={"artifact_id": event.payload_ref},
            )]
        if event.kind == "blocked":
            return [RiskActivityEvent(
                activity_id="risk.assessment", phase="assessment", status="blocked",
                title="Tạo Risk Assessment", summary=event.summary,
            )]
        return []
