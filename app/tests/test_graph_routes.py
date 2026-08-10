import pandas as pd
from types import SimpleNamespace
import opc_mis.graph as workflow_graph

from opc_mis.contracts import (
    CaseIntake,
    DecisionAgentOutput,
    FinanceAgentOutput,
    RiskAgentOutput,
)
from opc_mis.graph import AgentBundle, build_workflow
from opc_mis.agents.finance.production import ProductionFinanceResult
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.repository import WorkbookRepository
from opc_mis.workbench_events import WorkbenchEmitter


def build_repository(include_customer=True, include_cashflow=True, contract_value=420000000):
    sheets = {
        "03_CUSTOMERS": pd.DataFrame(
            [
                {
                    "customer_id": "CUS-005",
                    "customer_name": "Customer 5",
                    "customer_type": "SME",
                    "province": "Dong Nai",
                    "industry": "Retail",
                    "strategic_value": "High",
                    "revenue_model": "Recurring",
                    "payment_reliability": "Medium",
                    "banking_fit_hint": "Working capital",
                }
            ]
        )
        if include_customer
        else []
    }
    sheets["04_CONTRACTS"] = pd.DataFrame(
        [
            {
                "contract_id": "CON-004",
                "customer_id": "CUS-005",
                "start_date": "2026-06-01",
                "end_date": "2026-12-31",
                "status": "Draft",
                "description": "Pilot rollout",
                "contract_value": contract_value,
                "gross_margin": 0.31,
                "payment_terms": "30 days",
            }
        ]
    )
    sheets["06_ORDERS"] = pd.DataFrame(
        [
            {
                "order_id": "ORD-001",
                "contract_id": "CON-004",
                "customer_id": "CUS-005",
                "order_date": "2026-06-04",
                "due_date": "2026-06-20",
                "status": "Planned",
                "service_id": "SVC-001",
                "order_revenue": 200000000,
                "estimated_cost": 140000000,
                "delivery_note": "Ready for rollout",
            }
        ]
    )
    sheets["07_INVOICES"] = pd.DataFrame(
        [
            {
                "invoice_id": "INV-001",
                "order_id": "ORD-001",
                "customer_id": "CUS-005",
                "issue_date": "2026-06-07",
                "due_date": "2026-06-30",
                "status": "Issued",
                "invoice_amount": 200000000,
                "paid_date": None,
            }
        ]
    )
    sheets["13_RISK_RULES"] = pd.DataFrame(
        [
            {
                "rule_id": "RR-005",
                "risk_type": "Large financial decision",
                "trigger_condition": "requested_amount > 300000000",
                "severity": "High",
                "required_action": "Human approval required",
                "owner_agent": "CEO/Planner Agent",
            }
        ]
    )
    sheets["14_ALERTS"] = pd.DataFrame(
        [
            {
                "alert_id": "AL-001",
                "alert_date": "2026-06-05",
                "alert_type": "cash_warning",
                "related_record": "CON-004",
                "severity": "Medium",
                "risk_score": 65,
                "description": "Cash is tight.",
                "recommended_action": "Review working capital options",
            }
        ]
    )
    sheets["11_BANK_PRODUCTS"] = pd.DataFrame(
        [
            {
                "bank_product_id": "BP-001",
                "bank": "VietinBank",
                "product_name": "Working capital line",
                "target_segment": "SME",
                "description": "Short-term cashflow support",
                "annual_rate_or_fee": 0.12,
                "processing_fee_rate": 0.01,
                "collateral_ratio": 0.5,
                "minimum_amount": 100000000,
                "automation_level": "assisted",
                "fit_note": "Strong fit for recurring retail customers",
            }
        ]
    )
    if include_cashflow:
        sheets["09_CASHFLOW"] = pd.DataFrame(
            [
                {
                    "month": "2026-06",
                    "expected_cash_in": 240000000,
                    "expected_cash_out": 210000000,
                    "direct_cost": 140000000,
                    "opex": 40000000,
                    "cash_reserve_minimum": 100000000,
                    "projected_closing_cash": 120000000,
                    "management_note": "Stable",
                }
            ]
        )

    return WorkbookRepository.from_frames(sheets)


def build_intake():
    return CaseIntake(
        case_id="CASE-001",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
    )


