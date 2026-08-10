from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, SerializeAsAny, field_validator, model_validator

MatchStatus = Literal["matched", "candidate_review", "new_external_entity", "not_matched"]
ReadinessStatus = Literal["intake_valid", "reviewable", "decision_ready"]
DecisionState = Literal[
    "accept",
    "accept_with_conditions",
    "need_more_data",
    "reject_or_no_recommendation",
]
ConfidenceLevel = Literal["high", "medium", "low"]
AgentStatus = Literal["completed", "need_more_data", "blocked", "escalated"]
ApprovalStatus = Literal[
    "not_required",
    "pending_founder_approval",
    "approved",
    "approved_with_conditions",
    "rejected",
    "rejected_by_founder",
    "revision_requested",
]
DashboardStatus = Literal["not_matched", "need_more_data", "approval_pending", "decision_ready"]
TerminalState = Literal["not_matched", "need_more_data", "approval_pending", "decision_ready"]
DocumentRole = Literal[
    "contract",
    "opportunity_brief",
    "invoice",
    "cashflow_note",
    "email",
    "financial_statement",
    "commercial_proposal",
    "legal_document",
    "other",
]
DraftStatus = Literal["draft", "needs_review", "confirmed", "superseded"]
SecurityReviewStatus = Literal["draft", "confirmed", "security_review_required"]


class CaseIntake(BaseModel):
    case_id: str
    request_type: str
    requested_action: str
    customer_id: str | None = None
    contract_id: str | None = None
    opportunity_id: str | None = None
    case_title: str | None = None
    customer_name: str | None = None
    tax_code: str | None = None
    contact_information: str | None = None
    opportunity_description: str | None = None
    estimated_contract_value: float | None = None
    location_scope: str | None = None
    expected_start_date: str | None = None
    payment_terms: str | None = None
    financing_requirements: str | None = None
    performance_bond_required: bool | None = None
    lc_required: bool | None = None
    submission_channel: str
    attached_documents: list[str] = Field(default_factory=list)
    operator_note: str | None = None

    @model_validator(mode="after")
    def ensure_business_identity_and_scope(self) -> "CaseIntake":
        if not any((self.customer_id, self.customer_name, self.tax_code)):
            raise ValueError("Customer identity must be provided by ID, name, or tax code.")
        if not any((self.contract_id, self.opportunity_id, self.opportunity_description)):
            raise ValueError(
                "Business scope must be provided by contract, opportunity, or description."
            )
        return self


class RawCaseSubmissionCreate(BaseModel):
    case_title: str = Field(min_length=1)
    request_type: str = ""
    requested_action: str = ""
    customer_hint: str = ""
    operator_note: str | None = None
    created_by: str = "operator"



class RawCaseSubmission(RawCaseSubmissionCreate):
    case_submission_id: str
    created_at: datetime
    current_status: str = "created"


class SourceLocation(BaseModel):
    page: int | None = None
    heading: str | None = None
    paragraph_index: int | None = None
    table_index: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    table_name: str | None = None
    json_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None


class EvidenceBlock(BaseModel):
    evidence_id: str
    document_id: str
    filename: str | None = None
    content_type: Literal["text", "table", "metadata"]
    content: str
    source_location: SourceLocation
    sensitivity_class: str = "internal"
    masked_preview: str


class CaseDocument(BaseModel):
    document_id: str
    case_submission_id: str
    filename: str
    mime_type: str
    storage_path: str
    document_role: DocumentRole = "other"
    uploaded_by: str = "operator"
    uploaded_at: datetime
    extraction_status: str = "pending"
    extracted_text_summary: str | None = None
    sha256: str = ""
    extractor: str = "pending"
    blocks: list[EvidenceBlock] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SensitiveSpan(BaseModel):
    """A backend-validated sensitive range in an internal evidence block."""

    start: int = Field(ge=0)
    end: int = Field(gt=0)
    classification: Literal["internal", "confidential", "restricted", "restricted-secret"]
    detector: Literal["rule_based", "qwen", "manual"]
    suggested_field: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class SafeEvidenceBlock(BaseModel):
    """A bounded, redacted evidence block that is safe to send to OpenAI."""

    evidence_id: str
    document_id: str
    filename: str
    source_location: SourceLocation
    safe_content: str = Field(min_length=1, max_length=4_000)


