from __future__ import annotations

import json

from opc_mis.contracts import (
    CasePackage,
    DecisionAgentOutput,
    FinanceAgentOutput,
    RiskAgentOutput,
    StructuredReasoningSummary,
)
from opc_mis.masking import mask_case_package_for_llm
from opc_mis.llm_provider import ProviderConfig, request_structured_output

SHARED_POLICY = """
You are part of OPC Agentic MIS.
Never fabricate evidence.
System-computed metrics are deterministic facts. You may explain them, but you
must never replace, round into a different value, or invent a competing funding
amount. Missing or conflicting critical drivers are routed by deterministic
workspace/gate checks, not by a narrative preference.
The system-computed case_package.missing_evidence list is the authoritative hard
evidence gate. Do not add new mandatory evidence blockers that are absent from
that list. If case_package.readiness_status is decision_ready and
case_package.missing_evidence is empty, do not return need_more_data or blocked
because you would prefer extra context. Treat adverse cashflow, transaction, or
risk facts already present in the package as findings to analyze, not as missing
evidence. You may state non-blocking limitations in key_findings and lower your
confidence, but you must still complete the analysis.
Always respect the 4 decision states:
- accept
- accept_with_conditions
- need_more_data
- reject_or_no_recommendation
Founder approval is an operational gate, not a business recommendation.  A
financial threshold, high-value case, or other approval reason must never by
itself change accept into accept_with_conditions.  Use
accept_with_conditions only when concrete, unresolved business conditions are
supported by evidence and are listed in required_actions.  A complete case may
therefore return recommended_decision=accept and still wait at Founder Gate.
If evidence is weak, return missing_evidence clearly.
If the case implies high risk, external submission, or major financial impact,
set requires_human_approval to true.
Use status consistently:
- completed: the agent completed its analysis, even if human approval is required
- need_more_data: evidence gaps prevent a reliable analysis or recommendation
- blocked: a hard data or governance blocker prevents the agent from proceeding
- escalated: the agent cannot produce a safe output and explicit human review is required
Do not use escalated merely because risk is high; use requires_human_approval for that.
Use case_package.opc_profile as baseline evidence for OPC's operating model,
capacity and expansion scope. Use case_package.relevant_services first, then
case_package.service_catalog only as reference evidence, to assess service fit,
list price and target margin. Never claim a catalog service is selected unless
it appears in relevant_services, and never invent a price or margin.
For Decision & Partner Agent, recommended_decision=need_more_data must use status=need_more_data.
Return ONLY valid JSON matching the required schema.
Write every explanatory field (summary, findings, required actions, risk notes,
and StructuredReasoningSummary) in Vietnamese. Keep Agent names, OpenAI,
LangGraph, CasePackage, Decision Card, Input Data, Agent Workflow, trace_id,
IDs, rule codes, official product names, filenames, technical keywords and
numbers unchanged. Do not translate raw evidence by string replacement.
""".strip()


def _schema_prompt(role_name: str, schema) -> str:
    return "\n\n".join(
        [
            SHARED_POLICY,
            f"You are the {role_name}.",
            "Use the structured schema exactly as written below.",
            json.dumps(schema.model_json_schema(), ensure_ascii=False, default=str),
        ]
    )


def build_agent_payload(case_package: CasePackage) -> dict[str, object]:
    masked_package = mask_case_package_for_llm(case_package)
    masked_package["source_documents"] = [
        {
            "document_id": document.get("document_id"),
            "filename": document.get("filename"),
            "document_role": document.get("document_role"),
            "evidence_refs": [
                block.get("evidence_id") for block in document.get("blocks", [])
            ],
        }
        for document in case_package.source_documents
    ]
    return {"case_package": masked_package}


