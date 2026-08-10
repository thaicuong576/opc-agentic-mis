"""Business-readable activity projection for observable Finance runs."""
from __future__ import annotations

from collections import OrderedDict
from typing import Any, Literal

from pydantic import BaseModel, Field

from opc_mis.agents.finance.contracts import FinanceReadyInput
from opc_mis.agents.finance.events import FinanceAgentEvent


class ActivityProgress(BaseModel):
    current: int
    total: int


class FinanceActivityEvent(BaseModel):
    version: Literal[1] = 1
    activity_id: str
    parent_activity_id: str | None = None
    phase: Literal["intake", "evidence", "team_pack", "calculation", "assessment", "handoff"]
    status: Literal["started", "running", "completed", "blocked"]
    title: str
    summary: str
    progress: ActivityProgress | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    result: dict[str, Any] | None = None


class FinanceActivityProjector:
    """Pure reducer from safe tool events to stable business activity rows."""

    def __init__(self) -> None:
        self._activities: OrderedDict[str, FinanceActivityEvent] = OrderedDict()
        self._active_activity_id: str | None = None
        self._read_evidence_ids: set[str] = set()
        self._read_document_ids: set[str] = set()
        self._document_for_evidence_id: dict[str, str] = {}
        self._evidence_ids_for_document: OrderedDict[str, list[str]] = OrderedDict()
        self._document_labels: dict[str, str] = {}

    def _upsert(self, event: FinanceActivityEvent) -> FinanceActivityEvent:
        self._activities[event.activity_id] = event
        return event

    def _set(self, activity_id: str, status: str, summary: str, result: dict[str, Any] | None = None) -> FinanceActivityEvent:
        return self._upsert(self._activities[activity_id].model_copy(update={"status": status, "summary": summary, "result": result}))

    def start(self, case_key: str, ready_input: FinanceReadyInput) -> list[FinanceActivityEvent]:
        self._activities.clear()
        self._read_evidence_ids.clear()
        self._read_document_ids.clear()
        self._document_for_evidence_id.clear()
        self._evidence_ids_for_document.clear()
        self._document_labels.clear()
        self._active_activity_id = None
        for block in ready_input.submission_blocks:
            self._document_for_evidence_id[block.evidence_id] = block.document_id
            self._evidence_ids_for_document.setdefault(block.document_id, []).append(block.evidence_id)
            self._document_labels[block.document_id] = block.filename or block.document_id
        updates = [
            self._upsert(FinanceActivityEvent(activity_id="finance.input_validation", phase="intake", status="completed", title="Kiểm tra input Finance", summary=f"Hồ sơ {case_key} đã được chuẩn hóa và sẵn sàng đánh giá.")),
            self._upsert(FinanceActivityEvent(activity_id="finance.evidence_review", phase="evidence", status="running", title="Đọc hồ sơ doanh nghiệp", summary=f"Đã đọc 0/{len(self._evidence_ids_for_document)} tài liệu bắt buộc.", progress=ActivityProgress(current=0, total=len(self._evidence_ids_for_document)))),
        ]
        for document_id, evidence_ids in self._evidence_ids_for_document.items():
            updates.append(self._upsert(FinanceActivityEvent(activity_id=f"finance.evidence_review:{document_id}", parent_activity_id="finance.evidence_review", phase="evidence", status="started", title=self._document_labels[document_id], summary="Chờ đọc trong phạm vi hồ sơ đã được cấp.", evidence_refs=evidence_ids)))
        updates.extend([
            self._upsert(FinanceActivityEvent(activity_id="finance.team_pack_context", phase="team_pack", status="started", title="Đối chiếu Team Pack", summary="Chờ truy xuất ngữ cảnh vận hành được cấp quyền.")),
            self._upsert(FinanceActivityEvent(activity_id="finance.cashflow_calculation", phase="calculation", status="started", title="Mô phỏng dòng tiền", summary="Chờ đủ hồ sơ và Team Pack để chạy Project Cashflow Calculator.")),
            self._upsert(FinanceActivityEvent(activity_id="finance.assessment", phase="assessment", status="started", title="Tạo Finance Assessment", summary="Chờ kết quả tính toán đã được kiểm chứng.")),
        ])
        return updates

    def _mark_read(self, event: FinanceAgentEvent) -> list[FinanceActivityEvent]:
        evidence_id = str(event.metadata["evidence_id"])
        document_id = self._document_for_evidence_id.get(evidence_id)
        if document_id is None:
            return []
        child_id = f"finance.evidence_review:{document_id}"
        if child_id not in self._activities:
            return []
        self._read_evidence_ids.update(
            str(item)
            for item in event.metadata.get("evidence_ids") or [evidence_id]
        )
        all_document_evidence_read = set(self._evidence_ids_for_document[document_id]).issubset(self._read_evidence_ids)
        if all_document_evidence_read:
            self._read_document_ids.add(document_id)
            updates = [self._set(child_id, "completed", "Đã đọc và đưa vào phạm vi đối chiếu.")]
        else:
            updates = [self._set(child_id, "running", "Đang đọc các trích đoạn được phê duyệt trong tài liệu.")]
        parent = self._activities["finance.evidence_review"]
        progress = ActivityProgress(current=len(self._read_document_ids), total=parent.progress.total if parent.progress else 0)
        status = "completed" if progress.current >= progress.total else "running"
        updates.append(self._upsert(parent.model_copy(update={"status": status, "summary": f"Đã đọc {progress.current}/{progress.total} tài liệu bắt buộc.", "progress": progress})))
        return updates

    def _complete_team_pack(self, event: FinanceAgentEvent) -> list[FinanceActivityEvent]:
        parent_id = "finance.team_pack_context"
        refs = [str(reference) for reference in event.metadata.get("team_pack_refs", [])]
        updates = [self._set(parent_id, "running", "Đang nạp và đối chiếu ngữ cảnh Team Pack được cấp quyền.")]
        refs_by_sheet: OrderedDict[str, list[str]] = OrderedDict()
        for reference in refs:
            refs_by_sheet.setdefault(reference.split(":", 1)[0], []).append(reference)
        for sheet, sheet_refs in refs_by_sheet.items():
            updates.append(self._upsert(FinanceActivityEvent(activity_id=f"{parent_id}:{sheet}", parent_activity_id=parent_id, phase="team_pack", status="completed", title=sheet, summary="Đã truy xuất để đối chiếu với hồ sơ doanh nghiệp.", evidence_refs=sheet_refs)))
        updates.append(self._set(parent_id, "completed", f"Đã nạp {len(refs_by_sheet)} nguồn Team Pack được cấp quyền."))
        return updates

    def consume(self, event: FinanceAgentEvent) -> list[FinanceActivityEvent]:
        if event.summary == "Only one tool call is permitted per Finance Agent turn.":
            return []
        name = str(event.metadata.get("tool_name") or event.payload_ref or "")
        if event.kind == "fact" and event.payload_ref == "awaiting_model_turn":
            next_tool = str(event.metadata.get("next_tool") or "")
            activity_id = {
                "list_submission_documents": "finance.evidence_review",
                "read_submission_evidence": "finance.evidence_review",
                "retrieve_finance_team_pack_context": "finance.team_pack_context",
                "run_project_cashflow": "finance.cashflow_calculation",
                "produce_finance_assessment": "finance.assessment",
                "finalize_assessment": "finance.assessment",
            }.get(next_tool)
            if activity_id:
                summaries = {
                    "finance.evidence_review": "Đang chờ Finance Agent chọn evidence tiếp theo.",
                    "finance.team_pack_context": "Đang chờ Finance Agent yêu cầu Team Pack được cấp quyền.",
                    "finance.cashflow_calculation": "Đang chờ Finance Agent yêu cầu chạy Project Cashflow Calculator.",
                    "finance.assessment": "Đang chờ Finance Agent hoàn tất Finance Assessment.",
                }
                self._active_activity_id = activity_id
                return [self._set(activity_id, "running", summaries[activity_id])]
            return []
        if event.kind == "tool_call":
            mapping = {
                "list_submission_documents": ("finance.evidence_review", "Đang kiểm kê hồ sơ được cấp cho Finance."),
                "retrieve_finance_team_pack_context": ("finance.team_pack_context", "Đang nạp ngữ cảnh Team Pack được cấp quyền."),
                "run_project_cashflow": ("finance.cashflow_calculation", "Đang chạy Project Cashflow Calculator."),
                "produce_finance_assessment": ("finance.assessment", "Đang kiểm tra evidence và tạo Finance Assessment."),
            }
            if name == "read_submission_evidence":
                evidence_id = event.metadata.get("evidence_id")
                document_id = self._document_for_evidence_id.get(str(evidence_id)) if evidence_id else None
                activity_id = f"finance.evidence_review:{document_id}" if document_id else "finance.evidence_review"
                self._active_activity_id = activity_id
                return [self._set(activity_id, "running", "Đang đọc hồ sơ đã chọn.")]
            if name in mapping:
                self._active_activity_id, summary = mapping[name]
                return [self._set(self._active_activity_id, "running", summary)]
            return []
        if event.kind == "tool_result":
            if name == "read_submission_evidence" and event.metadata.get("evidence_id"):
                return self._mark_read(event)
            if name == "retrieve_finance_team_pack_context" and "team_pack_refs" in event.metadata:
                self._active_activity_id = "finance.team_pack_context"
                return self._complete_team_pack(event)
            if name == "run_project_cashflow" and "peak_funding_gap" in event.metadata:
                self._active_activity_id = "finance.cashflow_calculation"
                scenario_count = int(event.metadata.get("scenario_count") or 0)
                provisional = event.metadata.get("calculation_status") == "provisional"
                result = {
                    key: event.metadata.get(key)
                    for key in (
                        "peak_funding_gap",
                        "worst_month",
                        "calculation_status",
                        "scenario_count",
                        "minimum_peak_funding_gap",
                        "maximum_peak_funding_gap",
                    )
                    if event.metadata.get(key) is not None
                }
                summary = (
                    f"Đã kiểm tra {scenario_count} cách tính dòng tiền; kết quả hiện là tạm tính."
                    if provisional and scenario_count
                    else "Đã hoàn tất tính toán dòng tiền."
                )
                return [self._set(self._active_activity_id, "completed", summary, result)]
            if name == "produce_finance_assessment" and event.metadata.get("artifact_id"):
                self._active_activity_id = "finance.assessment"
                return [self._set(self._active_activity_id, "completed", "Finance Assessment đã được kiểm chứng và sẵn sàng cho Risk Agent.", {"artifact_id": event.metadata["artifact_id"]})]
            return []
        if event.kind == "artifact" and event.metadata.get("artifact_type") == "finance_assessment":
            self._active_activity_id = "finance.assessment"
            rule_scores = list(event.metadata.get("rule_scores") or [])
            score_text = ", ".join(
                (
                    f"{item.get('rule_id')} {item.get('score')}/5"
                    if item.get("score") is not None
                    else f"{item.get('rule_id')} chưa chấm"
                )
                for item in rule_scores
            )
            result = {"artifact_id": event.metadata["artifact_id"]}
            if rule_scores:
                result["rule_scores"] = rule_scores
            return [self._set(
                self._active_activity_id,
                "completed",
                "Finance Assessment đã được kiểm chứng"
                + (f"; đã chấm {score_text}." if score_text else ".")
                + " Sẵn sàng bàn giao cho Risk Agent.",
                result,
            )]
        if event.kind == "blocked" and self._active_activity_id:
            return [self._set(self._active_activity_id, "blocked", event.summary)]
        return []

    def snapshot(self) -> list[FinanceActivityEvent]:
        return list(self._activities.values())