class SafeBusinessFact(BaseModel):
    """One minimal, safe-to-share business fact with evidence provenance."""

    field: str
    value: str | float | bool | None = None
    evidence_id: str
    field_classification: Literal["public", "internal", "confidential", "restricted"]
    transformation_method: Literal[
        "passthrough", "semantic_clause", "band", "aggregate", "threshold_flag", "tokenized"
    ]


class SafeBusinessContext(BaseModel):
    """Narrow semantic view used by external normalization, never raw documents."""

    context_version: Literal["safe-business-context-v1"] = "safe-business-context-v1"
    policy_version: str
    taxonomy_version: str
    facts: list[SafeBusinessFact] = Field(default_factory=list)


class SafeIntakePayload(BaseModel):
    """The only intake document representation that may cross to OpenAI.

    v1 remains readable for historical redaction records, but it cannot be
    normalized because it lacks the redacted evidence needed to ground a draft.
    """

    safe_payload_version: Literal["safe-intake-v1", "safe-intake-v2"] = "safe-intake-v1"
    redaction_version_id: str
    case_reference: str
    request_type: str | None = None
    requested_action: str | None = None
    structured_facts: list[dict[str, Any]] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    safe_evidence_blocks: list[SafeEvidenceBlock] = Field(default_factory=list)
    safe_business_context: SafeBusinessContext | None = None
    missing_or_ambiguous_facts: list[str] = Field(default_factory=list)
    masked_fields: list[str] = Field(default_factory=list)
    policy_source: dict[str, str] = Field(default_factory=dict)


class SecurityReviewVersion(BaseModel):
    redaction_version_id: str
    case_id: str
    status: SecurityReviewStatus = "security_review_required"
    policy_source: dict[str, str] = Field(default_factory=dict)
    document_sha256: dict[str, str] = Field(default_factory=dict)
    redacted_documents: list[dict[str, Any]] = Field(default_factory=list)
    safe_intake_payload: SafeIntakePayload
    masked_fields: list[str] = Field(default_factory=list)
    detection_summary: dict[str, Any] = Field(default_factory=dict)
    token_count: int = 0
    redaction_count: int = 0
    created_at: datetime
    approved_by: str | None = None
    approved_at: datetime | None = None


class IntakeDraftPayload(BaseModel):
    case_id: str | None = None
    request_type: str | None = None
    requested_action: str | None = None
    customer_id: str | None = None
    contract_id: str | None = None
    opportunity_id: str | None = None
    case_title: str | None = None
    customer_name: str | None = None
    tax_code: str | None = None
    contact_information: str | None = None
    opportunity_description: str | None = None
    estimated_contract_value: float | None = None
    location_scope: str | None = None
    expected_start_date: str | None = None
    payment_terms: str | None = None
    financing_requirements: str | None = None
    performance_bond_required: bool | None = None
    lc_required: bool | None = None
    submission_channel: str = "raw_document_flow"
    attached_documents: list[str] = Field(default_factory=list)
    operator_note: str | None = None


class IntakeReadinessCheck(BaseModel):
    """One user-safe, deterministic pre-workflow readiness check."""

    code: str
    label: str
    passed: bool
    blocking: bool = True
    detail: str


class IntakeReadiness(BaseModel):
    """The single readiness contract rendered by Input Data and enforced by APIs."""

    score: int
    can_start_analysis: bool
    status: Literal["needs_review", "need_more_data", "ready"]
    checks: list[IntakeReadinessCheck] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    unresolved_conflicts: list[str] = Field(default_factory=list)
    policy_version: str = "readiness-policy-v1"
    missing_evidence_codes: list[str] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)


