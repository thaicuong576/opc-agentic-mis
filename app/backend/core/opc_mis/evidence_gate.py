from __future__ import annotations

import hashlib

from opc_mis.contracts import CaseIntake, CasePackage, EvidenceGateResult, MatchResult


READINESS_CODES = {
    "customer_match_confirmed": "CUSTOMER_IDENTITY_REQUIRED",
    "contract_match_confirmed": "COMMERCIAL_SCOPE_REQUIRED",
    "latest_invoice_status": "COMMERCIAL_SCOPE_REQUIRED",
    "cashflow_snapshot": "CASHFLOW_SNAPSHOT_REQUIRED",
    "credit_profile": "CREDIT_PROFILE_REQUIRED",
    "supplier_confirmation": "EXTERNAL_SUBMISSION_DOCS_REQUIRED",
    "document_release_clearance": "EXTERNAL_SUBMISSION_DOCS_REQUIRED",
    "external_submission_readiness": "EXTERNAL_SUBMISSION_DOCS_REQUIRED",
    "execution_capacity_evidence": "EXTERNAL_SUBMISSION_DOCS_REQUIRED",
}


def _package_id(case_id: str) -> str:
    digest = hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:12].upper()
    return f"PKG-{digest}"


def external_onboarding_blockers(
    intake: CaseIntake,
    *,
    evidence_refs: list[str] | None = None,
) -> list[str]:
    blockers: list[str] = []
    if not (intake.customer_name or intake.tax_code):
        blockers.append("CUSTOMER_IDENTITY_REQUIRED")
    if not (intake.opportunity_description or intake.opportunity_id):
        blockers.append("COMMERCIAL_SCOPE_REQUIRED")
    if not intake.payment_terms:
        blockers.append("PAYMENT_TERMS_REQUIRED")
    if not (evidence_refs or intake.attached_documents):
        blockers.append("EXTERNAL_SUBMISSION_DOCS_REQUIRED")
    return blockers


def evaluate_evidence_gate(
    intake: CaseIntake,
    match_result: MatchResult,
    case_package: CasePackage | None,
    *,
    evidence_refs: list[str] | None = None,
) -> EvidenceGateResult:
    references = list(dict.fromkeys(evidence_refs or []))
    if match_result.match_status in {"not_matched", "candidate_review"}:
        return EvidenceGateResult(
            status=match_result.match_status,
            match_status=match_result.match_status,
            matched_entities=match_result.matched_keys,
            candidate_matches=match_result.candidate_matches,
            completeness_score=0,
            evidence_quality="low",
            blocking_issues=["CUSTOMER_IDENTITY_REQUIRED"],
            warnings=match_result.match_issues,
            evidence_refs=references,
        )
    if match_result.match_status == "new_external_entity":
        blocking_issues = external_onboarding_blockers(
            intake,
            evidence_refs=references,
        )
        external_ready = not blocking_issues
        return EvidenceGateResult(
            status="case_package_ready" if external_ready else "need_more_data",
            match_status="new_external_entity",
            candidate_matches=[],
            completeness_score=1 - (len(blocking_issues) / 4),
            evidence_quality="medium" if external_ready else "low",
            blocking_issues=blocking_issues,
            warnings=["External entity has no internal OPC operating history."],
            case_package_id=_package_id(intake.case_id) if external_ready else None,
            evidence_refs=references,
        )

    if case_package is None:
        return EvidenceGateResult(
            status="need_more_data",
            match_status="matched",
            completeness_score=0,
            evidence_quality="low",
            blocking_issues=["CASE_PACKAGE_BUILD_FAILED"],
            evidence_refs=references,
        )

    blocking_issues = list(
        dict.fromkeys(
            READINESS_CODES.get(item, str(item).upper())
            for item in case_package.missing_evidence
        )
    )
    checks = [
        bool(case_package.customer),
        bool(case_package.contract or intake.opportunity_description or intake.opportunity_id),
        bool(intake.payment_terms or (case_package.contract or {}).get("payment_terms")),
        bool(references or intake.attached_documents),
        bool(case_package.cashflow),
        not case_package.missing_evidence,
    ]
    completeness_score = round(sum(checks) / len(checks), 2)
    if blocking_issues:
        quality = "medium" if completeness_score >= 0.6 else "low"
        status = "need_more_data"
    else:
        quality = "high" if completeness_score >= 0.85 else "medium"
        status = "case_package_ready"
    return EvidenceGateResult(
        status=status,
        match_status="matched",
        matched_entities=match_result.matched_keys,
        candidate_matches=match_result.candidate_matches,
        completeness_score=completeness_score,
        evidence_quality=quality,
        blocking_issues=blocking_issues,
        warnings=match_result.match_issues,
        case_package_id=_package_id(intake.case_id) if not blocking_issues else None,
        evidence_refs=references,
    )
