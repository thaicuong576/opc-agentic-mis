from __future__ import annotations

from datetime import datetime, timezone

from opc_mis.contracts import (
    ApprovalDecision,
    ApprovalStatus,
    CaseIntake,
    CasePackage,
    DashboardPayload,
    DashboardStatus,
    DashboardDecisionZone,
    DashboardInputZone,
    DashboardMeta,
    DashboardStatusBlock,
    DashboardWorkflowZone,
    DecisionAgentOutput,
    DecisionCard,
    DecisionReport,
    FinanceAgentOutput,
    MatchResult,
    RiskAgentOutput,
    TerminalState,
)
from opc_mis.outcome import (
    collect_missing_evidence,
    derive_dashboard_status as derive_reconciled_dashboard_status,
    output_is_escalated,
    output_requires_more_data,
)
from opc_mis.decision_confidence import evaluate_decision_confidence


DECISION_DISPLAY_LABELS = {
    "accept": "Chấp nhận",
    "accept_with_conditions": "Chấp nhận kèm điều kiện",
    "need_more_data": "Cần bổ sung dữ liệu",
    "reject_or_no_recommendation": "Từ chối hoặc chưa có khuyến nghị",
}


def _decision_display_label(value: str | None) -> str:
    return DECISION_DISPLAY_LABELS.get(str(value or ""), str(value or "Chưa có khuyến nghị"))


def _generated_at(value: str | None) -> str:
    if value:
        return value
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _derive_dashboard_status(
    match_result: MatchResult | None,
    case_package: CasePackage | None,
    approval_decision: ApprovalDecision | None,
    finance_output: FinanceAgentOutput | None = None,
    risk_output: RiskAgentOutput | None = None,
    decision_output: DecisionAgentOutput | None = None,
) -> DashboardStatus:
    return derive_reconciled_dashboard_status(
        match_result=match_result,
        case_package=case_package,
        outputs=(finance_output, risk_output, decision_output),
        approval_decision=approval_decision,
    )


def _derive_terminal_state(dashboard_status: DashboardStatus) -> TerminalState:
    return dashboard_status


def _decision_card_for_need_more_data(
    case_package: CasePackage | None,
    finance_output: FinanceAgentOutput | None,
    risk_output: RiskAgentOutput | None,
    decision_output: DecisionAgentOutput | None,
) -> DecisionCard:
    outputs = (finance_output, risk_output, decision_output)
    missing_evidence = collect_missing_evidence(case_package, outputs)
    blocking_output = next(
        (output for output in reversed(outputs) if output_requires_more_data(output)),
        None,
    )
    actions = (
        list(decision_output.required_actions)
        if decision_output is not None and decision_output.required_actions
        else [f"Bổ sung {item}" for item in missing_evidence]
    ) or ["Rà soát intake và tài liệu hỗ trợ"]
    return DecisionCard(
        recommended_decision="need_more_data",
        confidence="low",
        confidence_basis=(
            "Mức chắc chắn thấp vì workflow còn thiếu bằng chứng cần thiết "
            "để tạo khuyến nghị an toàn."
        ),
        top_reasons=(
            list(decision_output.key_findings[:3])
            if decision_output is not None and decision_output.key_findings
            else missing_evidence[:3]
        )
        or [blocking_output.summary if blocking_output else "Chưa đủ bằng chứng để đưa ra khuyến nghị an toàn."],
        required_actions=actions,
        partner_recommendation=None,
        risk_notes=(
            list(decision_output.risk_notes)
            if decision_output is not None and decision_output.risk_notes
            else [
                "Hồ sơ dừng vì workflow chưa thể tạo khuyến nghị an toàn."
                if blocking_output is not None
                else "Hồ sơ dừng trước khi hoàn tất đánh giá của các Agent."
            ]
        ),
        approval_status="not_required",
    )


def _resolve_decision_card(
    dashboard_status: DashboardStatus,
    case_package: CasePackage | None,
    decision_card: DecisionCard | None,
    decision_output: DecisionAgentOutput | None,
    approval_status: ApprovalStatus,
    finance_output: FinanceAgentOutput | None = None,
    risk_output: RiskAgentOutput | None = None,
) -> DecisionCard | None:
    if dashboard_status == "not_matched":
        return None
    if dashboard_status == "need_more_data" and decision_card is None:
        return _decision_card_for_need_more_data(
            case_package,
            finance_output,
            risk_output,
            decision_output,
        )
    if decision_card is not None:
        return decision_card
    if decision_output is None:
        return None
    return DecisionCard(
        recommended_decision=decision_output.recommended_decision,
        confidence=decision_output.confidence,
        top_reasons=list(decision_output.key_findings),
        required_actions=list(decision_output.required_actions),
        partner_recommendation=decision_output.partner_recommendation,
        risk_notes=list(decision_output.risk_notes),
        approval_status=approval_status,
    )


