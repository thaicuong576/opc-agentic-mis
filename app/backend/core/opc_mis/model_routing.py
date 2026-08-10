from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ModelRouteName = Literal["light_extract", "standard_analysis", "deep_decision"]
ComplexityLevel = Literal["low", "medium", "high"]
RiskLevel = Literal["low", "medium", "high", "critical", "unknown"]


@dataclass(frozen=True)
class ModelRoute:
    model_route: ModelRouteName
    reasoning_tier: str
    estimated_complexity: ComplexityLevel
    estimated_risk_level: RiskLevel
    route_reason: str


def select_model_route(
    task_type: str,
    *,
    ambiguity: ComplexityLevel = "medium",
    risk_level: RiskLevel = "unknown",
    explainability_required: bool = False,
) -> ModelRoute:
    normalized_task = task_type.strip().lower()
    normalized_risk = risk_level

    if normalized_task in {"normalize_intake", "document_extract", "document_classify"}:
        if ambiguity == "high":
            return ModelRoute(
                model_route="standard_analysis",
                reasoning_tier="standard",
                estimated_complexity="high",
                estimated_risk_level=normalized_risk,
                route_reason="Ambiguous extraction requires structured evidence analysis.",
            )
        return ModelRoute(
            model_route="light_extract",
            reasoning_tier="low",
            estimated_complexity=ambiguity,
            estimated_risk_level=normalized_risk,
            route_reason="Document normalization is a bounded extraction task.",
        )

    if normalized_task == "decision_synthesis" or explainability_required:
        return ModelRoute(
            model_route="deep_decision",
            reasoning_tier="high",
            estimated_complexity="high" if ambiguity == "high" else "medium",
            estimated_risk_level=normalized_risk,
            route_reason="Final recommendation requires stronger synthesis and explanation.",
        )

    if normalized_risk in {"high", "critical"} and normalized_task == "risk_analysis":
        return ModelRoute(
            model_route="deep_decision",
            reasoning_tier="high",
            estimated_complexity="high",
            estimated_risk_level=normalized_risk,
            route_reason="High-risk evidence requires deeper compliance reasoning.",
        )

    return ModelRoute(
        model_route="standard_analysis",
        reasoning_tier="standard",
        estimated_complexity=ambiguity,
        estimated_risk_level=normalized_risk,
        route_reason="Agent analysis uses the standard structured-reasoning tier.",
    )


def estimate_case_risk(case_package) -> RiskLevel:
    severities = {
        str(alert.get("severity", "")).strip().lower()
        for alert in getattr(case_package, "alerts", [])
    }
    if "critical" in severities:
        return "critical"
    if "high" in severities:
        return "high"

    metrics = getattr(case_package, "derived_metrics", {}) or {}
    reserve_gap = float(metrics.get("current_reserve_gap") or 0)
    if reserve_gap > 0:
        return "high"
    if severities:
        return "medium"
    return "low"