class NormalizedIntakeDraft(BaseModel):
    draft_id: str
    case_submission_id: str
    version: int = 1
    normalized_intake: IntakeDraftPayload
    evidence_map: dict[str, list[str]] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    confidence_flags: list[str] = Field(default_factory=list)
    field_confidence: dict[str, ConfidenceLevel] = Field(default_factory=dict)
    # Provenance category per field: "evidence" (direct extraction),
    # "inferred" (taxonomy/fallback derived from evidence), or "system"
    # (case metadata with no document backing). Drives the Input Data source
    # label so it never shows an ambiguous "Có nguồn" for inferred values.
    field_source: dict[str, Literal["evidence", "inferred", "system"]] = Field(default_factory=dict)
    conflicting_fields: list[dict[str, Any]] = Field(default_factory=list)
    extraction_notes: list[str] = Field(default_factory=list)
    # Safe provenance for deterministic, evidence-backed normalization repair.
    # Never contains raw or safe document content, token mappings, or values.
    normalization_fallbacks: list[dict[str, str]] = Field(default_factory=list)
    canonicalization_events: list[dict[str, str]] = Field(default_factory=list)
    created_by_model: str
    created_at: datetime
    status: DraftStatus = "needs_review"
    readiness: IntakeReadiness | None = None


class NormalizationModelOutput(BaseModel):
    normalized_intake: IntakeDraftPayload
    evidence_map: dict[str, list[str]] = Field(default_factory=dict)
    safe_value_tokens: dict[str, str] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    confidence_flags: list[str] = Field(default_factory=list)
    field_confidence: dict[str, ConfidenceLevel] = Field(default_factory=dict)
    conflicting_fields: list[dict[str, Any]] = Field(default_factory=list)
    extraction_notes: list[str] = Field(default_factory=list)

    @field_validator("safe_value_tokens", mode="before")
    @classmethod
    def canonicalize_safe_value_tokens(cls, value: Any) -> Any:
        """Accept JSON numeric tokens from providers while retaining string lookup keys."""
        if not isinstance(value, dict):
            return value
        return {
            str(key): str(token)
            for key, token in value.items()
            if token is not None
        }


class ConfirmIntakeRequest(BaseModel):
    intake: IntakeDraftPayload | None = None
    confirmed_by: str = "founder"
    correction_reasons: dict[str, str] = Field(default_factory=dict)
    evidence_map: dict[str, list[str]] | None = None


class ConfirmedIntake(BaseModel):
    confirmed_intake_id: str
    case_submission_id: str
    draft_id: str
    intake: CaseIntake
    confirmed_by: str
    confirmed_at: datetime
    evidence_map: dict[str, list[str]] = Field(default_factory=dict)
    corrections: list[dict[str, Any]] = Field(default_factory=list)
    lifecycle_status: Literal["active", "candidate", "superseded"] = "active"
    active_revision_id: str | None = None
    revision_candidate: dict[str, Any] | None = None


class StructuredReasoningSummary(BaseModel):
    objective: str = ""
    evidence_reviewed: list[str] = Field(default_factory=list)
    checks_performed: list[str] = Field(default_factory=list)
    key_findings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    result_status: str = ""
    next_route: str = ""


class CitationLineageStep(BaseModel):
    source_type: Literal[
        "agent_artifact",
        "calculation",
        "risk_rule",
        "team_pack",
        "submitted_evidence",
        "confirmed_change",
    ]
    source_id: str = Field(min_length=1)
    display_label: str = Field(min_length=1)


class CitationRef(BaseModel):
    citation_id: str = Field(min_length=1)
    source_type: Literal[
        "agent_artifact",
        "team_pack",
        "submitted_evidence",
        "confirmed_change",
    ]
    source_id: str = Field(min_length=1)
    display_label: str = Field(min_length=1)
    lineage: list[CitationLineageStep] = Field(default_factory=list)


