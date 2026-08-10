from __future__ import annotations

from types import SimpleNamespace

import pytest

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.contracts import (
    CaseIntake,
    CasePackage,
    DecisionAgentOutput,
    FinanceAgentOutput,
    RiskAgentOutput,
)
from opc_mis.decision_reporting import compose_decision_report
from opc_mis.finals_runner import (
    _effective_revision_changes,
    execute_case_revision,
    resolve_revision_artifact_records,
)
from opc_mis.persistence import SQLitePersistenceStore


def _case_package() -> CasePackage:
    return CasePackage(
        case_meta={
            "case_id": "CASE-001",
            "request_type": "review",
            "requested_action": "assess",
            "submission_channel": "raw_document_flow",
        },
        contract={"contract_id": "CON-001", "contract_value": 1_200_000_000},
        orders=[
            {
                "order_id": "ORD-001",
                "due_date": "2026-08-31",
                "order_revenue": 1_200_000_000,
                "estimated_cost": 800_000_000,
            }
        ],
        cashflow_series=[
            {
                "month": "2026-08",
                "expected_cash_in": 0,
                "expected_cash_out": 0,
                "cash_reserve_minimum": 500_000_000,
                "projected_closing_cash": 300_000_000,
            }
        ],
        risk_rules=[],
        alerts=[],
        bank_products=[
            {
                "product_id": "PROD-001",
                "product_name": "SME working capital line",
                "bank_name": "VietinBank",
            }
        ],
        document_status={"has_contract_scan": True, "has_financial_evidence": True},
        missing_evidence=[],
        match_status="matched",
        readiness_status="decision_ready",
        source_workbook="Team Pack",
    )


def _intake() -> CaseIntake:
    return CaseIntake(
        case_id="CASE-001",
        request_type="review",
        requested_action="assess",
        customer_id="CUS-001",
        contract_id="CON-001",
        submission_channel="raw_document_flow",
    )


def _finance(version: int, gap: float) -> FinanceAssessment:
    return FinanceAssessment(
        artifact_id=f"CASE-001:finance:v{version}",
        produced_by="finance_agent",
        evidence_refs=["09_CASHFLOW"],
        summary="Finance complete.",
        calculation={"peak_funding_gap": gap, "evidence_coverage": 1.0},
    )


def _risk(version: int, level: str) -> RiskAssessment:
    return RiskAssessment(
        artifact_id=f"CASE-001:risk:v{version}",
        produced_by="risk_agent",
        evidence_refs=["13_RISK_RULES"],
        summary="Risk complete.",
        rule_codes=["RR-002"],
        payload={"risk_level": level},
    )


def test_effective_revision_changes_replay_every_confirmed_ancestor() -> None:
    revisions = {
        "REV-001": {"revision_id": "REV-001", "parent_revision_id": None},
        "REV-002": {"revision_id": "REV-002", "parent_revision_id": "REV-001"},
        "REV-003": {"revision_id": "REV-003", "parent_revision_id": "REV-002"},
    }
    deltas = {
        "REV-001": [],
        "REV-002": [{
            "change_type": "cost_change", "field": "cost_change_percent",
            "before": 0, "after": 15, "unit": "percent", "source_refs": ["CRISIS-COST"],
        }],
        "REV-003": [{
            "change_type": "payment_change", "field": "payment_delay_days",
            "before": 0, "after": 61, "unit": "days", "source_refs": ["CRISIS-PAYMENT"],
        }],
    }
    store = SimpleNamespace(
        revision_for_case=lambda _case_id, revision_id: revisions.get(revision_id),
        fact_deltas=lambda _case_id, revision_id: deltas[revision_id],
    )

    effective = _effective_revision_changes(store, "CASE-001", "REV-003")

    assert [change.field for change in effective] == [
        "cost_change_percent", "payment_delay_days"
    ]


