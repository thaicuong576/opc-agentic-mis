"""Persistent selective rerun for one confirmed finals case revision."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from opc_mis.agents.decision.production import ProductionDecisionExecutor
from opc_mis.agents.finance.production import ProductionFinanceExecutor
from opc_mis.agents.risk.production import ProductionRiskExecutor
from opc_mis.approval_gate import evaluate_approval
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.case_revisions import FactChange, route_impact
from opc_mis.fact_deltas import validate_candidate
from opc_mis.contracts import (
    ApprovalDecision,
    CaseIntake,
    CasePackage,
    DashboardPayload,
    DecisionReport,
    MatchResult,
)
from opc_mis.dashboard_payload import build_dashboard_payload
from opc_mis.decision_comparison import compare_decision_reports
from opc_mis.revision_workflow import RevisionExecutors, run_revision_workflow
from opc_mis.terminal_events import (
    PublicReasoningMessage,
    build_terminal_runtime_fields,
)


class FinalsRevisionRunResult(BaseModel):
    run_id: str
    trace_id: str
    payload: DashboardPayload
    events: list[dict[str, Any]]


def resolve_revision_artifact_records(
    store: Any,
    case_id: str,
    revision_id: str,
) -> dict[str, dict[str, Any]]:
    """Resolve the nearest immutable artifact for each required handoff kind."""

    required = {"finance_assessment", "risk_assessment"}
    resolved: dict[str, dict[str, Any]] = {}
    current_revision_id: str | None = revision_id
    visited: set[str] = set()
    while current_revision_id and current_revision_id not in visited:
        visited.add(current_revision_id)
        for record in store.artifacts_for_revision(case_id, current_revision_id):
            kind = str(record.get("kind") or "")
            if kind in required and kind not in resolved:
                resolved[kind] = record
        if required.issubset(resolved):
            break
        revision = store.revision_for_case(case_id, current_revision_id)
        current_revision_id = (
            str(revision.get("parent_revision_id"))
            if revision and revision.get("parent_revision_id")
            else None
        )
    return resolved


def _load_parent_artifacts(store: Any, case_id: str, revision_id: str):
    records = resolve_revision_artifact_records(store, case_id, revision_id)
    by_kind = {
        kind: record["artifact_payload"]
        for kind, record in records.items()
    }
    if "finance_assessment" not in by_kind or "risk_assessment" not in by_kind:
        raise ValueError(
            "Parent revision requires persisted Finance and Risk assessments."
        )
    return (
        FinanceAssessment.model_validate(by_kind["finance_assessment"]),
        RiskAssessment.model_validate(by_kind["risk_assessment"]),
    )


def _effective_revision_changes(
    store: Any,
    case_id: str,
    revision_id: str,
) -> list[FactChange]:
    """Return every confirmed delta on the path from V1 to ``revision_id``.

    A fact snapshot records the business-state of a revision, but the Finance
    workspace is rebuilt from the immutable Team Pack.  Replaying the lineage
    is therefore necessary: V3 must retain a V2 cost change while applying a
    V3 payment change.  The current revision's changes remain separate for
    user-facing before/after narration.
    """

    lineage: list[str] = []
    current_revision_id: str | None = revision_id
    visited: set[str] = set()
    while current_revision_id and current_revision_id not in visited:
        visited.add(current_revision_id)
        revision = store.revision_for_case(case_id, current_revision_id)
        if revision is None:
            raise ValueError("Revision lineage could not be resolved.")
        lineage.append(current_revision_id)
        current_revision_id = revision.get("parent_revision_id")

    changes: list[FactChange] = []
    for item_revision_id in reversed(lineage):
        changes.extend(
            FactChange.model_validate(item)
            for item in store.fact_deltas(case_id, item_revision_id)
        )
    return changes


def _event(
    *,
    run_id: str,
    trace_id: str,
    sequence: int,
    stage: str,
    event_type: str,
    status: str,
    summary: str,
    timestamp: str,
    revision_id: str,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "trace_id": trace_id,
        "sequence_no": sequence,
        "stage": stage,
        "event_type": event_type,
        "status": status,
        "summary": summary,
        "timestamp": timestamp,
        "revision_id": revision_id,
    }


def _safe_diagnostic_runtime_fields(
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    diagnostic = (
        metadata.get("diagnostic")
        if isinstance(metadata, dict)
        and isinstance(metadata.get("diagnostic"), dict)
        else {}
    )
    return {
        "error_id": diagnostic.get("error_id"),
        "error_code": diagnostic.get("error_code"),
        "diagnostic_ref": diagnostic.get("diagnostic_ref"),
        "retryable": diagnostic.get("retryable"),
        "attempt": diagnostic.get("attempt"),
    }


def _project_agent_observability(
    stage: str,
    agent_event: Any,
) -> dict[str, Any] | None:
    """Map a validated agent event to the same public terminal contract as V1."""

    if agent_event.kind == "fact":
        status_messages = {
            "awaiting_model_turn": (
                "system",
                "running",
                "Đang xác định bước tiếp theo trong phạm vi tool được phép.",
            ),
            "provider_retry": (
                "caution",
                "running",
                "Provider chưa trả về lượt hợp lệ; harness đang thử lại một lần.",
            ),
            "required_tool_retry": (
                "caution",
                "running",
                "Agent chưa chọn action; harness đang yêu cầu lại tool bắt buộc.",
            ),
            "phase_recovery": (
                "caution",
                "completed",
                "Harness đã phục hồi action không hợp lệ và tiếp tục bằng bước được phép.",
            ),
            "extra_tool_calls_discarded": (
                "caution",
                "completed",
                "Agent đề xuất nhiều action cùng lúc; harness chỉ giữ một bước được phép.",
            ),
        }
        status_message = status_messages.get(str(agent_event.payload_ref or ""))
        if status_message is None:
            return None
        category, status, text = status_message
        return {
            "stage": stage,
            "event_type": "terminal_status",
            "status": status,
            "summary": text,
            "message_id": f"{stage}:{agent_event.payload_ref}",
            "terminal_category": category,
            "terminal_text": text,
        }
    if agent_event.kind == "narration_delta":
        metadata = agent_event.metadata or {}
        return {
            "stage": stage,
            "event_type": "terminal_message_delta",
            "status": "running",
            "summary": str(metadata.get("delta") or ""),
            "message_id": str(
                metadata.get("message_id") or agent_event.payload_ref or ""
            ),
            "terminal_category": str(metadata.get("category") or "agent"),
            "terminal_delta": str(metadata.get("delta") or ""),
            "transient": True,
        }
    if agent_event.kind == "narration":
        message = PublicReasoningMessage.model_validate(
            (agent_event.metadata or {}).get("public_reasoning")
        )
        fields = build_terminal_runtime_fields(
            message,
            "terminal_message_completed",
        )
        category = (agent_event.metadata or {}).get("terminal_category")
        if category:
            fields["terminal_category"] = str(category)
        return {
            "stage": stage,
            "event_type": "terminal_message_completed",
            "status": "completed",
            "summary": message.text,
            "evidence_refs": message.evidence_refs,
            **fields,
        }
    terminal_type = {
        "tool_call": ("tool_call_started", "tool", "running"),
        "tool_result": ("tool_call_completed", "result", "completed"),
        "artifact": ("artifact_created", "artifact", "completed"),
        "handoff": ("handoff_completed", "handoff", "completed"),
        "blocked": ("terminal_error", "error", "blocked"),
        "final": ("terminal_agent_completed", "agent", "completed"),
    }.get(agent_event.kind)
    if terminal_type is None:
        return None
    event_type, category, status = terminal_type
    metadata = agent_event.metadata or {}
    return {
        "stage": stage,
        "event_type": event_type,
        "status": status,
        "summary": agent_event.summary,
        "message_id": str(agent_event.payload_ref or ""),
        "terminal_category": category,
        "terminal_text": agent_event.summary,
        "evidence_refs": agent_event.evidence_refs,
        "tool_calls": (
            [metadata]
            if agent_event.kind in {"tool_call", "tool_result"}
            else []
        ),
        **_safe_diagnostic_runtime_fields(metadata),
    }


def execute_case_revision(
    *,
    store: Any,
    persistence_case_id: str,
    case_package: CasePackage,
    intake: CaseIntake,
    revision_id: str,
    run_id: str,
    trace_id: str,
    source_documents: list[dict[str, Any]],
    source_workbook: str,
    finance_executor: Any,
    risk_executor: Any,
    decision_executor: Any,
    created_at: str,
    event_sink: Any | None = None,
) -> FinalsRevisionRunResult:
    # The normalized intake owns an INTAKE-* business identifier, while the
    # durable revision history belongs to the uploaded CASE-* submission.
    revision = store.revision_for_case(persistence_case_id, revision_id)
    if revision is None or not revision.get("parent_revision_id"):
        raise ValueError("Finals rerun requires a confirmed child revision.")
    raw_changes = store.fact_deltas(persistence_case_id, revision_id)
    changes = [FactChange.model_validate(change) for change in raw_changes]
    effective_changes = _effective_revision_changes(
        store, persistence_case_id, revision_id
    )
    parent_snapshot = store.fact_snapshot(
        persistence_case_id, revision["parent_revision_id"]
    )
    if parent_snapshot is None:
        raise ValueError("Finals rerun requires the parent fact snapshot.")
    # A revision may have been persisted by an earlier release. Revalidate it
    # at execution time as well so a stale/malformed delta can never reach a
    # deterministic calculator and turn into a generic agent failure.
    changes = validate_candidate(changes, parent_snapshot.get("facts") or {})
    parent_finance, parent_risk = _load_parent_artifacts(
        store,
        persistence_case_id,
        revision["parent_revision_id"],
    )
    revision_number = int(revision["revision_number"])
    impact_plan = route_impact(changes)
    captured: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    event_sequence = 0

    def emit(
        *,
        stage: str,
        event_type: str,
        status: str,
        summary: str,
        activity: Any | None = None,
        transient: bool = False,
        **runtime_fields: Any,
    ) -> None:
        nonlocal event_sequence
        event_sequence += 1
        item = _event(
            run_id=run_id,
            trace_id=trace_id,
            sequence=event_sequence,
            stage=stage,
            event_type=event_type,
            status=status,
            summary=summary,
            timestamp=created_at,
            revision_id=revision_id,
        )
        if activity is not None:
            activity_payload = (
                activity.model_dump(mode="json")
                if hasattr(activity, "model_dump")
                else dict(vars(activity))
            )
            item["semantic_activity"] = activity_payload
            item["activity"] = activity_payload
        item.update(
            {
                key: value
                for key, value in runtime_fields.items()
                if value is not None
            }
        )
        if transient:
            item["transient"] = True
        else:
            events.append(item)
            store.append_event(run_id, item)
        if event_sink:
            event_sink(item)

    def activity_sink(stage: str):
        def receive(activity: Any) -> None:
            activity_status = str(getattr(activity, "status", "running"))
            emit(
                stage=stage,
                event_type=f"{stage}_activity",
                status=(
                    "running"
                    if activity_status in {"started", "running"}
                    else activity_status
                ),
                summary=str(getattr(activity, "summary", "")),
                activity=activity,
            )

        return receive

    def observability_sink(stage: str):
        def receive(agent_event: Any) -> None:
            projected = _project_agent_observability(stage, agent_event)
            if projected is not None:
                emit(**projected)

        return receive

    def run_finance(context):
        captured["active_stage"] = "finance"
        result = finance_executor.run(
            case_package=case_package,
            intake=intake,
            source_documents=source_documents,
            source_workbook=source_workbook,
            revision_number=revision_number,
            confirmed_changes=context.effective_changes,
            activity_sink=activity_sink("finance"),
            observability_sink=observability_sink("finance"),
        )
        if result.assessment is None:
            raise ValueError(result.blocked_reason or "Revision Finance was blocked.")
        captured["finance_output"] = result.finance_output
        return result.assessment

    def run_risk(context, finance):
        captured["active_stage"] = "risk"
        result = risk_executor.run(
            case_package=case_package,
            intake=intake,
            finance_assessment=finance,
            source_documents=source_documents,
            source_workbook=source_workbook,
            revision_number=revision_number,
            confirmed_changes=context.effective_changes,
            activity_sink=activity_sink("risk"),
            observability_sink=observability_sink("risk"),
        )
        if result.assessment is None:
            raise ValueError(result.blocked_reason or "Revision Risk was blocked.")
        captured["risk_output"] = result.risk_output
        return result.assessment

    def run_decision(context, finance, risk):
        captured["active_stage"] = "decision"
        result = decision_executor.run(
            case_package=case_package,
            intake=intake,
            finance_assessment=finance,
            risk_assessment=risk,
            source_documents=source_documents,
            source_workbook=source_workbook,
            revision_id=revision_id,
            decision_version=revision_number,
            confirmed_changes=[
                change.model_dump(mode="json") for change in context.changes
            ],
            activity_sink=activity_sink("decision"),
            observability_sink=observability_sink("decision"),
        )
        if result.draft is None:
            raise ValueError(result.blocked_reason or "Revision Decision was blocked.")
        captured["decision_output"] = result.decision_output
        return result.draft

    store.create_run(
        {
            "run_id": run_id,
            "case_id": persistence_case_id,
            "trace_id": trace_id,
            "run_status": "running",
            "revision_id": revision_id,
            "parent_run_id": (
                store.decision_report_by_version(
                    persistence_case_id, revision_number - 1
                )
                or {}
            ).get("run_id"),
            "rerun_reason": ",".join(change.change_type for change in changes),
            "starting_stage": impact_plan.earliest_stage,
            "started_at": created_at,
        }
    )
    emit(
        stage="workflow",
        event_type="revision_workflow_started",
        status="running",
        summary=(
            f"Revision {revision_number} loaded with {len(changes)} "
            "confirmed changes."
        ),
    )
    emit(
        stage="workflow",
        event_type="revision_impact_planned",
        status="completed",
        summary=(
            "Confirmed changes will restart "
            + ", ".join(impact_plan.stages_to_run)
            + " assessment stage(s)."
        ),
        revision_change_types=impact_plan.change_types,
        stages_to_run=impact_plan.stages_to_run,
    )
    emit(
        stage="evidence_gate",
        event_type="evidence_gate_revision_reused",
        status="completed",
        summary=(
            "Evidence Gate retained the confirmed dossier and authorised "
            "evidence scope from the parent revision."
        ),
    )
    try:
        result = run_revision_workflow(
            case_id=persistence_case_id,
            revision_id=revision_id,
            parent_revision_id=revision["parent_revision_id"],
            revision_number=revision_number,
        changes=changes,
        effective_changes=effective_changes,
            parent_finance=parent_finance,
            parent_risk=parent_risk,
            executors=RevisionExecutors(
                finance=run_finance,
                risk=run_risk,
                decision=run_decision,
            ),
        )
    except Exception:
        blocked_stage = captured.get("active_stage", impact_plan.earliest_stage)
        emit(
            stage=blocked_stage,
            event_type="revision_workflow_failed",
            status="failed",
            summary=(
                "Revision workflow stopped before a validated agent artifact "
                "could be produced."
            ),
        )
        store.finish_run(
            run_id,
            {
                "run_status": "failed",
                "result_payload": {
                    "error_code": "REVISION_WORKFLOW_FAILED",
                    "blocked_stage": blocked_stage,
                    "revision_id": revision_id,
                },
                "finished_at": created_at,
            },
        )
        store.update_case_status(persistence_case_id, "revision_blocked")
        raise
    finance_output = captured.get("finance_output") or ProductionFinanceExecutor._output_from_assessment(
        result.finance_assessment
    )
    risk_output = captured.get("risk_output") or ProductionRiskExecutor._output_from_assessment(
        result.risk_assessment
    )
    decision_output = captured["decision_output"]
    approval = ApprovalDecision.model_validate(
        evaluate_approval(case_package, finance_output, risk_output, decision_output)
    )
    artifacts = {
        "finance_assessment": result.finance_assessment,
        "risk_assessment": result.risk_assessment,
        "decision_draft": result.decision_draft,
    }
    payload = build_dashboard_payload(
        intake=intake,
        source_workbook=source_workbook,
        generated_at=created_at,
        match_result=MatchResult(
            match_status=case_package.match_status,
            matched_keys={
                key: str(value)
                for key, value in {
                    "customer_id": (case_package.customer or {}).get("customer_id"),
                    "contract_id": (case_package.contract or {}).get("contract_id"),
                }.items()
                if value
            },
        ),
        case_package=case_package,
        finance_output=finance_output,
        risk_output=risk_output,
        decision_output=decision_output,
        approval_decision=approval,
        artifacts=artifacts,
    )
    report = payload.zone_decision_dashboard.decision_report
    if report is None:
        raise ValueError("Revision Decision did not produce a structured report.")
    report = report.model_copy(
        update={
            "report_id": (
                f"{persistence_case_id}:decision-report:v{revision_number}"
            ),
            "case_id": persistence_case_id,
            "revision_id": revision_id,
            "decision_version": revision_number,
        }
    )
    payload.zone_decision_dashboard.decision_report = report
    result.decision_draft.payload["decision_report"] = report.model_dump(mode="json")
    previous_record = store.decision_report_by_version(
        persistence_case_id,
        revision_number - 1,
    )
    if previous_record:
        previous = DecisionReport.model_validate(previous_record["report_payload"])
        report_history = []
        for record in store.decision_reports_for_case(persistence_case_id):
            try:
                report_history.append(
                    DecisionReport.model_validate(record["report_payload"])
                )
            except (KeyError, TypeError, ValueError):
                continue
        payload.zone_decision_dashboard.decision_comparison = compare_decision_reports(
            previous,
            report,
            raw_changes,
            history=[*report_history, report],
        )

    parent_records = {
        record["kind"]: record
        for record in store.artifacts_for_revision(
            persistence_case_id,
            revision["parent_revision_id"],
        )
    }
    for artifact in artifacts.values():
        if not artifact.artifact_id.endswith(f":v{revision_number}"):
            continue
        parent = parent_records.get(artifact.kind)
        store.save_agent_artifact(
            {
                "artifact_id": artifact.artifact_id,
                "case_id": persistence_case_id,
                "revision_id": revision_id,
                "run_id": run_id,
                "kind": artifact.kind,
                "produced_by": artifact.produced_by,
                "version": revision_number,
                "supersedes_artifact_id": (
                    parent.get("artifact_id") if parent else None
                ),
                "evidence_refs": artifact.evidence_refs,
                "artifact_payload": artifact.model_dump(mode="json"),
                "created_at": created_at,
            }
        )
    store.save_decision_report(
        {
            "report_id": report.report_id,
            "case_id": persistence_case_id,
            "revision_id": revision_id,
            "run_id": run_id,
            "decision_version": revision_number,
            "report_payload": report.model_dump(mode="json"),
            "created_at": created_at,
        }
    )
    for stage in ("finance", "risk", "decision"):
        ran = stage in result.impact_plan.stages_to_run
        artifact_kind = {
            "finance": "finance_assessment",
            "risk": "risk_assessment",
            "decision": "decision_draft",
        }[stage]
        emit(
            stage=stage,
            event_type=(
                f"{stage}_revision_completed"
                if ran
                else f"{stage}_revision_reused"
            ),
            status="completed",
            summary=(
                f"{stage.title()} completed for revision {revision_number}."
                if ran
                else f"{stage.title()} retained its validated parent artifact."
            ),
            execution_mode="executed" if ran else "reused",
            artifact_kind=artifact_kind,
            rerun_starting_stage=result.impact_plan.earliest_stage,
        )
    emit(
        stage="decision_card",
        event_type="decision_report_finalized",
        status="completed",
        summary=(
            f"Decision Report v{revision_number} finalized with before/after "
            "comparison."
        ),
    )
    emit(
        stage="approval",
        event_type="founder_approval_requested",
        status=(
            "pending"
            if payload.status.terminal_state == "approval_pending"
            else "not_required"
        ),
        summary=(
            f"Decision Report v{revision_number} is ready for Founder review."
            if payload.status.terminal_state == "approval_pending"
            else f"Decision Report v{revision_number} requires no Founder action."
        ),
    )
    emit(
        stage="workflow",
        event_type="revision_workflow_finished",
        status=payload.status.terminal_state,
        summary=f"Revision workflow finished at {payload.status.terminal_state}.",
    )
    store.save_events(run_id, events)
    store.finish_run(
        run_id,
        {
            "run_status": payload.status.terminal_state,
            "result_payload": payload.model_dump(mode="json"),
            "finished_at": created_at,
        },
    )
    store.save_outputs(run_id, payload.model_dump(mode="json"), created_at)
    store.update_case_status(persistence_case_id, payload.status.terminal_state)
    return FinalsRevisionRunResult(
        run_id=run_id,
        trace_id=trace_id,
        payload=payload,
        events=events,
    )