def test_benchmark_case_stops_when_typed_finance_drivers_are_missing():
    intake = CaseIntake(
        case_id="BENCHMARK-MISSING-SCHEDULE",
        request_type="contract_acceptance_review",
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        opportunity_description="Review a future expansion without a confirmed contract schedule.",
        submission_channel="benchmark",
        attached_documents=["scope_note"],
    )
    calls = {"finance": 0}
    base_agents = build_agents()
    agents = AgentBundle(
        data_finance=lambda package: (calls.__setitem__("finance", calls["finance"] + 1), base_agents.data_finance(package))[1],
        risk_compliance=base_agents.risk_compliance,
        decision_partner=base_agents.decision_partner,
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": intake})

    assert calls["finance"] == 0
    assert result["terminal_state"] == "need_more_data"
    assert result["finance_output"].missing_evidence


def build_agents():
    finance = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=["Cash pressure exists"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=220000000,
        cashflow_warning=["Projected cash below reserve"],
    )
    risk = RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Risk summary",
        key_findings=["Large financial decision detected"],
        evidence_used=["13_RISK_RULES"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="decision_synthesis",
        risk_level="high",
        risk_flags=["large_financial_decision"],
    )
    decision = DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="completed",
        summary="Decision summary",
        key_findings=["Conditional acceptance is feasible"],
        evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="founder_approval",
        recommended_decision="accept_with_conditions",
        required_actions=["Open working capital line"],
        partner_recommendation="VietinBank SME working capital line",
        risk_notes=["Reserve buffer is tight"],
    )
    return AgentBundle(
        data_finance=lambda _case_package: finance,
        risk_compliance=lambda _case_package, _finance_output: risk,
        decision_partner=lambda _case_package, _finance_output, _risk_output: decision,
    )


def build_non_escalating_agents(*, funding_need=220000000):
    finance = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=["Cash pressure exists"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=funding_need,
        cashflow_warning=["Projected cash below reserve"],
    )
    risk = RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Risk summary",
        key_findings=["No deterministic high-risk trigger"],
        evidence_used=["13_RISK_RULES"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="decision_synthesis",
        risk_level="medium",
        risk_flags=[],
    )
    decision = DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="completed",
        summary="Decision summary",
        key_findings=["Conditional acceptance is feasible"],
        evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="founder_approval",
        recommended_decision="accept_with_conditions",
        required_actions=["Open working capital line"],
        partner_recommendation="VietinBank SME working capital line",
        risk_notes=["Reserve buffer is tight"],
    )
    return AgentBundle(
        data_finance=lambda _case_package: finance,
        risk_compliance=lambda _case_package, _finance_output: risk,
        decision_partner=lambda _case_package, _finance_output, _risk_output: decision,
    )


def test_workflow_routes_to_not_matched_terminal():
    intake = build_intake().model_copy(update={"customer_id": "CUS-999"})
    app = build_workflow(build_repository(include_customer=False), build_agents())

    result = app.invoke({"intake": intake})

    assert result["terminal_state"] == "not_matched"
    assert result["match_result"].match_status == "not_matched"


def test_workflow_uses_production_finance_executor_when_authorised_documents_exist():
    finance = build_non_escalating_agents(funding_need=0).data_finance(None)
    assessment = FinanceAssessment(
        artifact_id="CASE-001:finance:v1",
        produced_by="finance_harness",
        evidence_refs=["EVD-001", "09_CASHFLOW"],
        summary="Validated Finance Assessment.",
        calculation={"peak_funding_gap": 42, "lowest_cash_period": "2026-06"},
    )

    class Executor:
        calls = 0

        def run(self, **kwargs):
            self.calls += 1
            kwargs["activity_sink"](SimpleNamespace(
                status="completed", summary="Finance Assessment ready.", title="Create Finance Assessment",
                evidence_refs=["EVD-001"], model_dump=lambda mode: {
                    "activity_id": "finance.assessment", "phase": "assessment", "status": "completed",
                    "title": "Create Finance Assessment", "summary": "Finance Assessment ready.",
                    "evidence_refs": ["EVD-001"], "result": {"artifact_id": assessment.artifact_id},
                },
            ))
            return ProductionFinanceResult(finance_output=finance, assessment=assessment)

    executor = Executor()
    result = build_workflow(
        build_repository(), build_non_escalating_agents(funding_need=0), finance_executor=executor,
    ).invoke({
        "intake": build_intake(),
        "source_documents": [{"document_id": "DOC-001", "blocks": []}],
    })

    assert executor.calls == 1
    assert result["artifacts"]["finance_assessment"].artifact_id == "CASE-001:finance:v1"