def _seed(store: SQLitePersistenceStore) -> None:
    store.create_case(
        {
            "case_submission_id": "CASE-001",
            "case_title": "Case",
            "request_type": "review",
            "requested_action": "assess",
            "customer_hint": "",
            "created_by": "admin",
            "created_at": "2026-07-30T09:00:00+07:00",
            "current_status": "decision_ready",
        }
    )
    for revision_id, number, parent in [
        ("REV-001", 1, None),
        ("REV-002", 2, "REV-001"),
    ]:
        store.create_case_revision(
            {
                "revision_id": revision_id,
                "case_id": "CASE-001",
                "revision_number": number,
                "parent_revision_id": parent,
                "source": "initial_upload" if number == 1 else "founder_revision",
                "status": "confirmed",
                "created_by": "admin",
                "created_at": f"2026-07-30T09:0{number}:00+07:00",
                "confirmed_at": f"2026-07-30T09:0{number}:00+07:00",
            }
        )
    store.save_fact_snapshot(
        {
            "revision_id": "REV-001",
            "case_id": "CASE-001",
            "facts": {"payment_terms": "Net 30"},
            "evidence_map": {"payment_terms": ["EVD-001"]},
            "created_at": "2026-07-30T09:01:00+07:00",
        }
    )
    store.save_fact_snapshot(
        {
            "revision_id": "REV-002",
            "case_id": "CASE-001",
            "facts": {"payment_terms": "Net 60"},
            "evidence_map": {"payment_terms": ["CRISIS-001"]},
            "created_at": "2026-07-30T09:02:00+07:00",
        }
    )
    store.save_fact_deltas(
        "CASE-001",
        "REV-002",
        [
            {
                "change_type": "payment_change",
                "field": "payment_terms",
                "before": "Net 30",
                "after": "Net 60",
                "unit": "text",
                "source_refs": ["CRISIS-001"],
            }
        ],
        created_at="2026-07-30T09:02:00+07:00",
    )
    for artifact in (_finance(1, 1_000_000_000), _risk(1, "high")):
        store.save_agent_artifact(
            {
                "artifact_id": artifact.artifact_id,
                "case_id": "CASE-001",
                "revision_id": "REV-001",
                "run_id": "RUN-001",
                "kind": artifact.kind,
                "produced_by": artifact.produced_by,
                "version": 1,
                "evidence_refs": artifact.evidence_refs,
                "artifact_payload": artifact.model_dump(mode="json"),
                "created_at": "2026-07-30T09:01:00+07:00",
            }
        )
    baseline_draft = DecisionDraft(
        artifact_id="CASE-001:decision:v1",
        produced_by="decision_agent",
        evidence_refs=["CASE-001:finance:v1", "CASE-001:risk:v1"],
        summary="Accept with conditions.",
        recommendation="accept_with_conditions",
        payload={
            "required_actions": ["Confirm funding."],
            "partner_recommendation": "SME working capital line",
        },
    )
    baseline_report = compose_decision_report(
        case_id="CASE-001",
        revision_id="REV-001",
        decision_version=1,
        decision_draft=baseline_draft,
        finance_assessment=_finance(1, 1_000_000_000),
        risk_assessment=_risk(1, "high"),
        partner_products=_case_package().bank_products,
        confirmed_changes=[],
    )
    store.save_decision_report(
        {
            "report_id": baseline_report.report_id,
            "case_id": "CASE-001",
            "revision_id": "REV-001",
            "run_id": "RUN-001",
            "decision_version": 1,
            "report_payload": baseline_report.model_dump(mode="json"),
            "created_at": "2026-07-30T09:01:00+07:00",
        }
    )


