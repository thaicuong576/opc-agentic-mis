from datetime import datetime, timezone

from opc_mis.contracts import CaseIntake, CasePackage, MatchResult
from opc_mis.evidence_gate import evaluate_evidence_gate, external_onboarding_blockers
from opc_mis.metrics import build_finance_metrics
from opc_mis.repository import WorkbookRepository

REQUEST_TYPES_REQUIRING_CREDIT_PROFILE = {
    "working_capital_request",
    "performance_bond_request",
    "partner_precheck_review",
}


def _append_missing(missing_evidence: list[str], code: str) -> None:
    if code not in missing_evidence:
        missing_evidence.append(code)


def _build_missing_evidence(
    intake: CaseIntake,
    customer: dict | None,
    contract: dict | None,
    orders: list[dict],
    invoices: list[dict],
    cashflow: dict | None,
    credit_profile: dict | None,
    alerts: list[dict],
) -> list[str]:
    missing_evidence: list[str] = []

    if customer is None:
        _append_missing(missing_evidence, "customer_match_confirmed")
    # contract_id is optional in entity resolution — only validate it when
    # explicitly provided.  Without a contract the intake is still complete.
    if intake.contract_id and contract is None:
        _append_missing(missing_evidence, "contract_match_confirmed")
    # Invoice is optional — only require it when a contract_id was explicitly
    # selected in entity resolution.  Without a contract there is no invoice to
    # match, and the intake is still reviewable without one.
    if intake.contract_id and not invoices:
        _append_missing(missing_evidence, "latest_invoice_status")
    if cashflow is None:
        _append_missing(missing_evidence, "cashflow_snapshot")
    if intake.request_type in REQUEST_TYPES_REQUIRING_CREDIT_PROFILE and credit_profile is None:
        _append_missing(missing_evidence, "credit_profile")

    if intake.request_type in {"contract_acceptance_review", "contract_continuation_review"}:
        delivery_notes = [order.get("delivery_note") for order in orders if "delivery_note" in order]
        if delivery_notes and not any(delivery_notes):
            _append_missing(missing_evidence, "execution_capacity_evidence")

    if intake.request_type == "partner_precheck_review":
        evidence_text = " ".join(
            [
                str(credit_profile.get("precheck_note", "")) if credit_profile else "",
                *[str(alert.get("description", "")) for alert in alerts],
            ]
        ).lower()
        if "supplier confirmation" in evidence_text:
            _append_missing(missing_evidence, "supplier_confirmation")
        if "document_release_clearance" not in intake.attached_documents:
            _append_missing(missing_evidence, "document_release_clearance")
        if {
            "supplier_confirmation",
            "document_release_clearance",
        }.intersection(missing_evidence):
            _append_missing(missing_evidence, "external_submission_readiness")

    return missing_evidence