def test_workflow_uses_production_risk_executor_after_finance_handoff(monkeypatch):
    agents = build_non_escalating_agents(funding_need=0)
    finance_assessment = FinanceAssessment(
        artifact_id="CASE-001:finance:v1", produced_by="finance_harness",
        evidence_refs=["EVD-001", "09_CASHFLOW"], summary="Validated Finance Assessment.",
        calculation={"peak_funding_gap": 42, "lowest_cash_period": "2026-06"},
    )
    risk_assessment = RiskAssessment(
        artifact_id="CASE-001:risk:v1", produced_by="risk_harness",
        evidence_refs=["EVD-001", "13_RISK_RULES", "14_ALERTS"],
        summary="Validated Risk Assessment.", rule_codes=["CASH_RESERVE_BREACH"],
        payload={"risk_level": "high", "risk_flags": ["CASH_RESERVE_BREACH"]},
    )

    class FinanceExecutor:
        def run(self, **_kwargs):
            return ProductionFinanceResult(finance_output=agents.data_finance(None), assessment=finance_assessment)

    class RiskExecutor:
        calls = 0

        def run(self, **kwargs):
            self.calls += 1
            assert kwargs["finance_assessment"].artifact_id == finance_assessment.artifact_id
            kwargs["activity_sink"](SimpleNamespace(
                status="completed", summary="Risk controls completed.", title="Run risk controls",
                evidence_refs=["13_RISK_RULES"], model_dump=lambda mode: {
                    "activity_id": "risk.controls", "phase": "controls", "status": "completed",
                    "title": "Run risk controls", "summary": "Risk controls completed.",
                    "evidence_refs": ["13_RISK_RULES"], "result": {"rule_codes": ["CASH_RESERVE_BREACH"]},
                },
            ))
            risk = agents.risk_compliance(None, None).model_copy(update={
                "status": "completed", "risk_level": "high", "rule_hits": ["CASH_RESERVE_BREACH"],
            })
            return SimpleNamespace(risk_output=risk, assessment=risk_assessment, blocked_reason=None)

    class DecisionExecutor:
        def run(self, **_kwargs):
            decision = agents.decision_partner(None, None, None)
            draft = DecisionDraft(
                artifact_id="CASE-001:decision:v1", produced_by="decision_harness",
                evidence_refs=["EVD-001", "13_RISK_RULES"], summary="Validated Decision Draft.",
                recommendation=decision.recommended_decision,
            )
            return SimpleNamespace(decision_output=decision, draft=draft, blocked_reason=None)

    risk_executor = RiskExecutor()
    registered_stages = []
    required_stages = []
    original_register = workflow_graph.register_handoff
    original_require = workflow_graph.require_handoff

    def observe_handoff(*args, **kwargs):
        registered_stages.append(kwargs["producer_stage"])
        return original_register(*args, **kwargs)

    def observe_requirement(consumer_stage, artifacts):
        required_stages.append(consumer_stage)
        return original_require(consumer_stage, artifacts)

    monkeypatch.setattr(workflow_graph, "register_handoff", observe_handoff)
    monkeypatch.setattr(workflow_graph, "require_handoff", observe_requirement)
    result = build_workflow(
        build_repository(), agents, finance_executor=FinanceExecutor(), risk_executor=risk_executor, decision_executor=DecisionExecutor(),
    ).invoke({
        "intake": build_intake(),
        "source_documents": [{"document_id": "DOC-001", "blocks": [{"evidence_id": "EVD-001"}]}],
    })

    assert risk_executor.calls == 1
    assert result["artifacts"]["risk_assessment"].artifact_id == "CASE-001:risk:v1"
    assert registered_stages == ["finance", "risk", "decision"]
    assert required_stages == ["risk", "decision", "approval"]


