from opc_mis.contracts import (
    ApprovalDecision,
    CaseIntake,
    CasePackage,
    DecisionAgentOutput,
    DecisionCard,
    FinanceAgentOutput,
    MatchResult,
    RiskAgentOutput,
)
from opc_mis.dashboard_payload import build_dashboard_payload
from opc_mis.decision_reporting import compose_decision_report
from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment


def sample_intake(case_id: str = "DEMO-001", request_type: str = "contract_acceptance_review"):
    return CaseIntake(
        case_id=case_id,
        request_type=request_type,
        requested_action="decide_accept_or_conditional_accept",
        customer_id="CUS-005",
        contract_id="CON-004",
        submission_channel="internal_dashboard",
        attached_documents=["contract_scan"],
        operator_note="20-province rollout under review",
    )


def sample_case_package(
    *,
    request_type: str = "contract_acceptance_review",
    missing_evidence: list[str] | None = None,
    readiness_status: str = "decision_ready",
):
    return CasePackage(
        case_meta={
            "case_id": "DEMO-001",
            "request_type": request_type,
            "requested_action": "decide_accept_or_conditional_accept",
            "submission_channel": "internal_dashboard",
            "attached_documents": ["contract_scan"],
            "operator_note": "20-province rollout under review",
        },
        customer={
            "customer_id": "CUS-005",
            "customer_name": "Lien hiep HTX Xanh",
            "customer_type": "Cooperative",
            "province": "Can Tho",
            "payment_reliability": 0.83,
        },
        contract={
            "contract_id": "CON-004",
            "status": "Pending expansion",
            "description": "20-province cooperative network rollout",
            "contract_value": 4200000000,
            "gross_margin": 0.24,
            "payment_terms": "Performance bond required",
        },
        orders=[
            {
                "order_id": "ORD-005",
                "status": "Pending approval",
                "delivery_note": "Requires performance bond",
            }
        ],
        invoices=[
            {
                "invoice_id": "INV-005",
                "status": "Not issued",
            }
        ],
        bank_txn=[],
        cashflow={
            "month": "2026-07",
            "projected_closing_cash": -130000000,
            "cash_reserve_minimum": 550000000,
            "management_note": "Needs credit line",
        },
        cashflow_series=[
            {
                "month": "2026-06",
                "projected_closing_cash": -160000000,
                "cash_reserve_minimum": 550000000,
            },
            {
                "month": "2026-07",
                "projected_closing_cash": -130000000,
                "cash_reserve_minimum": 550000000,
            },
            {
                "month": "2026-08",
                "projected_closing_cash": 90000000,
                "cash_reserve_minimum": 550000000,
            },
        ],
        credit_profile={
            "credit_case_id": "CR-002",
            "request_type": "Performance bond",
            "precheck_note": "Acceptable if contract signed and cashflow buffer confirmed",
        },
        credit_profiles=[
            {
                "credit_case_id": "CR-002",
                "request_type": "Performance bond",
                "precheck_note": "Acceptable if contract signed and cashflow buffer confirmed",
            },
            {
                "credit_case_id": "CR-001",
                "request_type": "Working capital line",
                "precheck_note": "Supplemental short-term credit line",
            },
        ],
        alerts=[
            {
                "alert_id": "AL-003",
                "severity": "High",
                "description": "20-province rollout may exceed current contractor capacity",
            }
        ],
        risk_rules=[{"rule_id": "RR-001"}],
        bank_products=[
            {
                "bank_product_id": "BANKPROD-002",
                "bank": "VietinBank",
                "product_name": "Performance bond",
                "fit_note": "Relevant to CON-004 acceptance gate",
            }
        ],
        document_status={
            "has_contract_scan": True,
            "has_financial_evidence": True,
            "has_credit_profile": True,
        },
        missing_evidence=missing_evidence or [],
        match_status="matched",
        readiness_status=readiness_status,
    )


def sample_finance_output():
    return FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Cash is below reserve threshold in the near term.",
        key_findings=["Projected closing cash falls below reserve threshold."],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=950000000,
        cashflow_warning=["Projected cash below reserve"],
    )


def sample_risk_output():
    return RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Execution risk is elevated on the rollout scope.",
        key_findings=["Rollout capacity is stretched."],
        evidence_used=["14_ALERTS:AL-003", "06_ORDERS:ORD-005"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["high_or_critical_risk"],
        next_recommended_route="decision_synthesis",
        risk_level="high",
        risk_flags=["execution_capacity_risk"],
    )