class DecisionClaim(BaseModel):
    claim_id: str = Field(min_length=1)
    lead: str | None = Field(default=None, min_length=1)
    text: str = Field(min_length=1)
    citation_ids: list[str] = Field(min_length=1)


class DecisionNarrativeBlock(BaseModel):
    section_id: Literal[
        "financial_viability",
        "risk_and_execution",
        "partner_fit",
        "conditions_and_uncertainty",
    ]
    lead: str = Field(min_length=3, max_length=180)
    body: str = Field(min_length=3, max_length=900)
    citation_sources: list[Literal["finance", "risk", "partner"]] = Field(min_length=1)


class DecisionNarrative(BaseModel):
    executive_rationale: str = Field(min_length=12, max_length=1_200)
    blocks: list[DecisionNarrativeBlock] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def require_one_block_per_report_section(self) -> "DecisionNarrative":
        expected = {
            "financial_viability",
            "risk_and_execution",
            "partner_fit",
            "conditions_and_uncertainty",
        }
        actual = {block.section_id for block in self.blocks}
        if actual != expected or len(actual) != len(self.blocks):
            raise ValueError("Decision narrative must contain one block for every report section.")
        return self


class DecisionSection(BaseModel):
    section_id: Literal[
        "financial_viability",
        "risk_and_execution",
        "partner_fit",
        "conditions_and_uncertainty",
    ]
    title: str = Field(min_length=1)
    claims: list[DecisionClaim] = Field(min_length=1)


class DecisionBrief(BaseModel):
    funding_need: float | None = None
    currency: str = "VND"
    risk_level: str | None = None
    evidence_coverage: float | None = Field(default=None, ge=0, le=1)
    partner_product: str | None = None
    partner_name: str | None = None
    protective_condition: str | None = None


class DecisionChangeSummary(BaseModel):
    change_type: str
    field: str
    before: Any
    after: Any
    unit: str
    citation_ids: list[str] = Field(min_length=1)


class DecisionMetricChange(BaseModel):
    metric: str
    before: Any
    after: Any
    direction: Literal["increased", "decreased", "changed", "unchanged"]


class DecisionCashflowComparisonPoint(BaseModel):
    """One verified period shown in a version-to-version cashflow comparison."""

    period: str = Field(min_length=1)
    previous_expected_cash_in: float | None = None
    current_expected_cash_in: float | None = None
    previous_expected_cash_out: float | None = None
    current_expected_cash_out: float | None = None
    previous_closing_cash: float | None = None
    current_closing_cash: float | None = None
    previous_reserve_gap: float | None = None
    current_reserve_gap: float | None = None


class DecisionImpactStep(BaseModel):
    """A deterministic, cited explanation of one stage's revision outcome."""

    stage: Literal["founder_change", "finance", "risk", "decision"]
    title: str = Field(min_length=1)
    outcome: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    citation_ids: list[str] = Field(default_factory=list)


class DecisionRuleVersionImpact(BaseModel):
    """A compact, auditable version-history note for one Decision Rule."""

    rule_id: str = Field(min_length=1)
    evaluated_versions: list[int] = Field(default_factory=list)
    conclusion_changed_versions: list[int] = Field(default_factory=list)
    value_changed_versions: list[int] = Field(default_factory=list)
    summary: str = Field(min_length=1)
    citation_ids: list[str] = Field(default_factory=list)


class DecisionComparison(BaseModel):
    case_id: str
    previous_version: int
    current_version: int
    previous_recommendation: DecisionState
    current_recommendation: DecisionState
    recommendation_changed: bool
    metric_changes: list[DecisionMetricChange] = Field(default_factory=list)
    risk_changed: bool = False
    partner_changed: bool = False
    conditions_changed: bool = False
    explanation: str
    stability_reason: str | None = None
    impact_steps: list[DecisionImpactStep] = Field(default_factory=list)
    cashflow_comparison: list[DecisionCashflowComparisonPoint] = Field(
        default_factory=list
    )
    rule_version_impacts: list[DecisionRuleVersionImpact] = Field(
        default_factory=list
    )


