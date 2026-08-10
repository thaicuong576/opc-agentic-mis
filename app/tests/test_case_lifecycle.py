from __future__ import annotations

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.case_lifecycle import ensure_initial_revision, persist_baseline_result
from opc_mis.contracts import (
    CaseIntake,
    CasePackage,
    DecisionAgentOutput,
    DecisionReport,
    FinanceAgentOutput,
    MatchResult,
    RiskAgentOutput,
)
from opc_mis.dashboard_payload import build_dashboard_payload
from opc_mis.decision_reporting import compose_decision_report
from opc_mis.persistence import SQLitePersistenceStore


def test_ensure_initial_revision_is_idempotent_and_snapshots_only_supported_facts(
    tmp_path,
) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    store.create_case(
        {
            "case_submission_id": "CASE-001",
            "case_title": "An Phu",
            "request_type": "commercial_assessment",
            "requested_action": "assess",
            "customer_hint": "An Phu",
            "created_by": "admin",
            "created_at": "2026-07-30T09:00:00+07:00",
            "current_status": "intake_confirmed",
        }
    )
    intake = {
        "case_id": "CASE-001",
        "payment_terms": "Net 30",
        "location_scope": "Ho Chi Minh City",
        "customer_name": "An Phu",
    }
    evidence_map = {
        "payment_terms": ["EVD-PAYMENT-001"],
        "location_scope": ["EVD-SCOPE-001"],
        "customer_name": ["EVD-CUSTOMER-001"],
    }

    first = ensure_initial_revision(
        store=store,
        case_id="CASE-001",
        intake=intake,
        evidence_map=evidence_map,
        actor_id="founder",
        created_at="2026-07-30T09:01:00+07:00",
    )
    second = ensure_initial_revision(
        store=store,
        case_id="CASE-001",
        intake={**intake, "payment_terms": "Net 60"},
        evidence_map=evidence_map,
        actor_id="founder",
        created_at="2026-07-30T09:02:00+07:00",
    )

    assert second == first
    assert len(store.revisions_for_case("CASE-001")) == 1
    snapshot = store.fact_snapshot("CASE-001", first["revision_id"])
    assert snapshot["facts"] == {
        "location_scope": "Ho Chi Minh City",
        "payment_terms": "Net 30",
    }
    assert "customer_name" not in snapshot["evidence_map"]


def test_persist_baseline_result_versions_artifacts_and_report_with_real_revision(
    tmp_path,
) -> None:
    store = SQLitePersistenceStore(tmp_path / "runtime.db")
    store.create_case(
        {
            "case_submission_id": "CASE-001",
            "case_title": "An Phu",
            "request_type": "commercial_assessment",
            "requested_action": "assess",
            "customer_hint": "An Phu",
            "created_by": "admin",
            "created_at": "2026-07-30T09:00:00+07:00",
            "current_status": "intake_confirmed",
        }
    )
    revision = ensure_initial_revision(
        store=store,
        case_id="CASE-001",
        intake={"payment_terms": "Net 30"},
        evidence_map={"payment_terms": ["EVD-001"]},
        actor_id="founder",
        created_at="2026-07-30T09:01:00+07:00",
    )
    intake = CaseIntake(
        case_id="CASE-001",
        request_type="commercial_assessment",
        requested_action="assess",
        customer_id="CUS-001",
        opportunity_id="OPP-001",
        submission_channel="upload",
    )
    package = CasePackage(
        case_meta={"case_id": "CASE-001"},
        customer={"customer_id": "CUS-001"},
        cashflow={"projected_closing_cash": 1},
        bank_products=[{"product_id": "BP-001", "product_name": "Working capital"}],
        match_status="matched",
        readiness_status="decision_ready",
    )
    finance = FinanceAssessment(
        artifact_id="CASE-001:finance:v1",
        produced_by="finance_agent",
        evidence_refs=["09_CASHFLOW"],
        summary="Finance complete.",
        calculation={"peak_funding_gap": 1_000_000_000, "evidence_coverage": 1.0},
    )
    risk = RiskAssessment(
        artifact_id="CASE-001:risk:v1",
        produced_by="risk_agent",
        evidence_refs=["13_RISK_RULES"],
        summary="Risk complete.",
        payload={"risk_level": "high"},
    )
    draft = DecisionDraft(
        artifact_id="CASE-001:decision:v1",
        produced_by="decision_agent",
        evidence_refs=[finance.artifact_id, risk.artifact_id],
        summary="Accept with conditions.",
        recommendation="accept_with_conditions",
        payload={"required_actions": ["Confirm funding."], "risk_level": "high"},
    )
    report = compose_decision_report(
        case_id="INTAKE-001",
        revision_id="REV-BASELINE",
        decision_version=1,
        decision_draft=draft,
        finance_assessment=finance,
        risk_assessment=risk,
        partner_products=package.bank_products,
        confirmed_changes=[],
    )
    draft.payload["decision_report"] = report.model_dump(mode="json")
    payload = build_dashboard_payload(
        intake=intake,
        source_workbook="Team Pack",
        generated_at="2026-07-30T09:05:00+07:00",
        match_result=MatchResult(
            match_status="matched",
            matched_keys={"customer_id": "CUS-001"},
        ),
        case_package=package,
        finance_output=FinanceAgentOutput(
            agent_name="Data & Finance Agent",
            status="completed",
            summary="Finance complete.",
            confidence="high",
            next_recommended_route="risk_review",
        ),
        risk_output=RiskAgentOutput(
            agent_name="Risk & Compliance Agent",
            status="completed",
            summary="Risk complete.",
            confidence="high",
            next_recommended_route="decision_synthesis",
        ),
        decision_output=DecisionAgentOutput(
            agent_name="Decision & Partner Agent",
            status="completed",
            summary="Accept with conditions.",
            confidence="high",
            next_recommended_route="approval_gate",
            recommended_decision="accept_with_conditions",
        ),
        artifacts={
            "finance_assessment": finance,
            "risk_assessment": risk,
            "decision_draft": draft,
        },
    )

    persisted = persist_baseline_result(
        store=store,
        case_id="CASE-001",
        revision=revision,
        run_id="RUN-001",
        payload=payload,
        created_at="2026-07-30T09:05:00+07:00",
    )

    assert persisted.revision_id == revision["revision_id"]
    assert persisted.case_id == "CASE-001"
    assert persisted.report_id == "CASE-001:decision-report:v1"
    assert len(store.artifacts_for_revision("CASE-001", revision["revision_id"])) == 3
    saved_report = DecisionReport.model_validate(
        store.decision_report_by_version("CASE-001", 1)["report_payload"]
    )
    assert saved_report.revision_id == revision["revision_id"]
    assert saved_report.case_id == "CASE-001"