def sample_decision_output():
    return DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="completed",
        summary="Conditional acceptance is recommended with founder approval.",
        key_findings=["Opportunity is attractive but needs funding and phasing."],
        evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="founder_approval",
        recommended_decision="accept_with_conditions",
        required_actions=["Phase rollout by province cluster"],
        partner_recommendation="Performance bond plus SME working capital line",
        risk_notes=["Execution capacity is still a live constraint."],
    )


def test_build_dashboard_payload_keeps_not_matched_route_in_one_contract():
    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-404"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        generated_at="2026-06-30T19:00:00+07:00",
        match_result=MatchResult(
            match_status="not_matched",
            matched_keys={},
            match_issues=["customer_id does not exist in workbook"],
        ),
    )

    assert payload.status.dashboard_status == "not_matched"
    assert payload.zone_input_data.data_health["match_issues"] == [
        "customer_id does not exist in workbook"
    ]
    assert payload.zone_agent_workflow.agents == []
    assert payload.zone_decision_dashboard.decision_card is None


def test_build_dashboard_payload_creates_need_more_data_decision_view():
    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-002", request_type="partner_precheck_review"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        generated_at="2026-06-30T19:00:00+07:00",
        match_result=MatchResult(match_status="matched", matched_keys={"contract_id": "CON-005"}),
        case_package=sample_case_package(
            request_type="partner_precheck_review",
            missing_evidence=[
                "supplier_confirmation",
                "document_release_clearance",
                "external_submission_readiness",
            ],
            readiness_status="reviewable",
        ),
    )

    assert payload.status.dashboard_status == "need_more_data"
    assert payload.status.recommended_decision == "need_more_data"
    assert payload.zone_decision_dashboard.decision_card is not None
    assert (
        payload.zone_decision_dashboard.decision_card.recommended_decision
        == "need_more_data"
    )
    assert "supplier_confirmation" in payload.zone_input_data.data_health["missing_evidence"]
    assert payload.zone_decision_dashboard.recommended_actions[0].startswith("Bổ sung ")


def test_build_dashboard_payload_maps_full_workflow_to_approval_pending():
    payload = build_dashboard_payload(
        intake=sample_intake(),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        generated_at="2026-06-30T19:00:00+07:00",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        ),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=sample_risk_output(),
        decision_output=sample_decision_output(),
        approval_decision=ApprovalDecision(
            requires_human_approval=True,
            approval_reason=["high_or_critical_risk", "major_financial_decision"],
            approval_status="pending_founder_approval",
        ),
        decision_card=DecisionCard(
            recommended_decision="accept_with_conditions",
            confidence="medium",
            top_reasons=["Opportunity is attractive but needs funding and phasing."],
            required_actions=["Phase rollout by province cluster"],
            partner_recommendation="Performance bond plus SME working capital line",
            risk_notes=["Execution capacity is still a live constraint."],
            approval_status="pending_founder_approval",
        ),
    )

    assert payload.status.dashboard_status == "approval_pending"
    assert payload.zone_agent_workflow.workflow_path == [
        "intake",
        "match",
        "package",
        "finance",
        "risk",
        "decision",
        "approval",
        "decision_card",
    ]
    assert payload.zone_decision_dashboard.approval_panel["approval_reason"] == [
        "high_or_critical_risk",
        "major_financial_decision",
    ]
    assert payload.zone_decision_dashboard.partner_options[0]["product_name"] == "Performance bond"
    dumped_agents = payload.model_dump()["zone_agent_workflow"]["agents"]
    assert dumped_agents[0]["funding_need"] == 950000000
    assert dumped_agents[0]["cashflow_warning"] == ["Projected cash below reserve"]
    assert dumped_agents[1]["risk_level"] == "high"
    assert dumped_agents[1]["risk_flags"] == ["execution_capacity_risk"]
    assert dumped_agents[2]["recommended_decision"] == "accept_with_conditions"
    assert dumped_agents[2]["required_actions"] == ["Phase rollout by province cluster"]