class DecisionConfidenceFactor(BaseModel):
    code: str = Field(min_length=1)
    label: str = Field(min_length=1)
    points: int
    max_points: int = Field(ge=0)
    rationale: str = Field(min_length=1)
    citation_ids: list[str] = Field(default_factory=list)


DecisionRuleStatus = Literal[
    "passed",
    "warning",
    "hit",
    "not_triggered",
    "not_evaluable",
    "not_applicable",
]
DecisionDisposition = Literal[
    "proceed",
    "hold",
    "pending_founder_approval",
    "blocked",
]


class DecisionRuleEvaluation(BaseModel):
    """One deterministic, evidence-bound score owned by exactly one agent."""

    rule_id: Literal[
        "RR-001",
        "RR-002",
        "RR-003",
        "RR-004",
        "RR-005",
        "RR-006",
        "RR-007",
    ]
    risk_type: str = Field(min_length=1)
    owner_agent: Literal[
        "Data & Finance Agent",
        "Risk & Compliance Agent",
        "Decision & Partner Agent",
    ]
    trigger_condition: str = Field(min_length=1)
    severity: Literal["Medium", "High", "Critical"]
    required_action: str = Field(min_length=1)
    status: DecisionRuleStatus
    raw_value: Any = None
    threshold: Any = None
    score: int | None = Field(default=None, ge=1, le=5)
    weight: float = Field(gt=0, le=1)
    weighted_points: float | None = Field(default=None, ge=0, le=100)
    rationale: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    hard_gate_triggered: bool = False


class DecisionOptionEvaluation(BaseModel):
    option: DecisionState
    eligible: bool
    selected: bool = False
    supporting_rule_ids: list[str] = Field(default_factory=list)
    blocker_rule_ids: list[str] = Field(default_factory=list)
    trade_off: str = Field(min_length=1)


class DecisionPolicyEvaluation(BaseModel):
    """The deterministic policy result consumed by Decision Agent and UI."""

    model_version: Literal["rr-weighted-v1"] = "rr-weighted-v1"
    weighted_score: float | None = Field(default=None, ge=0, le=100)
    assessed_weight: float = Field(ge=0, le=1)
    score_status: Literal["complete", "provisional"]
    missing_rule_ids: list[str] = Field(default_factory=list)
    recommendation: DecisionState
    disposition: DecisionDisposition
    founder_approval_required: bool = False
    hard_gate_rule_ids: list[str] = Field(default_factory=list)
    decisive_rule_ids: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1)
    rule_evaluations: list[DecisionRuleEvaluation] = Field(default_factory=list)
    option_evaluations: list[DecisionOptionEvaluation] = Field(default_factory=list)


class DecisionDashboardMetric(BaseModel):
    """One evidence-bound metric in the Founder decision cockpit."""

    code: Literal[
        "weighted_score",
        "funding_need",
        "lowest_cash_period",
        "gross_margin",
        "risk_level",
        "evidence_coverage",
    ]
    label: str = Field(min_length=1)
    value: Any = None
    unit: str | None = None
    tone: Literal["neutral", "positive", "caution", "critical"] = "neutral"
    citation_ids: list[str] = Field(default_factory=list)


class DecisionCashflowPoint(BaseModel):
    period: str = Field(min_length=1)
    closing_cash: float
    reserve_gap: float = Field(ge=0)
    expected_cash_in: float | None = None
    expected_cash_out: float | None = None
    reserve_minimum: float | None = None


class DecisionScheduleCoverage(BaseModel):
    """How much of the contract has verified payment timing."""

    scheduled_revenue: float = Field(ge=0)
    contract_value: float = Field(gt=0)
    coverage_ratio: float = Field(ge=0, le=1)
    unscheduled_contract_value: float = Field(ge=0)
    citation_ids: list[str] = Field(default_factory=list)