def _workflow_path(
    dashboard_status: DashboardStatus,
    finance_output: FinanceAgentOutput | None,
    risk_output: RiskAgentOutput | None,
    decision_output: DecisionAgentOutput | None,
) -> list[str]:
    if dashboard_status == "not_matched":
        return ["intake", "match"]
    path = ["intake", "match", "package"]
    if finance_output is not None:
        path.append("finance")
    if risk_output is not None:
        path.append("risk")
    if decision_output is not None:
        path.append("decision")
    if dashboard_status != "need_more_data" and decision_output is not None:
        path.extend(["approval", "decision_card"])
    return path


def _matched_entities(case_package: CasePackage | None) -> dict:
    if case_package is None:
        return {"customer": None, "contract": None}
    return {
        "customer": case_package.customer,
        "contract": case_package.contract,
    }


def _operating_signals(case_package: CasePackage | None) -> dict:
    if case_package is None:
        return {
            "cashflow_signal": {"series_summary": {}},
            "order_signal": {"order_count": 0, "key_notes": []},
            "invoice_signal": {"invoice_count": 0, "latest_status": None},
            "alert_signal": {"alert_count": 0, "highest_severity": None},
        }

    latest_invoice = case_package.invoices[-1] if case_package.invoices else {}
    highest_severity = None
    severity_rank = {"critical": 3, "high": 2, "medium": 1, "low": 0}
    for alert in case_package.alerts:
        severity = str(alert.get("severity", "")).lower()
        if highest_severity is None or severity_rank.get(severity, -1) > severity_rank.get(
            str(highest_severity).lower(), -1
        ):
            highest_severity = alert.get("severity")

    key_notes = [
        str(order.get("delivery_note"))
        for order in case_package.orders
        if order.get("delivery_note")
    ]
    cashflow_series = case_package.cashflow_series or []
    first_month = cashflow_series[0].get("month") if cashflow_series else None
    latest_month = cashflow_series[-1].get("month") if cashflow_series else None

    return {
        "cashflow_signal": {
            "projected_closing_cash": case_package.cashflow.get("projected_closing_cash")
            if case_package.cashflow
            else None,
            "cash_reserve_minimum": case_package.cashflow.get("cash_reserve_minimum")
            if case_package.cashflow
            else None,
            "management_note": case_package.cashflow.get("management_note")
            if case_package.cashflow
            else None,
            "series_summary": {
                "month_count": len(cashflow_series),
                "first_month": first_month,
                "latest_month": latest_month,
            },
        },
        "order_signal": {
            "order_count": len(case_package.orders),
            "key_notes": key_notes,
        },
        "invoice_signal": {
            "invoice_count": len(case_package.invoices),
            "latest_status": latest_invoice.get("status"),
        },
        "alert_signal": {
            "alert_count": len(case_package.alerts),
            "highest_severity": highest_severity,
        },
    }


def _gate_events(
    case_package: CasePackage | None,
    approval_decision: ApprovalDecision | None,
) -> list[dict]:
    events: list[dict] = []
    gate = case_package.evidence_gate_result if case_package else None
    if gate is not None:
        events.append(
            {
                "gate_code": "DATA_READINESS_EVIDENCE_GATE",
                "severity": "high" if gate.blocking_issues else "info",
                "owner": "evidence_gate",
                "message": f"{gate.status}: completeness {gate.completeness_score:.0%}",
                "details": gate.model_dump(mode="json"),
            }
        )
    if approval_decision is None:
        return events
    severity = "high" if approval_decision.requires_human_approval else "info"
    events.extend([
        {
            "gate_code": code,
            "severity": severity,
            "owner": "approval_gate",
            "message": f"{code} kích hoạt Founder review." if severity == "high" else f"{code} đã được ghi nhận.",
        }
        for code in approval_decision.approval_reason
    ])
    return events