def test_build_dashboard_payload_maps_full_workflow_to_decision_ready_without_gate():
    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-010"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        generated_at="2026-06-30T19:00:00+07:00",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        ),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=sample_risk_output().model_copy(
            update={
                "requires_human_approval": False,
                "approval_reason": [],
                "risk_level": "medium",
            }
        ),
        decision_output=sample_decision_output().model_copy(
            update={
                "requires_human_approval": False,
                "approval_reason": [],
            }
        ),
        approval_decision=ApprovalDecision(
            requires_human_approval=False,
            approval_reason=[],
            approval_status="not_required",
        ),
        decision_card=DecisionCard(
            recommended_decision="accept_with_conditions",
            confidence="medium",
            top_reasons=["Opportunity is attractive but needs funding and phasing."],
            required_actions=["Phase rollout by province cluster"],
            partner_recommendation="Performance bond plus SME working capital line",
            risk_notes=["Execution capacity is still a live constraint."],
            approval_status="not_required",
        ),
    )

    assert payload.status.dashboard_status == "decision_ready"
    assert payload.status.approval_status == "not_required"
    assert (
        payload.zone_decision_dashboard.decision_card.approval_status
        == "not_required"
    )


def test_build_dashboard_payload_summarizes_cashflow_series_in_operating_signals():
    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-011"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        generated_at="2026-06-30T19:00:00+07:00",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        ),
        case_package=sample_case_package(),
    )

    series_summary = payload.zone_input_data.operating_signals["cashflow_signal"]["series_summary"]

    assert series_summary["month_count"] == 3
    assert series_summary["latest_month"] == "2026-08"


def test_dashboard_payload_shows_approval_pending_without_claiming_final_execution():
    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-012"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        generated_at="2026-06-30T19:00:00+07:00",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        ),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=sample_risk_output(),
        decision_output=sample_decision_output(),
        approval_decision=ApprovalDecision(
            requires_human_approval=True,
            approval_reason=["high_or_critical_risk", "major_financial_decision"],
            approval_status="pending_founder_approval",
        ),
    )

    assert payload.status.dashboard_status == "approval_pending"
    assert payload.status.terminal_state == "approval_pending"
    assert "chờ founder phê duyệt" in payload.zone_decision_dashboard.approval_panel["approval_label"].lower()


def test_dashboard_payload_reconciles_agent_level_need_more_data():
    decision_data = sample_decision_output().model_dump()
    decision_data.update(
        {
            "status": "escalated",
            "summary": "Operating capacity evidence is insufficient.",
            "recommended_decision": "need_more_data",
            "required_actions": ["Collect operating capacity evidence"],
        }
    )
    decision = DecisionAgentOutput.model_validate(decision_data)

    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-AGENT-BLOCKED"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        ),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=sample_risk_output().model_copy(
            update={"status": "escalated", "requires_human_approval": True}
        ),
        decision_output=decision,
    )

    assert payload.status.dashboard_status == "need_more_data"
    assert payload.status.terminal_state == "need_more_data"
    assert payload.status.approval_status == "not_required"
    assert payload.status.recommended_decision == "need_more_data"
    assert payload.zone_agent_workflow.workflow_path == [
        "intake",
        "match",
        "package",
        "finance",
        "risk",
        "decision",
    ]
    assert payload.zone_agent_workflow.current_outcome_summary == decision.summary
    assert payload.zone_decision_dashboard.decision_card.required_actions == [
        "Collect operating capacity evidence"
    ]


def test_dashboard_payload_synthesizes_gate_for_unaccompanied_escalation():
    risk_output = sample_risk_output().model_copy(
        update={"status": "escalated", "requires_human_approval": True}
    )

    payload = build_dashboard_payload(
        intake=sample_intake(case_id="DEMO-ESCALATED"),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-005", "contract_id": "CON-004"},
        ),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=risk_output,
        decision_output=sample_decision_output(),
    )

    assert payload.status.dashboard_status == "approval_pending"
    assert payload.status.terminal_state == "approval_pending"