def test_workflow_runs_agents_for_complete_new_external_entity():
    intake = CaseIntake(
        case_id="CASE-MINH-TAM",
        request_type="RFQ",
        requested_action="review_opportunity",
        customer_name="Công ty TNHH Cơ khí Minh Tâm",
        opportunity_description="Số hóa báo giá và đơn hàng cho hai nhà máy.",
        payment_terms="Thanh toán theo các mốc triển khai và nghiệm thu.",
        submission_channel="raw_document_flow",
        attached_documents=["company_profile", "request_for_proposal"],
    )
    agents, calls = build_outcome_test_agents()
    app = build_workflow(build_repository(), agents)

    result = app.invoke(
        {
            "intake": intake,
            "evidence_map": {
                "customer_name": ["EVD-COMPANY"],
                "opportunity_description": ["EVD-RFP"],
                "payment_terms": ["EVD-RFP"],
            },
        }
    )

    assert result["match_result"].match_status == "new_external_entity"
    assert result["evidence_gate_result"].status == "case_package_ready"
    assert result["case_package"].internal_opc_context == {}
    assert result["case_package"].missing_evidence == []
    assert "finance_output" in result
    assert calls == {"risk": 1, "decision": 1}


def test_workflow_routes_to_need_more_data_terminal():
    app = build_workflow(build_repository(include_cashflow=False), build_agents())

    result = app.invoke({"intake": build_intake()})

    assert result["terminal_state"] == "need_more_data"
    assert result["case_package"].readiness_status == "reviewable"


def test_workflow_routes_through_approval_gate_and_builds_decision_card():
    app = build_workflow(build_repository(), build_agents())

    result = app.invoke({"intake": build_intake()})

    assert result["approval_status"] == "pending_founder_approval"
    assert result["decision_card"].approval_status == "pending_founder_approval"
    assert result["decision_card"].recommended_decision == "accept_with_conditions"


def test_workflow_does_not_use_contract_value_as_rr005_requested_amount():
    app = build_workflow(
        build_repository(contract_value=300_000_001),
        build_non_escalating_agents(funding_need=120_000_000),
    )

    result = app.invoke({"intake": build_intake()})

    assert result["approval_status"] == "not_required"
    assert "major_financial_decision" not in result["approval_reason"]


def test_workflow_marks_approval_pending_as_terminal_stop_state():
    app = build_workflow(build_repository(), build_agents())

    result = app.invoke({"intake": build_intake()})

    assert result["terminal_state"] == "approval_pending"


def updated_output(output, **updates):
    data = output.model_dump()
    data.update(updates)
    return type(output).model_validate(data)


def build_outcome_test_agents(
    *,
    finance_updates=None,
    risk_updates=None,
    decision_updates=None,
):
    baseline = build_non_escalating_agents(funding_need=0)
    finance = updated_output(
        baseline.data_finance(None),
        **(finance_updates or {}),
    )
    risk = updated_output(
        baseline.risk_compliance(None, finance),
        **(risk_updates or {}),
    )
    decision = updated_output(
        baseline.decision_partner(None, finance, risk),
        **(decision_updates or {}),
    )
    calls = {"risk": 0, "decision": 0}

    def risk_compliance(_case_package, _finance_output):
        calls["risk"] += 1
        return risk

    def decision_partner(_case_package, _finance_output, _risk_output):
        calls["decision"] += 1
        return decision

    return (
        AgentBundle(
            data_finance=lambda _case_package: finance,
            risk_compliance=risk_compliance,
            decision_partner=decision_partner,
        ),
        calls,
    )