def _current_outcome_summary(
    dashboard_status: DashboardStatus,
    case_package: CasePackage | None,
    finance_output: FinanceAgentOutput | None,
    risk_output: RiskAgentOutput | None,
    decision_output: DecisionAgentOutput | None,
) -> str:
    if dashboard_status == "not_matched":
        return "Workflow dừng vì intake chưa đối chiếu được với dữ liệu OPC."
    if dashboard_status == "need_more_data":
        outputs = (finance_output, risk_output, decision_output)
        blocking_output = next(
            (output for output in reversed(outputs) if output_requires_more_data(output)),
            None,
        )
        if blocking_output is not None:
            return blocking_output.summary
        missing = ", ".join(case_package.missing_evidence[:3]) if case_package else "bằng chứng hỗ trợ"
        return f"Workflow dừng trước khi Agent đánh giá vì còn thiếu {missing}."
    if dashboard_status == "approval_pending":
        return "Workflow đã có khuyến nghị và đang chờ Founder phê duyệt."
    if decision_output is not None:
        return decision_output.summary
    return "Workflow đã hoàn tất và sẵn sàng cho quyết định cuối cùng."


def _recommended_actions(
    dashboard_status: DashboardStatus,
    resolved_decision_card: DecisionCard | None,
    case_package: CasePackage | None,
    match_result: MatchResult | None,
) -> list[str]:
    if resolved_decision_card is not None and resolved_decision_card.required_actions:
        return list(resolved_decision_card.required_actions)
    if dashboard_status == "not_matched":
        return ["Rà soát mã khách hàng và hợp đồng trước khi mở lại hồ sơ."]
    if dashboard_status == "need_more_data":
        return [f"Bổ sung {item}" for item in (case_package.missing_evidence if case_package else [])]
    if match_result and match_result.match_issues:
        return [f"Xử lý {issue}" for issue in match_result.match_issues]
    return []


def _partner_options(case_package: CasePackage | None) -> list[dict]:
    if case_package is None:
        return []
    options = []
    for product in case_package.bank_products:
        options.append(
            {
                "product_name": product.get("product_name"),
                "bank": product.get("bank"),
                "fit_note": product.get("fit_note"),
            }
        )
    return options


def _report_headlines(
    dashboard_status: DashboardStatus,
    resolved_decision_card: DecisionCard | None,
    finance_output: FinanceAgentOutput | None,
    risk_output: RiskAgentOutput | None,
    decision_output: DecisionAgentOutput | None,
    case_package: CasePackage | None,
) -> dict[str, str]:
    decision_label = None
    if resolved_decision_card is not None:
        decision_label = _decision_display_label(resolved_decision_card.recommended_decision)
    if dashboard_status == "not_matched":
        return {
            "thesis_line": "Intake chưa thể đi tiếp cho đến khi đối chiếu được với dữ liệu OPC.",
            "finance_line": "Đánh giá tài chính chưa bắt đầu vì hồ sơ chưa được đối chiếu.",
            "risk_line": "Đánh giá rủi ro chưa bắt đầu vì hồ sơ chưa được đối chiếu.",
            "decision_line": "Chưa có khuyến nghị.",
        }
    if dashboard_status == "need_more_data":
        missing_items = collect_missing_evidence(
            case_package,
            (finance_output, risk_output, decision_output),
        )
        missing = ", ".join(missing_items[:3]) or "các blocker do Agent ghi nhận"
        return {
            "thesis_line": "Hồ sơ có hướng xử lý nhưng chưa thể đi tiếp một cách an toàn.",
            "finance_line": "Đánh giá tài chính chưa đầy đủ vì còn thiếu bằng chứng quan trọng.",
            "risk_line": "Governance yêu cầu bổ sung bằng chứng trước khi có hành động bên ngoài hoặc quyết định cuối cùng.",
            "decision_line": f"Hệ thống đề xuất tạm dừng hồ sơ cho đến khi xử lý xong {missing}.",
        }
    if dashboard_status == "approval_pending":
        return {
            "thesis_line": (
                decision_output.summary
                if decision_output
                else "Khuyến nghị đã sẵn sàng nhưng việc thực hiện đang dừng để chờ phê duyệt."
            ),
            "finance_line": finance_output.summary if finance_output else "",
            "risk_line": risk_output.summary if risk_output else "",
            "decision_line": (
                f"Workflow đang chờ Founder phê duyệt cho quyết định {decision_label}."
            ),
        }
    return {
        "thesis_line": decision_output.summary if decision_output else "Khuyến nghị cuối cùng đã sẵn sàng.",
        "finance_line": finance_output.summary if finance_output else "",
        "risk_line": risk_output.summary if risk_output else "",
        "decision_line": f"Hệ thống đề xuất {decision_label}.",
    }


def _report_snippets(report_headlines: dict[str, str]) -> dict[str, str]:
    return {
        "executive_summary": report_headlines.get("thesis_line", ""),
        "finance_summary": report_headlines.get("finance_line", ""),
        "risk_summary": report_headlines.get("risk_line", ""),
        "decision_summary": report_headlines.get("decision_line", ""),
    }