def test_execute_revision_persists_new_artifacts_report_and_comparison(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _seed(store)

    class FinanceExecutor:
        def run(self, **kwargs):
            assert kwargs["revision_number"] == 2
            kwargs["observability_sink"](
                SimpleNamespace(
                    kind="narration",
                    summary="Đang kiểm tra tác động dòng tiền.",
                    payload_ref="MSG-FIN-REVISION-001",
                    evidence_refs=[],
                    metadata={
                        "public_reasoning": {
                            "message_id": "MSG-FIN-REVISION-001",
                            "stage": "finance",
                            "kind": "plan",
                            "text": "Đang kiểm tra tác động dòng tiền.",
                            "next_action": "run_project_cashflow",
                            "confidence": "high",
                            "visibility": "operator",
                        }
                    },
                )
            )
            kwargs["observability_sink"](
                SimpleNamespace(
                    kind="tool_call",
                    summary="Đang chạy Project Cashflow Calculator.",
                    payload_ref="TOOL-FIN-REVISION-001",
                    evidence_refs=["09_CASHFLOW"],
                    metadata={"tool_name": "run_project_cashflow"},
                )
            )
            kwargs["activity_sink"](
                SimpleNamespace(
                    activity_id="finance.cashflow_calculation",
                    phase="calculation",
                    status="completed",
                    title="Mô phỏng dòng tiền",
                    summary="Đã tính lại dòng tiền sau thay đổi.",
                    evidence_refs=["09_CASHFLOW"],
                    result={"peak_funding_gap": 1_718_000_000},
                )
            )
            return SimpleNamespace(
                assessment=_finance(2, 1_718_000_000),
                finance_output=FinanceAgentOutput(
                    agent_name="Data & Finance Agent",
                    status="completed",
                    summary="Finance complete.",
                    confidence="high",
                    next_recommended_route="risk_review",
                    funding_need=1_718_000_000,
                ),
                blocked_reason=None,
            )

    class RiskExecutor:
        def run(self, **kwargs):
            return SimpleNamespace(
                assessment=_risk(2, "critical"),
                risk_output=RiskAgentOutput(
                    agent_name="Risk & Compliance Agent",
                    status="escalated",
                    summary="Risk complete.",
                    confidence="high",
                    next_recommended_route="decision_synthesis",
                    risk_level="critical",
                ),
                blocked_reason=None,
            )

    class DecisionExecutor:
        def run(self, **kwargs):
            draft = DecisionDraft(
                artifact_id="CASE-001:decision:v2",
                produced_by="decision_agent",
                evidence_refs=["CASE-001:finance:v2", "CASE-001:risk:v2"],
                summary="Accept with conditions.",
                recommendation="accept_with_conditions",
                payload={
                    "required_actions": ["Confirm funding coverage."],
                    "partner_recommendation": "SME working capital line",
                    "risk_level": "critical",
                },
            )
            report = compose_decision_report(
                case_id="CASE-001",
                revision_id=kwargs["revision_id"],
                decision_version=kwargs["decision_version"],
                decision_draft=draft,
                finance_assessment=kwargs["finance_assessment"],
                risk_assessment=kwargs["risk_assessment"],
                partner_products=kwargs["case_package"].bank_products,
                confirmed_changes=kwargs["confirmed_changes"],
            )
            draft.payload["decision_report"] = report.model_dump(mode="json")
            return SimpleNamespace(
                draft=draft,
                decision_output=DecisionAgentOutput(
                    agent_name="Decision & Partner Agent",
                    status="escalated",
                    summary="Accept with conditions.",
                    confidence="high",
                    next_recommended_route="founder_approval",
                    recommended_decision="accept_with_conditions",
                    required_actions=["Confirm funding coverage."],
                    partner_recommendation="SME working capital line",
                ),
                blocked_reason=None,
            )

    live_events = []
    result = execute_case_revision(
        store=store,
        persistence_case_id="CASE-001",
        case_package=_case_package(),
        intake=_intake(),
        revision_id="REV-002",
        run_id="RUN-002",
        trace_id="TRACE-002",
        source_documents=[{"document_id": "DOC-001", "blocks": []}],
        source_workbook="Team Pack",
        finance_executor=FinanceExecutor(),
        risk_executor=RiskExecutor(),
        decision_executor=DecisionExecutor(),
        created_at="2026-07-30T09:10:00+07:00",
        event_sink=live_events.append,
    )

    assert result.payload.zone_decision_dashboard.decision_report.decision_version == 2
    assert result.payload.zone_decision_dashboard.decision_report.case_id == "CASE-001"
    comparison = result.payload.zone_decision_dashboard.decision_comparison
    assert comparison is not None
    assert comparison.recommendation_changed is False
    assert "điều khoản thanh toán" in comparison.stability_reason
    assert {item["kind"] for item in store.artifacts_for_revision("CASE-001", "REV-002")} == {
        "finance_assessment",
        "risk_assessment",
        "decision_draft",
    }
    assert store.decision_report_by_version("CASE-001", 2) is not None
    assert store.get_run("RUN-002")["revision_id"] == "REV-002"
    assert any(
        event["event_type"] == "finance_activity"
        and event["activity"]["title"] == "Mô phỏng dòng tiền"
        for event in live_events
    )
    persisted_events = store.events_for_run("RUN-002")
    assert any(
        event["event_type"] == "terminal_message_completed"
        and event["terminal_text"] == "Đang kiểm tra tác động dòng tiền."
        for event in persisted_events
    )
    assert any(
        event["event_type"] == "tool_call_started"
        and event["tool_calls"][0]["tool_name"] == "run_project_cashflow"
        for event in persisted_events
    )
    assert any(
        event["event_type"] == "evidence_gate_revision_reused"
        and event["status"] == "completed"
        for event in persisted_events
    )
    finance_revision_event = next(
        event
        for event in persisted_events
        if event["event_type"] == "finance_revision_completed"
    )
    assert finance_revision_event["execution_mode"] == "executed"
    assert finance_revision_event["artifact_kind"] == "finance_assessment"
    assert finance_revision_event["rerun_starting_stage"] == "finance"
    assert any(
        event["event_type"] == "founder_approval_requested"
        and event["status"] == "pending"
        for event in persisted_events
    )


def test_parent_artifact_hydration_follows_selective_revision_lineage(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _seed(store)
    risk_v2 = _risk(2, "critical")
    store.save_agent_artifact(
        {
            "artifact_id": risk_v2.artifact_id,
            "case_id": "CASE-001",
            "revision_id": "REV-002",
            "run_id": "RUN-002",
            "kind": risk_v2.kind,
            "produced_by": risk_v2.produced_by,
            "version": 2,
            "evidence_refs": risk_v2.evidence_refs,
            "artifact_payload": risk_v2.model_dump(mode="json"),
            "created_at": "2026-07-30T09:10:00+07:00",
        }
    )

    resolved = resolve_revision_artifact_records(
        store,
        "CASE-001",
        "REV-002",
    )

    assert resolved["risk_assessment"]["revision_id"] == "REV-002"
    assert resolved["finance_assessment"]["revision_id"] == "REV-001"


def test_revision_failure_finishes_run_and_preserves_blocked_event(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _seed(store)

    class BlockedFinance:
        def run(self, **kwargs):
            return SimpleNamespace(
                assessment=None,
                finance_output=FinanceAgentOutput(
                    agent_name="Data & Finance Agent",
                    status="need_more_data",
                    summary="Missing validated cost driver.",
                    confidence="low",
                    next_recommended_route="need_more_data",
                ),
                blocked_reason="Missing validated cost driver.",
            )

    with pytest.raises(ValueError, match="Missing validated cost driver"):
        execute_case_revision(
            store=store,
            persistence_case_id="CASE-001",
            case_package=_case_package(),
            intake=_intake(),
            revision_id="REV-002",
            run_id="RUN-FAILED",
            trace_id="TRACE-FAILED",
            source_documents=[{"document_id": "DOC-001", "blocks": []}],
            source_workbook="Team Pack",
            finance_executor=BlockedFinance(),
            risk_executor=object(),
            decision_executor=object(),
            created_at="2026-07-30T09:10:00+07:00",
        )

    assert store.get_run("RUN-FAILED")["run_status"] == "failed"
    assert store.events_for_run("RUN-FAILED")[-1]["event_type"] == (
        "revision_workflow_failed"
    )


def test_revision_failure_records_the_agent_stage_that_actually_failed(tmp_path) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    _seed(store)

    class FinanceExecutor:
        def run(self, **kwargs):
            return SimpleNamespace(
                assessment=_finance(2, 1_300_000_000),
                finance_output=FinanceAgentOutput(
                    agent_name="Data & Finance Agent",
                    status="completed",
                    summary="Finance complete.",
                    confidence="high",
                    next_recommended_route="risk_review",
                    funding_need=1_300_000_000,
                ),
                blocked_reason=None,
            )

    class BlockedRisk:
        def run(self, **kwargs):
            return SimpleNamespace(
                assessment=None,
                risk_output=RiskAgentOutput(
                    agent_name="Risk & Compliance Agent",
                    status="need_more_data",
                    summary="Risk provider unavailable.",
                    confidence="low",
                    next_recommended_route="need_more_data",
                ),
                blocked_reason="Risk provider unavailable.",
            )

    with pytest.raises(ValueError, match="Risk provider unavailable"):
        execute_case_revision(
            store=store,
            persistence_case_id="CASE-001",
            case_package=_case_package(),
            intake=_intake(),
            revision_id="REV-002",
            run_id="RUN-RISK-FAILED",
            trace_id="TRACE-RISK-FAILED",
            source_documents=[],
            source_workbook="Team Pack",
            finance_executor=FinanceExecutor(),
            risk_executor=BlockedRisk(),
            decision_executor=object(),
            created_at="2026-07-30T09:10:00+07:00",
        )

    failed = store.events_for_run("RUN-RISK-FAILED")[-1]
    assert failed["event_type"] == "revision_workflow_failed"
    assert failed["stage"] == "risk"
    assert store.get_run("RUN-RISK-FAILED")["result_payload"]["blocked_stage"] == "risk"