def build_case_package(
    intake: CaseIntake,
    repository: WorkbookRepository,
    match_result: MatchResult,
    *,
    evidence_map: dict[str, list[str]] | None = None,
    source_documents: list[dict] | None = None,
    source_workbook: str | None = None,
    governance_snapshot: dict | None = None,
    partner_catalog_snapshot: dict | None = None,
    api_governance_snapshot: dict | None = None,
) -> CasePackage:
    is_external_entity = match_result.match_status == "new_external_entity"
    resolved_customer_id = match_result.matched_keys.get("customer_id") or intake.customer_id
    resolved_contract_id = match_result.matched_keys.get("contract_id") or intake.contract_id
    customer = repository.find_customer(resolved_customer_id) if resolved_customer_id else None
    contract = repository.find_contract(resolved_contract_id) if resolved_contract_id else None
    orders = [] if is_external_entity else repository.orders_for_contract(resolved_contract_id)
    invoices = [] if is_external_entity or not resolved_customer_id else repository.invoices_for_customer(resolved_customer_id)
    bank_txn = [] if is_external_entity or not resolved_customer_id else repository.bank_txns_for_case(resolved_customer_id)
    cashflow = None if is_external_entity else repository.cashflow_snapshot()
    cashflow_series = [] if is_external_entity else repository.cashflow_series()
    credit_profiles = [] if is_external_entity else repository.credit_profiles_for_request(
        intake.request_type,
        resolved_contract_id,
    )
    credit_profile = credit_profiles[0] if credit_profiles else None
    related_record_ids = {resolved_customer_id} if resolved_customer_id else set()
    if resolved_contract_id:
        related_record_ids.add(resolved_contract_id)
    if intake.opportunity_id:
        related_record_ids.add(intake.opportunity_id)
    related_record_ids.update(
        str(order.get("order_id")) for order in orders if order.get("order_id")
    )
    related_record_ids.update(
        str(txn.get("txn_id")) for txn in bank_txn if txn.get("txn_id")
    )
    if not is_external_entity:
        related_record_ids.update(repository.critical_company_transaction_ids())
        related_record_ids.update(repository.cashflow_alert_record_ids(cashflow))
    if credit_profile and credit_profile.get("credit_case_id"):
        related_record_ids.add(str(credit_profile["credit_case_id"]))
    alerts = [] if is_external_entity else repository.alerts_for_records(related_record_ids)
    if governance_snapshot:
        risk_rules = list(governance_snapshot.get("rules_payload", []))
    else:
        risk_rules = repository.risk_rules()
    partner_products = (
        list(partner_catalog_snapshot.get("products", []))
        if partner_catalog_snapshot
        else None
    )
    opc_profile = repository.opc_profile()
    service_catalog = repository.service_catalog()
    relevant_services = repository.relevant_services_for_case(
        orders=orders,
        opportunity_description=intake.opportunity_description,
    )
    bank_products = repository.bank_products_for_case(
        intake.request_type,
        contract=contract,
        customer=customer,
        credit_profile=credit_profile,
        orders=orders,
        products=partner_products,
    )

    evidence_refs = [
        reference
        for references in (evidence_map or {}).values()
        for reference in references
    ]
    missing_evidence = (
        external_onboarding_blockers(intake, evidence_refs=evidence_refs)
        if is_external_entity
        else _build_missing_evidence(
            intake,
            customer,
            contract,
            orders,
            invoices,
            cashflow,
            credit_profile,
            alerts,
        )
    )

    case_meta = {
        "case_id": intake.case_id,
        "request_type": intake.request_type,
        "requested_action": intake.requested_action,
        "submission_channel": intake.submission_channel,
        "attached_documents": list(intake.attached_documents),
        "operator_note": intake.operator_note,
        "customer_name": intake.customer_name,
        "tax_code": intake.tax_code,
        "opportunity_description": intake.opportunity_description,
        "estimated_contract_value": intake.estimated_contract_value,
        "location_scope": intake.location_scope,
        "payment_terms": intake.payment_terms,
        # Analysis never releases a document.  RR-004 starts from this
        # explicit runtime state instead of inferring an absent business fact.
        "document_sent_to_partner": False,
    }
    readiness_status = "decision_ready" if not missing_evidence else "reviewable"
    document_status = {
        "has_contract_scan": "contract_scan" in intake.attached_documents,
        "has_financial_evidence": bool(invoices) and cashflow is not None,
        "has_credit_profile": credit_profile is not None,
    }

    case_package = CasePackage(
        case_meta=case_meta,
        opc_profile=opc_profile,
        service_catalog=service_catalog,
        relevant_services=relevant_services,
        customer=customer,
        contract=contract,
        orders=orders,
        invoices=invoices,
        bank_txn=bank_txn,
        cashflow=cashflow,
        cashflow_series=cashflow_series,
        credit_profile=credit_profile,
        credit_profiles=credit_profiles,
        alerts=alerts,
        risk_rules=risk_rules,
        bank_products=bank_products,
        governance_snapshot=governance_snapshot or {},
        partner_catalog_snapshot={
            key: value
            for key, value in (partner_catalog_snapshot or {}).items()
            if key != "products"
        },
        api_governance_snapshot=api_governance_snapshot or {},
        document_status=document_status,
        missing_evidence=missing_evidence,
        match_status=match_result.match_status,
        readiness_status=readiness_status,
        external_case_evidence={
            "normalized_intake": intake.model_dump(mode="json"),
            "evidence_map": evidence_map or {},
        },
        internal_opc_context={} if is_external_entity else {
            "opc_profile": opc_profile,
            "service_catalog": service_catalog,
            "relevant_services": relevant_services,
            "customer": customer,
            "contract": contract,
            "orders": orders,
            "invoices": invoices,
            "bank_txn": bank_txn,
            "cashflow": cashflow,
            "credit_profile": credit_profile,
            "alerts": alerts,
            "risk_rules": risk_rules,
            "bank_products": bank_products,
        },
        source_workbook=source_workbook,
        source_documents=source_documents or [],
        data_as_of=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        masked_fields=["customer_id", "contract_id", "bank_txn"],
    )
    case_package.derived_metrics = build_finance_metrics(case_package)
    case_package.evidence_gate_result = evaluate_evidence_gate(
        intake,
        match_result,
        case_package,
        evidence_refs=evidence_refs,
    )
    case_package.readiness_status = (
        "decision_ready"
        if case_package.evidence_gate_result.status == "case_package_ready"
        else "reviewable"
    )
    return case_package