def _safe_workbench_projection(
    steps: list[object] | None,
    artifacts: dict[str, object] | None,
) -> dict[str, object]:
    """Expose business work only; technical trace metadata never enters this view."""
    safe_steps: list[dict[str, object]] = []
    for step in steps or []:
        data = step.model_dump(mode="json") if hasattr(step, "model_dump") else dict(step)
        safe_steps.append({
            key: data.get(key)
            for key in (
                "stage", "step_type", "title", "status", "evidence_refs",
                "artifact_ref", "result_summary",
            )
        })
    safe_artifacts: dict[str, dict[str, object]] = {}
    for name, artifact in (artifacts or {}).items():
        data = artifact.model_dump(mode="json") if hasattr(artifact, "model_dump") else dict(artifact)
        safe_artifacts[name] = {
            key: data.get(key)
            for key in (
                "artifact_id",
                "kind",
                "produced_by",
                "evidence_refs",
                "summary",
                "payload",
                "calculation",
                "rule_codes",
                "recommendation",
            )
            if key in data
        }
    return {"steps": safe_steps, "artifacts": safe_artifacts, "legacy": not safe_steps}


def _decision_report_from_artifacts(
    artifacts: dict[str, object] | None,
) -> DecisionReport | None:
    artifact = (artifacts or {}).get("decision_draft")
    if artifact is None:
        return None
    data = artifact.model_dump(mode="json") if hasattr(artifact, "model_dump") else dict(artifact)
    report = (data.get("payload") or {}).get("decision_report")
    return DecisionReport.model_validate(report) if report else None


def _canonical_card_confidence(
    *,
    decision_report: DecisionReport | None,
    case_package: CasePackage | None,
    finance_output: FinanceAgentOutput | None,
    risk_output: RiskAgentOutput | None,
    decision_output: DecisionAgentOutput | None,
) -> tuple[str, int | None, str, list]:
    if decision_report is not None:
        return (
            decision_report.confidence,
            decision_report.confidence_score,
            decision_report.confidence_basis,
            decision_report.confidence_factors,
        )
    coverage = (
        case_package.evidence_gate_result.completeness_score
        if case_package is not None and case_package.evidence_gate_result is not None
        else None
    )
    outputs = [
        output
        for output in (finance_output, risk_output, decision_output)
        if output is not None
    ]
    assessment = evaluate_decision_confidence(
        evidence_coverage=coverage,
        finance_evidence_refs=(
            finance_output.evidence_used if finance_output is not None else []
        ),
        risk_evidence_refs=(
            risk_output.evidence_used if risk_output is not None else []
        ),
        missing_evidence=[
            *(case_package.missing_evidence if case_package is not None else []),
            *(
            item
            for output in outputs
            for item in output.missing_evidence
            ),
        ],
        cross_agent_conflicts=[
            item
            for output in outputs
            for item in output.cross_agent_conflicts
        ],
    )
    return (
        assessment.level,
        assessment.score,
        assessment.basis,
        assessment.factors,
    )


