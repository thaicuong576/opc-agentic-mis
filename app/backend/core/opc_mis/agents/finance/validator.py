"""Deterministic validation for Finance artifacts."""
from __future__ import annotations

from opc_mis.agents.finance.contracts import FinanceReadyInput
from opc_mis.artifacts import FinanceAssessment
from opc_mis.finance_tools import ProjectCashflowResult


def validate_finance_assessment(
    assessment: FinanceAssessment,
    ready_input: FinanceReadyInput,
    calculation: ProjectCashflowResult,
) -> None:
    if not ready_input.submission_evidence_ids:
        raise ValueError("Finance Assessment requires submitted dossier evidence.")
    if not ready_input.team_pack_evidence_refs:
        raise ValueError("Finance Assessment requires Team Pack evidence.")
    if not assessment.evidence_refs:
        raise ValueError("Finance Assessment requires evidence references.")
    assessment_calculation = dict(assessment.calculation)
    financial_amount = assessment_calculation.pop("financial_decision_amount", None)
    if assessment_calculation != calculation.model_dump(mode="json"):
        raise ValueError("Finance Assessment must retain the deterministic calculator output.")
    if financial_amount is not None:
        required = {
            "value",
            "minimum_value",
            "maximum_value",
            "source_type",
            "status",
            "evidence_refs",
        }
        if not isinstance(financial_amount, dict) or not required.issubset(financial_amount):
            raise ValueError("Finance Assessment has an invalid financial decision amount contract.")