def test_workflow_stops_when_finance_agent_requires_more_data():
    agents, calls = build_outcome_test_agents(
        finance_updates={
            "status": "need_more_data",
            "missing_evidence": ["bank_statement"],
        }
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "need_more_data"
    assert calls == {"risk": 0, "decision": 0}
    assert "approval_status" not in result


def test_workflow_stops_when_risk_agent_is_blocked():
    agents, calls = build_outcome_test_agents(
        risk_updates={"status": "blocked"},
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "need_more_data"
    assert calls == {"risk": 1, "decision": 0}
    assert "decision_output" not in result


def test_workflow_honors_need_more_data_recommendation_before_approval():
    agents, calls = build_outcome_test_agents(
        decision_updates={
            "status": "escalated",
            "recommended_decision": "need_more_data",
            "required_actions": ["Collect operating capacity evidence"],
        },
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "need_more_data"
    assert result["decision_output"].status == "need_more_data"
    assert calls == {"risk": 1, "decision": 1}
    assert "approval_status" not in result
    assert result["decision_card"].recommended_decision == "need_more_data"


def test_workflow_routes_actionable_escalation_to_founder_approval():
    agents, _calls = build_outcome_test_agents(
        decision_updates={
            "status": "escalated",
            "recommended_decision": "accept_with_conditions",
        },
    )
    repository = build_repository(contract_value=120_000_000)

    result = build_workflow(repository, agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "approval_pending"
    assert result["approval_status"] == "pending_founder_approval"
    assert "agent_escalation" in result["approval_reason"]


def test_workflow_stops_before_risk_when_finance_agent_escalates():
    agents, calls = build_outcome_test_agents(
        finance_updates={"status": "escalated", "requires_human_approval": True},
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "approval_pending"
    assert result["approval_status"] == "pending_founder_approval"
    assert result["approval_reason"] == ["agent_escalation"]
    assert calls == {"risk": 0, "decision": 0}


def test_workflow_creates_decision_draft_before_founder_gate_when_risk_agent_escalates():
    agents, calls = build_outcome_test_agents(
        risk_updates={"status": "escalated", "requires_human_approval": True},
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "approval_pending"
    assert result["approval_status"] == "pending_founder_approval"
    assert "agent_escalation" in result["approval_reason"]
    assert result["artifacts"]["decision_draft"].kind == "decision_draft"
    assert calls == {"risk": 1, "decision": 1}


def test_need_more_data_takes_precedence_over_escalation():
    agents, calls = build_outcome_test_agents(
        finance_updates={
            "status": "escalated",
            "missing_evidence": ["bank_statement"],
            "requires_human_approval": True,
        },
    )

    result = build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert result["terminal_state"] == "need_more_data"
    assert "approval_status" not in result
    assert calls == {"risk": 0, "decision": 0}


def test_agent_handoff_uses_the_exact_upstream_output_objects():
    baseline = build_non_escalating_agents(funding_need=0)
    finance = baseline.data_finance(None)
    risk = baseline.risk_compliance(None, finance)
    received = {}

    def risk_agent(_case_package, finance_output):
        received["finance"] = finance_output
        return risk

    def decision_agent(_case_package, finance_output, risk_output):
        received["decision_finance"] = finance_output
        received["decision_risk"] = risk_output
        return baseline.decision_partner(None, finance_output, risk_output)

    agents = AgentBundle(
        data_finance=lambda _case_package: finance,
        risk_compliance=risk_agent,
        decision_partner=decision_agent,
    )

    build_workflow(build_repository(), agents).invoke({"intake": build_intake()})

    assert received["finance"] is finance
    assert received["decision_finance"] is finance
    assert received["decision_risk"] is risk


def test_finance_emits_business_steps_and_handoff_without_technical_trace():
    workbench = WorkbenchEmitter(run_id="RUN-WORKBENCH-001")

    build_workflow(
        build_repository(),
        build_non_escalating_agents(funding_need=0),
        workbench_emitter=workbench,
    ).invoke({"intake": build_intake()})

    finance_steps = [step.step_type for step in workbench.steps_for("finance")]
    assert finance_steps == [
        "read_evidence",
        "retrieve_team_pack",
        "reconcile_schedule",
        "run_calculation",
        "produce_artifact",
        "handoff",
    ]
    assert all("openai" not in step.step_type for step in workbench.steps)


def test_graph_registers_finance_artifact_before_risk_handoff():
    result = build_workflow(
        build_repository(),
        build_non_escalating_agents(funding_need=0),
    ).invoke({"intake": build_intake()})

    assert result["artifacts"]["finance_assessment"].kind == "finance_assessment"
    assert result["artifacts"]["risk_assessment"].kind == "risk_assessment"
    assert result["artifacts"]["decision_draft"].kind == "decision_draft"


def test_risk_and_decision_emit_safe_artifact_handoffs():
    workbench = WorkbenchEmitter(run_id="RUN-WORKBENCH-002")

    build_workflow(
        build_repository(),
        build_non_escalating_agents(funding_need=0),
        workbench_emitter=workbench,
    ).invoke({"intake": build_intake()})

    assert [step.step_type for step in workbench.steps_for("risk")][-2:] == [
        "produce_artifact",
        "handoff",
    ]
    assert [step.step_type for step in workbench.steps_for("decision")][-1] == "produce_artifact"
    assert all(not step.artifact_ref or "trace" not in step.artifact_ref.lower() for step in workbench.steps)