def build_dashboard_payload(
    *,
    intake: CaseIntake,
    source_workbook: str,
    generated_at: str | None = None,
    match_result: MatchResult | None = None,
    case_package: CasePackage | None = None,
    finance_output: FinanceAgentOutput | None = None,
    risk_output: RiskAgentOutput | None = None,
    decision_output: DecisionAgentOutput | None = None,
    approval_decision: ApprovalDecision | None = None,
    decision_card: DecisionCard | None = None,
    workbench_steps: list[object] | None = None,
    artifacts: dict[str, object] | None = None,
) -> DashboardPayload:
    agent_outputs = (finance_output, risk_output, decision_output)
    if approval_decision is None and any(
        output_is_escalated(output) for output in agent_outputs
    ):
        approval_decision = ApprovalDecision(
            requires_human_approval=True,
            approval_reason=["agent_escalation"],
            approval_status="pending_founder_approval",
            approval_reason_codes=["agent_escalation"],
            approval_conditions=(
                list(decision_output.required_actions) if decision_output else []
            ),
            allowed_actions=[
                "approve_with_conditions",
                "reject",
                "request_revision",
            ],
        )

    dashboard_status = _derive_dashboard_status(
        match_result,
        case_package,
        approval_decision,
        finance_output,
        risk_output,
        decision_output,
    )
    if dashboard_status == "need_more_data":
        approval_decision = None
    terminal_state = _derive_terminal_state(dashboard_status)
    approval_status: ApprovalStatus = (
        approval_decision.approval_status if approval_decision else "not_required"
    )
    resolved_decision_card = _resolve_decision_card(
        dashboard_status,
        case_package,
        decision_card,
        decision_output,
        approval_status,
        finance_output,
        risk_output,
    )
    decision_report = _decision_report_from_artifacts(artifacts)
    if resolved_decision_card is not None:
        (
            confidence,
            confidence_score,
            confidence_basis,
            confidence_factors,
        ) = _canonical_card_confidence(
            decision_report=decision_report,
            case_package=case_package,
            finance_output=finance_output,
            risk_output=risk_output,
            decision_output=decision_output,
        )
        resolved_decision_card = resolved_decision_card.model_copy(update={
            "confidence": confidence,
            "confidence_score": confidence_score,
            "confidence_basis": confidence_basis,
            "confidence_factors": confidence_factors,
        })
    report_headlines = _report_headlines(
        dashboard_status,
        resolved_decision_card,
        finance_output,
        risk_output,
        decision_output,
        case_package,
    )

    return DashboardPayload(
        meta=DashboardMeta(
            case_id=intake.case_id,
            request_type=intake.request_type,
            requested_action=intake.requested_action,
            submission_channel=intake.submission_channel,
            generated_at=_generated_at(generated_at),
            source_workbook=source_workbook,
        ),
        status=DashboardStatusBlock(
            dashboard_status=dashboard_status,
            terminal_state=terminal_state,
            match_status=match_result.match_status if match_result else "not_matched",
            readiness_status=case_package.readiness_status if case_package else "intake_valid",
            approval_status=approval_status,
            recommended_decision=resolved_decision_card.recommended_decision
            if resolved_decision_card
            else None,
        ),
        zone_input_data=DashboardInputZone(
            intake_summary={
                "operator_note": intake.operator_note,
                "attached_documents": list(intake.attached_documents),
                "case_title": intake.case_title,
                "customer_name": intake.customer_name,
                "opportunity_description": intake.opportunity_description,
            },
            matched_entities=_matched_entities(case_package),
            data_health={
                "document_status": case_package.document_status if case_package else {},
                "missing_evidence": case_package.missing_evidence if case_package else [],
                "match_issues": match_result.match_issues if match_result else [],
                "match_status": match_result.match_status if match_result else "not_matched",
                "match_confidence": match_result.confidence if match_result else 0,
                "candidate_matches": match_result.candidate_matches if match_result else [],
                "evidence_gate_result": case_package.evidence_gate_result.model_dump(mode="json")
                if case_package and case_package.evidence_gate_result
                else None,
                "external_case_evidence": case_package.external_case_evidence if case_package else {},
                "internal_opc_context_available": bool(case_package and case_package.internal_opc_context),
            },
            operating_signals=_operating_signals(case_package),
        ),
        zone_agent_workflow=DashboardWorkflowZone(
            workflow_path=_workflow_path(
                dashboard_status,
                finance_output,
                risk_output,
                decision_output,
            ),
            agents=[
                output
                for output in (finance_output, risk_output, decision_output)
                if output is not None
            ],
            gate_events=_gate_events(case_package, approval_decision),
            current_outcome_summary=_current_outcome_summary(
                dashboard_status,
                case_package,
                finance_output,
                risk_output,
                decision_output,
            ),
            workbench=_safe_workbench_projection(workbench_steps, artifacts),
        ),
        zone_decision_dashboard=DashboardDecisionZone(
            decision_card=resolved_decision_card,
            decision_report=decision_report,
            approval_panel={
                "requires_human_approval": approval_decision.requires_human_approval
                if approval_decision
                else False,
                "approval_status": approval_status,
                "approval_reason": approval_decision.approval_reason if approval_decision else [],
                "approval_reason_codes": (
                    approval_decision.approval_reason_codes if approval_decision else []
                ),
                "approval_conditions": (
                    approval_decision.approval_conditions if approval_decision else []
                ),
                "allowed_actions": (
                    approval_decision.allowed_actions if approval_decision else []
                ),
                "approval_label": (
                    "Workflow đang chờ Founder phê duyệt trước quyết định cuối cùng"
                    if approval_status == "pending_founder_approval"
                    else "Hiện không có Founder Approval Gate nào chặn hồ sơ"
                ),
            },
            recommended_actions=_recommended_actions(
                dashboard_status,
                resolved_decision_card,
                case_package,
                match_result,
            ),
            partner_options=_partner_options(case_package),
            report_headlines=report_headlines,
        ),
        report_snippets=_report_snippets(report_headlines),
    )