class DecisionPrimaryVisual(BaseModel):
    """A deterministic visual selection; the model never authors chart config."""

    type: Literal["cashflow_timeline", "decision_drivers"]
    title: str = Field(min_length=1)
    takeaway: str = Field(min_length=1)
    points: list[DecisionCashflowPoint] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)


class DecisionDriver(BaseModel):
    code: Literal["finance", "risk", "partner", "evidence"]
    label: str = Field(min_length=1)
    finding: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    tone: Literal["positive", "neutral", "caution", "critical"] = "neutral"
    citation_ids: list[str] = Field(default_factory=list)


class DecisionDashboardView(BaseModel):
    """Stable shell with conditional, evidence-backed decision modules."""

    layout_version: Literal["adaptive-v1"] = "adaptive-v1"
    metrics: list[DecisionDashboardMetric] = Field(default_factory=list)
    primary_visual: DecisionPrimaryVisual
    schedule_coverage: DecisionScheduleCoverage | None = None
    drivers: list[DecisionDriver] = Field(default_factory=list)
    hero_rule_ids: list[str] = Field(default_factory=list)
    policy_evaluation: DecisionPolicyEvaluation | None = None
    partner_candidates: list[dict[str, Any]] = Field(default_factory=list)


class DecisionReport(BaseModel):
    report_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    decision_version: int = Field(ge=1)
    recommendation: DecisionState
    executive_rationale: str = Field(min_length=1)
    sections: list[DecisionSection] = Field(min_length=1)
    decisive_reasons: list[str] = Field(default_factory=list)
    required_conditions: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel
    confidence_score: int | None = Field(default=None, ge=0, le=100)
    confidence_basis: str = Field(min_length=1)
    confidence_factors: list[DecisionConfidenceFactor] = Field(default_factory=list)
    citations: list[CitationRef] = Field(default_factory=list)
    decision_brief: DecisionBrief | None = None
    change_summary: list[DecisionChangeSummary] = Field(default_factory=list)
    dashboard_view: DecisionDashboardView | None = None
    policy_evaluation: DecisionPolicyEvaluation | None = None

    @model_validator(mode="after")
    def require_known_claim_citations(self) -> "DecisionReport":
        known = {citation.citation_id for citation in self.citations}
        referenced = {
            citation_id
            for section in self.sections
            for claim in section.claims
            for citation_id in claim.citation_ids
        }
        referenced.update(
            citation_id
            for factor in self.confidence_factors
            for citation_id in factor.citation_ids
        )
        if self.dashboard_view is not None:
            referenced.update(
                citation_id
                for metric in self.dashboard_view.metrics
                for citation_id in metric.citation_ids
            )
            referenced.update(self.dashboard_view.primary_visual.citation_ids)
            if self.dashboard_view.schedule_coverage is not None:
                referenced.update(self.dashboard_view.schedule_coverage.citation_ids)
            referenced.update(
                citation_id
                for driver in self.dashboard_view.drivers
                for citation_id in driver.citation_ids
            )
        policies = [
            policy
            for policy in (
                self.policy_evaluation,
                self.dashboard_view.policy_evaluation if self.dashboard_view else None,
            )
            if policy is not None
        ]
        referenced.update(
            citation_id
            for policy in policies
            for evaluation in policy.rule_evaluations
            for citation_id in evaluation.citation_ids
        )
        unknown = sorted(referenced - known)
        if unknown:
            raise ValueError(f"Decision report contains unknown citations: {unknown}")
        return self


class CommonAgentOutput(BaseModel):
    agent_name: str
    status: AgentStatus
    summary: str
    key_findings: list[str] = Field(default_factory=list)
    evidence_used: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel
    requires_human_approval: bool = False
    approval_reason: list[str] = Field(default_factory=list)
    next_recommended_route: str
    reasoning_summary: StructuredReasoningSummary | None = None
    input_artifact: str = "CasePackage"
    output_artifact: str = ""
    cross_agent_conflicts: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def normalize_execution_status(self) -> "CommonAgentOutput":
        if self.missing_evidence and self.status == "completed":
            self.status = "need_more_data"
        if self.status == "escalated":
            self.requires_human_approval = True
        return self