def _with_reasoning_summary(output):
    if output.reasoning_summary is None:
        output.reasoning_summary = StructuredReasoningSummary(**{
            "objective": f"Hoàn thành trách nhiệm của {output.agent_name} với CasePackage đã qua gate.",
            "evidence_reviewed": list(output.evidence_used),
            "checks_performed": list(output.key_findings[:3]),
            "key_findings": list(output.key_findings),
            "limitations": list(output.missing_evidence),
            "result_status": output.status,
            "next_route": output.next_recommended_route,
        })
    output.output_artifact = type(output).__name__
    return output


def _apply_deterministic_finance_metrics(
    case_package: CasePackage,
    output: FinanceAgentOutput,
) -> FinanceAgentOutput:
    """Keep the LLM as an explainer, never the source of cash exposure numbers."""
    metrics = case_package.derived_metrics or {}
    if "peak_reserve_gap" not in metrics:
        return output
    peak_gap = float(metrics["peak_reserve_gap"] or 0)
    breach_months = list(metrics.get("breach_months") or [])
    output.funding_need = peak_gap
    deterministic = [
        {"metric": "peak_reserve_gap", "value": peak_gap, "source": "deterministic_finance_metrics"},
        {"metric": "breach_month_count", "value": len(breach_months), "source": "deterministic_finance_metrics"},
    ]
    output.key_metrics = [
        *[item for item in output.key_metrics if item.get("metric") not in {"peak_reserve_gap", "breach_month_count"}],
        *deterministic,
    ]
    if breach_months:
        warning = f"Cash reserve breach periods: {', '.join(map(str, breach_months))}."
        if warning not in output.cashflow_warning:
            output.cashflow_warning.append(warning)
    return output


def run_data_finance_agent(
    case_package: CasePackage,
    *,
    client=None,
    config: ProviderConfig | None = None,
) -> FinanceAgentOutput:
    payload = build_agent_payload(case_package)
    payload["focus"] = [
        "funding_need",
        "cashflow_warning",
        "missing_financial_evidence",
        "service_catalog_price_and_target_margin",
        "opc_operating_capacity",
    ]
    output = _with_reasoning_summary(request_structured_output(
        FinanceAgentOutput,
        system_prompt=_schema_prompt("Data & Finance Agent", FinanceAgentOutput),
        payload=payload,
        client=client,
        config=config,
        purpose="finance_analysis",
        input_reference="masked-case-package:finance",
    ))
    return _apply_deterministic_finance_metrics(case_package, output)


def run_risk_compliance_agent(
    case_package: CasePackage,
    finance_output: FinanceAgentOutput,
    *,
    client=None,
    config: ProviderConfig | None = None,
) -> RiskAgentOutput:
    payload = build_agent_payload(case_package)
    payload["finance_output"] = finance_output.model_dump()
    payload["focus"] = [
        "risk_level",
        "risk_flags",
        "approval_requirement",
    ]
    return _with_reasoning_summary(request_structured_output(
        RiskAgentOutput,
        system_prompt=_schema_prompt("Risk & Compliance Agent", RiskAgentOutput),
        payload=payload,
        client=client,
        config=config,
        purpose="risk_analysis",
        input_reference="masked-case-package-and-finance-output:risk",
    ))


def run_decision_partner_agent(
    case_package: CasePackage,
    finance_output: FinanceAgentOutput,
    risk_output: RiskAgentOutput,
    *,
    client=None,
    config: ProviderConfig | None = None,
) -> DecisionAgentOutput:
    payload = build_agent_payload(case_package)
    payload["finance_output"] = finance_output.model_dump()
    payload["risk_output"] = risk_output.model_dump()
    payload["focus"] = [
        "recommended_decision",
        "required_actions",
        "partner_recommendation",
        "service_fit_against_opc_profile",
    ]
    return _with_reasoning_summary(request_structured_output(
        DecisionAgentOutput,
        system_prompt=_schema_prompt("Decision & Partner Agent", DecisionAgentOutput),
        payload=payload,
        client=client,
        config=config,
        purpose="decision_synthesis",
        input_reference="masked-case-package-and-prior-agent-outputs:decision",
    ))
