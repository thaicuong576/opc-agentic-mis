"""Append-only lifecycle helpers shared by upload and Founder revision flows."""

from __future__ import annotations

import uuid
from typing import Any

from opc_mis.artifacts import DecisionDraft, FinanceAssessment, RiskAssessment
from opc_mis.contracts import DashboardPayload, DecisionReport
from opc_mis.fact_deltas import snapshot_from_confirmed_intake


def ensure_initial_revision(
    *,
    store: Any,
    case_id: str,
    intake: dict[str, Any],
    evidence_map: dict[str, list[str]],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    """Create revision 1 exactly once when business intake becomes confirmed."""

    history = store.revisions_for_case(case_id)
    if history:
        return history[-1]

    facts = snapshot_from_confirmed_intake(intake)
    fact_evidence = {
        field: list(evidence_map.get(field, []))
        for field in facts
        if evidence_map.get(field)
    }
    revision = {
        "revision_id": f"REV-{uuid.uuid4().hex[:12].upper()}",
        "case_id": case_id,
        "revision_number": 1,
        "parent_revision_id": None,
        "source": "initial_upload",
        "status": "confirmed",
        "created_by": actor_id,
        "created_at": created_at,
        "confirmed_at": created_at,
    }
    store.create_case_revision(revision)
    store.save_fact_snapshot(
        {
            "revision_id": revision["revision_id"],
            "case_id": case_id,
            "facts": facts,
            "evidence_map": fact_evidence,
            "created_at": created_at,
        }
    )
    return revision


def persist_baseline_result(
    *,
    store: Any,
    case_id: str,
    revision: dict[str, Any],
    run_id: str,
    payload: DashboardPayload,
    created_at: str,
) -> DecisionReport:
    """Persist baseline artifacts/report as version 1 without mutating payload history."""

    version = int(revision["revision_number"])
    existing_report = store.decision_report_by_version(case_id, version)
    if existing_report:
        return DecisionReport.model_validate(existing_report["report_payload"])
    if version != 1:
        raise ValueError("Baseline result can only be persisted on revision 1.")

    raw_artifacts = payload.zone_agent_workflow.workbench.get("artifacts", {})
    artifact_types = {
        "finance_assessment": FinanceAssessment,
        "risk_assessment": RiskAssessment,
        "decision_draft": DecisionDraft,
    }
    artifacts = {
        kind: artifact_types[kind].model_validate(raw_artifact)
        for kind, raw_artifact in raw_artifacts.items()
        if kind in artifact_types
    }
    if set(artifacts) != set(artifact_types):
        raise ValueError("Completed baseline requires all three agent artifacts.")

    report = payload.zone_decision_dashboard.decision_report
    if report is None:
        raise ValueError("Completed baseline requires a structured Decision Report.")
    report = report.model_copy(
        update={
            "report_id": f"{case_id}:decision-report:v{version}",
            "case_id": case_id,
            "revision_id": revision["revision_id"],
            "decision_version": version,
        }
    )
    decision_draft = artifacts["decision_draft"]
    decision_draft.payload["decision_report"] = report.model_dump(mode="json")

    existing_kinds = {
        record["kind"]
        for record in store.artifacts_for_revision(case_id, revision["revision_id"])
    }
    for kind, artifact in artifacts.items():
        if kind in existing_kinds:
            continue
        store.save_agent_artifact(
            {
                "artifact_id": artifact.artifact_id,
                "case_id": case_id,
                "revision_id": revision["revision_id"],
                "run_id": run_id,
                "kind": artifact.kind,
                "produced_by": artifact.produced_by,
                "version": version,
                "supersedes_artifact_id": None,
                "evidence_refs": artifact.evidence_refs,
                "artifact_payload": artifact.model_dump(mode="json"),
                "created_at": created_at,
            }
        )
    store.save_decision_report(
        {
            "report_id": report.report_id,
            "case_id": case_id,
            "revision_id": revision["revision_id"],
            "run_id": run_id,
            "decision_version": version,
            "report_payload": report.model_dump(mode="json"),
            "created_at": created_at,
        }
    )
    return report