class FinanceAgentOutput(CommonAgentOutput):
    funding_need: float | None = None
    cashflow_warning: list[str] = Field(default_factory=list)
    key_metrics: list[dict[str, Any]] = Field(default_factory=list)
    capacity_assessment: str | None = None
    rule_evaluations: list[DecisionRuleEvaluation] = Field(default_factory=list)


class RiskAgentOutput(CommonAgentOutput):
    risk_level: str | None = None
    risk_flags: list[str] = Field(default_factory=list)
    rule_hits: list[str] = Field(default_factory=list)
    human_checkpoints: list[str] = Field(default_factory=list)
    rule_evaluations: list[DecisionRuleEvaluation] = Field(default_factory=list)


class DecisionAgentOutput(CommonAgentOutput):
    recommended_decision: DecisionState
    required_actions: list[str] = Field(default_factory=list)
    partner_recommendation: str | None = None
    risk_notes: list[str] = Field(default_factory=list)
    policy_evaluation: DecisionPolicyEvaluation | None = None

    @model_validator(mode="after")
    def align_status_with_recommendation(self) -> "DecisionAgentOutput":
        if self.recommended_decision == "need_more_data":
            self.status = "need_more_data"
            self.next_recommended_route = "need_more_data"
        return self


class MatchResult(BaseModel):
    match_status: MatchStatus
    matched_keys: dict[str, str] = Field(default_factory=dict)
    match_issues: list[str] = Field(default_factory=list)
    candidate_matches: list[dict[str, Any]] = Field(default_factory=list)
    confidence: float = 0.0
    resolution_method: str | None = None


class EvidenceGateResult(BaseModel):
    status: Literal[
        "case_package_ready",
        "candidate_review",
        "new_external_entity",
        "not_matched",
        "need_more_data",
    ]
    match_status: MatchStatus
    matched_entities: dict[str, Any] = Field(default_factory=dict)
    candidate_matches: list[dict[str, Any]] = Field(default_factory=list)
    completeness_score: float = Field(ge=0, le=1)
    evidence_quality: Literal["high", "medium", "low"]
    blocking_issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    case_package_id: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class CasePackage(BaseModel):
    case_meta: dict[str, Any]
    # Baseline operating context from the Team Pack.  These records are evidence
    # for the existing agents, not a new decision engine or a mutable source.
    opc_profile: dict[str, Any] = Field(default_factory=dict)
    service_catalog: list[dict[str, Any]] = Field(default_factory=list)
    relevant_services: list[dict[str, Any]] = Field(default_factory=list)
    customer: dict[str, Any] | None = None
    contract: dict[str, Any] | None = None
    orders: list[dict[str, Any]] = Field(default_factory=list)
    invoices: list[dict[str, Any]] = Field(default_factory=list)
    bank_txn: list[dict[str, Any]] = Field(default_factory=list)
    cashflow: dict[str, Any] | None = None
    cashflow_series: list[dict[str, Any]] = Field(default_factory=list)
    credit_profile: dict[str, Any] | None = None
    credit_profiles: list[dict[str, Any]] = Field(default_factory=list)
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    risk_rules: list[dict[str, Any]] = Field(default_factory=list)
    bank_products: list[dict[str, Any]] = Field(default_factory=list)
    governance_snapshot: dict[str, Any] = Field(default_factory=dict)
    governance_evaluations: list[dict[str, Any]] = Field(default_factory=list)
    partner_catalog_snapshot: dict[str, Any] = Field(default_factory=dict)
    api_governance_snapshot: dict[str, Any] = Field(default_factory=dict)
    api_governance_evaluations: list[dict[str, Any]] = Field(default_factory=list)
    derived_metrics: dict[str, Any] = Field(default_factory=dict)
    document_status: dict[str, bool] = Field(default_factory=dict)
    missing_evidence: list[str] = Field(default_factory=list)
    match_status: MatchStatus
    readiness_status: ReadinessStatus
    external_case_evidence: dict[str, Any] = Field(default_factory=dict)
    internal_opc_context: dict[str, Any] = Field(default_factory=dict)
    evidence_gate_result: EvidenceGateResult | None = None
    source_workbook: str | None = None
    source_documents: list[dict[str, Any]] = Field(default_factory=list)
    data_as_of: str | None = None
    masked_fields: list[str] = Field(default_factory=list)