def test_dashboard_payload_projects_safe_workbench_steps_and_artifacts():
    payload = build_dashboard_payload(
        intake=sample_intake(),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        match_result=MatchResult(match_status="matched"),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=sample_risk_output().model_copy(
            update={"status": "escalated", "requires_human_approval": True}
        ),
        decision_output=sample_decision_output(),
        workbench_steps=[
            {
                "stage": "finance",
                "step_type": "run_calculation",
                "title": "Calculate reserve exposure",
                "status": "completed",
                "evidence_refs": ["09_CASHFLOW"],
                "result_summary": "Peak funding gap calculated.",
            }
        ],
        artifacts={
            "finance_assessment": {
                "artifact_id": "FIN-001",
                "kind": "finance_assessment",
                "produced_by": "finance",
                "summary": "Cash exposure assessed.",
                "calculation": {"peak_funding_gap": 420000000, "worst_month": "2026-08"},
            },
            "risk_assessment": {
                "artifact_id": "RISK-001",
                "kind": "risk_assessment",
                "produced_by": "risk",
                "summary": "Controls evaluated.",
                "rule_codes": ["RR-001"],
            },
            "decision_draft": {
                "artifact_id": "DEC-001",
                "kind": "decision_draft",
                "produced_by": "decision",
                "summary": "Founder review required.",
                "recommendation": "accept_with_conditions",
            },
        },
    )

    workbench = payload.zone_agent_workflow.workbench
    assert workbench["steps"][0]["step_type"] == "run_calculation"
    assert workbench["artifacts"]["finance_assessment"]["kind"] == "finance_assessment"
    assert workbench["artifacts"]["finance_assessment"]["calculation"]["peak_funding_gap"] == 420000000
    assert workbench["artifacts"]["risk_assessment"]["rule_codes"] == ["RR-001"]
    assert workbench["artifacts"]["decision_draft"]["recommendation"] == "accept_with_conditions"
    assert "trace_id" not in str(workbench)
    assert payload.status.approval_status == "pending_founder_approval"
    assert payload.zone_decision_dashboard.approval_panel == {
        "requires_human_approval": True,
        "approval_status": "pending_founder_approval",
        "approval_reason": ["agent_escalation"],
        "approval_reason_codes": ["agent_escalation"],
        "approval_conditions": ["Phase rollout by province cluster"],
        "allowed_actions": [
            "approve_with_conditions",
            "reject",
            "request_revision",
        ],
        "approval_label": "Workflow đang chờ Founder phê duyệt trước quyết định cuối cùng",
    }


def test_dashboard_exposes_structured_decision_report_from_validated_artifact():
    finance_assessment = FinanceAssessment(
        artifact_id="DEMO-001:finance:v1",
        produced_by="finance_agent",
        evidence_refs=["09_CASHFLOW"],
        summary="Funding gap assessed.",
        calculation={"peak_funding_gap": 950_000_000, "evidence_coverage": 1.0},
    )
    risk_assessment = RiskAssessment(
        artifact_id="DEMO-001:risk:v1",
        produced_by="risk_agent",
        evidence_refs=["13_RISK_RULES"],
        summary="High risk.",
        rule_codes=["RR-002"],
        payload={"risk_level": "high"},
    )
    draft = DecisionDraft(
        artifact_id="DEMO-001:decision:v1",
        produced_by="decision_agent",
        evidence_refs=[finance_assessment.artifact_id, risk_assessment.artifact_id],
        summary="Accept with conditions.",
        recommendation="accept_with_conditions",
        payload={
            "required_actions": ["Confirm funding."],
            "partner_recommendation": "Performance bond",
        },
    )
    draft.payload["decision_report"] = compose_decision_report(
        case_id="DEMO-001",
        revision_id="REV-BASELINE",
        decision_version=1,
        decision_draft=draft,
        finance_assessment=finance_assessment,
        risk_assessment=risk_assessment,
        partner_products=[
            {
                "product_id": "BANKPROD-002",
                "product_name": "Performance bond",
                "bank_name": "VietinBank",
            }
        ],
        confirmed_changes=[],
    ).model_dump(mode="json")

    payload = build_dashboard_payload(
        intake=sample_intake(),
        source_workbook="MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx",
        match_result=MatchResult(match_status="matched", matched_keys={"contract_id": "CON-004"}),
        case_package=sample_case_package(),
        finance_output=sample_finance_output(),
        risk_output=sample_risk_output(),
        decision_output=sample_decision_output(),
        artifacts={
            "finance_assessment": finance_assessment,
            "risk_assessment": risk_assessment,
            "decision_draft": draft,
        },
    )

    assert payload.zone_decision_dashboard.decision_report is not None
    assert payload.zone_decision_dashboard.decision_report.decision_version == 1
    assert payload.zone_decision_dashboard.decision_report.decision_brief.funding_need == 950_000_000
    assert payload.zone_decision_dashboard.decision_card.confidence == "high"
    assert payload.zone_decision_dashboard.decision_card.confidence_score == 100
    assert (
        payload.zone_decision_dashboard.decision_card.confidence_basis
        == payload.zone_decision_dashboard.decision_report.confidence_basis
    )
    assert (
        payload.zone_decision_dashboard.decision_card.confidence_factors
        == payload.zone_decision_dashboard.decision_report.confidence_factors
    )
