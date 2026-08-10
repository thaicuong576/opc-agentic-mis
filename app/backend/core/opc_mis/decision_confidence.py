"""Deterministic confidence policy for a final business recommendation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from opc_mis.artifacts import FinanceAssessment, RiskAssessment
from opc_mis.contracts import DecisionConfidenceFactor


ConfidenceLevel = Literal["low", "medium", "high"]


class DecisionConfidenceAssessment(BaseModel):
    level: ConfidenceLevel
    score: int = Field(ge=0, le=100)
    basis: str = Field(min_length=1)
    evidence_coverage: float | None = Field(default=None, ge=0, le=1)
    reason_codes: list[str] = Field(default_factory=list)
    factors: list[DecisionConfidenceFactor] = Field(default_factory=list)


def _normalized_coverage(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if 1 < numeric <= 100:
        numeric /= 100
    return min(max(numeric, 0), 1)


def _unique(values: list[str] | tuple[str, ...] | None) -> list[str]:
    return list(dict.fromkeys(str(value) for value in (values or []) if value))


def evaluate_decision_confidence(
    *,
    evidence_coverage: Any,
    finance_evidence_refs: list[str] | None,
    risk_evidence_refs: list[str] | None,
    missing_evidence: list[str] | None = None,
    cross_agent_conflicts: list[str] | None = None,
) -> DecisionConfidenceAssessment:
    """Score recommendation certainty from verifiable workflow state.

    Risk severity is deliberately excluded. A critical but well-evidenced case
    can still have a high-certainty recommendation.
    """

    coverage = _normalized_coverage(evidence_coverage)
    finance_refs = _unique(finance_evidence_refs)
    risk_refs = _unique(risk_evidence_refs)
    missing = _unique(missing_evidence)
    conflicts = _unique(cross_agent_conflicts)
    coverage_points = 30 if coverage is None else round(coverage * 60)
    finance_points = 15 if finance_refs else 0
    risk_points = 15 if risk_refs else 0
    consistency_points = 10 if not conflicts else 0
    missing_penalty = min(len(missing) * 10, 30)
    score = max(
        0,
        coverage_points
        + finance_points
        + risk_points
        + consistency_points
        - missing_penalty,
    )
    factors = [
        DecisionConfidenceFactor(
            code="evidence_coverage",
            label="Bao phủ bằng chứng trọng yếu",
            points=coverage_points,
            max_points=60,
            rationale=(
                "Chưa đo được độ bao phủ; policy dùng mức trung lập 50% của thành phần."
                if coverage is None
                else f"Evidence Gate/Finance calculator xác nhận mức bao phủ {coverage:.0%}."
            ),
        ),
        DecisionConfidenceFactor(
            code="finance_lineage",
            label="Truy vết Finance Assessment",
            points=finance_points,
            max_points=15,
            rationale=(
                f"Finance Assessment có {len(finance_refs)} nguồn bằng chứng."
                if finance_refs
                else "Finance Assessment chưa có nguồn bằng chứng truy vết."
            ),
        ),
        DecisionConfidenceFactor(
            code="risk_lineage",
            label="Truy vết Risk Assessment",
            points=risk_points,
            max_points=15,
            rationale=(
                f"Risk Assessment có {len(risk_refs)} nguồn bằng chứng."
                if risk_refs
                else "Risk Assessment chưa có nguồn bằng chứng truy vết."
            ),
        ),
        DecisionConfidenceFactor(
            code="cross_agent_consistency",
            label="Nhất quán giữa các assessment",
            points=consistency_points,
            max_points=10,
            rationale=(
                "Không có xung đột chưa xử lý giữa Finance và Risk."
                if not conflicts
                else f"Còn {len(conflicts)} xung đột giữa các assessment chưa được giải quyết."
            ),
        ),
    ]
    if missing:
        factors.append(
            DecisionConfidenceFactor(
                code="critical_evidence_penalty",
                label="Khấu trừ do thiếu bằng chứng",
                points=-missing_penalty,
                max_points=0,
                rationale=f"Còn thiếu {len(missing)} bằng chứng trọng yếu.",
            )
        )

    reason_codes: list[str] = []
    cap_reasons: list[str] = []
    uncapped_score = score
    if coverage is None:
        reason_codes.append("evidence_coverage_unmeasured")
    elif coverage < 0.6:
        reason_codes.append("evidence_coverage_low")
        score = min(score, 59)
        cap_reasons.append("độ bao phủ bằng chứng dưới 60%")
    elif coverage < 0.9:
        reason_codes.append("evidence_coverage_partial")
    else:
        reason_codes.append("evidence_coverage_high")
    if not finance_refs:
        reason_codes.append("finance_lineage_missing")
        score = min(score, 59)
        cap_reasons.append("thiếu Finance lineage")
    if not risk_refs:
        reason_codes.append("risk_lineage_missing")
        score = min(score, 59)
        cap_reasons.append("thiếu Risk lineage")
    if missing:
        reason_codes.append("critical_evidence_missing")
        score = min(score, 49)
        cap_reasons.append("còn thiếu bằng chứng trọng yếu")
    if conflicts:
        reason_codes.append("cross_agent_conflict")
        score = min(score, 49)
        cap_reasons.append("còn xung đột liên-agent")
    if score < uncapped_score:
        factors.append(
            DecisionConfidenceFactor(
                code="policy_safety_cap",
                label="Giới hạn an toàn của policy",
                points=score - uncapped_score,
                max_points=0,
                rationale=(
                    "Score bị giới hạn vì " + "; ".join(cap_reasons) + "."
                ),
            )
        )

    level: ConfidenceLevel = (
        "high" if score >= 90 else "medium" if score >= 60 else "low"
    )
    coverage_text = (
        "chưa đo được"
        if coverage is None
        else f"{coverage:.0%}"
    )
    basis = (
        f"Mức chắc chắn của khuyến nghị {score}%: bao phủ bằng chứng {coverage_text}; "
        f"Finance lineage {finance_points}/15; Risk lineage {risk_points}/15; "
        f"nhất quán liên-agent {consistency_points}/10"
        + (
            f"; khấu trừ {missing_penalty} điểm do thiếu bằng chứng"
            if missing_penalty
            else ""
        )
        + "."
    )
    return DecisionConfidenceAssessment(
        level=level,
        score=score,
        basis=basis,
        evidence_coverage=coverage,
        reason_codes=reason_codes,
        factors=factors,
    )


def evaluate_artifact_decision_confidence(
    finance_assessment: FinanceAssessment,
    risk_assessment: RiskAssessment,
) -> DecisionConfidenceAssessment:
    calculation = (
        finance_assessment.calculation
        or finance_assessment.payload.get("project_cashflow")
        or {}
    )
    missing = [
        *list(finance_assessment.payload.get("missing_evidence") or []),
        *list(risk_assessment.payload.get("missing_evidence") or []),
    ]
    conflicts = [
        *list(finance_assessment.payload.get("cross_agent_conflicts") or []),
        *list(risk_assessment.payload.get("cross_agent_conflicts") or []),
    ]
    return evaluate_decision_confidence(
        evidence_coverage=calculation.get("evidence_coverage"),
        finance_evidence_refs=finance_assessment.evidence_refs,
        risk_evidence_refs=risk_assessment.evidence_refs,
        missing_evidence=missing,
        cross_agent_conflicts=conflicts,
    )