class DecisionCard(BaseModel):
    recommended_decision: DecisionState
    confidence: ConfidenceLevel
    confidence_score: int | None = Field(default=None, ge=0, le=100)
    confidence_basis: str | None = None
    confidence_factors: list[DecisionConfidenceFactor] = Field(default_factory=list)
    top_reasons: list[str] = Field(default_factory=list)
    required_actions: list[str] = Field(default_factory=list)
    partner_recommendation: str | None = None
    risk_notes: list[str] = Field(default_factory=list)
    approval_status: ApprovalStatus


class ApprovalDecision(BaseModel):
    requires_human_approval: bool
    approval_reason: list[str] = Field(default_factory=list)
    approval_status: ApprovalStatus
    approval_reason_codes: list[str] = Field(default_factory=list)
    approval_conditions: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)


class DashboardMeta(BaseModel):
    case_id: str
    request_type: str
    requested_action: str
    submission_channel: str
    generated_at: str
    source_workbook: str


class DashboardStatusBlock(BaseModel):
    dashboard_status: DashboardStatus
    terminal_state: TerminalState
    match_status: MatchStatus
    readiness_status: ReadinessStatus
    approval_status: ApprovalStatus
    recommended_decision: DecisionState | None = None

    @model_validator(mode="after")
    def ensure_outcome_consistency(self) -> "DashboardStatusBlock":
        if self.dashboard_status != self.terminal_state:
            raise ValueError("dashboard_status and terminal_state must match")
        if (
            self.recommended_decision == "need_more_data"
            and self.terminal_state != "need_more_data"
        ):
            raise ValueError("need_more_data recommendation requires need_more_data terminal state")
        if (
            self.approval_status == "pending_founder_approval"
            and self.terminal_state != "approval_pending"
        ):
            raise ValueError("pending founder approval requires approval_pending terminal state")
        return self


class DashboardInputZone(BaseModel):
    intake_summary: dict[str, Any] = Field(default_factory=dict)
    matched_entities: dict[str, Any] = Field(default_factory=dict)
    data_health: dict[str, Any] = Field(default_factory=dict)
    operating_signals: dict[str, Any] = Field(default_factory=dict)


class DashboardWorkflowZone(BaseModel):
    workflow_path: list[str] = Field(default_factory=list)
    agents: list[SerializeAsAny[CommonAgentOutput]] = Field(default_factory=list)
    gate_events: list[dict[str, Any]] = Field(default_factory=list)
    current_outcome_summary: str = ""
    workbench: dict[str, Any] = Field(default_factory=dict)


class DashboardDecisionZone(BaseModel):
    decision_card: DecisionCard | None = None
    decision_report: DecisionReport | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    decision_comparison: DecisionComparison | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    approval_panel: dict[str, Any] = Field(default_factory=dict)
    recommended_actions: list[str] = Field(default_factory=list)
    partner_options: list[dict[str, Any]] = Field(default_factory=list)
    report_headlines: dict[str, str] = Field(default_factory=dict)


class DashboardPayload(BaseModel):
    meta: DashboardMeta
    status: DashboardStatusBlock
    zone_input_data: DashboardInputZone
    zone_agent_workflow: DashboardWorkflowZone
    zone_decision_dashboard: DashboardDecisionZone
    report_snippets: dict[str, str] = Field(default_factory=dict)
