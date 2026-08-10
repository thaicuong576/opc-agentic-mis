from opc_mis.contracts import CaseIntake, MatchResult
from opc_mis.repository import WorkbookRepository


CANDIDATE_REVIEW_MIN_CONFIDENCE = 0.70


def resolve_match(intake: CaseIntake, repository: WorkbookRepository) -> MatchResult:
    match_issues: list[str] = []
    matched_keys: dict[str, str] = {}

    candidates = repository.customer_candidates(
        customer_id=intake.customer_id,
        customer_name=intake.customer_name,
        tax_code=intake.tax_code,
        location_scope=intake.location_scope,
    )
    if not candidates:
        if intake.customer_id and not intake.customer_name and not intake.tax_code:
            return MatchResult(
                match_status="not_matched",
                match_issues=[f"customer_id {intake.customer_id} was not found"],
                confidence=0,
                resolution_method="internal_id_not_found",
            )
        return MatchResult(
            match_status="new_external_entity",
            match_issues=["No internal customer candidate matched the external identity."],
            confidence=0,
            resolution_method="external_identity_not_found",
        )

    review_candidates = [
        candidate
        for candidate in candidates
        if candidate["confidence"] >= CANDIDATE_REVIEW_MIN_CONFIDENCE
    ]
    if not review_candidates:
        return MatchResult(
            match_status="new_external_entity",
            match_issues=["No sufficiently related internal customer candidate matched the external identity."],
            confidence=0,
            resolution_method="external_identity_not_found",
        )

    top = review_candidates[0]
    close_candidates = [
        item
        for item in review_candidates
        if top["confidence"] - item["confidence"] <= 0.05
    ]
    # A weak fuzzy name match is never enough to attach an external case to an
    # internal customer. Treat it as a new entity instead of blocking the
    # commercial review on an unverified internal association.
    weak_unanchored_name_match = (
        not intake.customer_id
        and not intake.tax_code
        and top["resolution_method"] in {"name_similarity", "name_location_similarity"}
        and top["confidence"] < 0.85
    )
    if weak_unanchored_name_match:
        return MatchResult(
            match_status="new_external_entity",
            match_issues=["A similar internal name was found but no stable identifier confirms the same legal entity."],
            confidence=top["confidence"],
            resolution_method="external_identity_not_found",
        )
    if top["confidence"] < 0.85 or len(close_candidates) > 1:
        return MatchResult(
            match_status="candidate_review",
            match_issues=["Entity resolution requires operator confirmation."],
            candidate_matches=review_candidates[:5],
            confidence=top["confidence"],
            resolution_method=top["resolution_method"],
        )

    resolved_customer_id = top["customer_id"]
    customer = repository.find_customer(resolved_customer_id)
    matched_keys["customer_id"] = resolved_customer_id

    if intake.contract_id:
        contract = repository.find_contract(intake.contract_id)
        if contract is None:
            match_issues.append(f"contract_id {intake.contract_id} was not found")
        else:
            matched_keys["contract_id"] = intake.contract_id
            if customer is not None and contract.get("customer_id") != resolved_customer_id:
                match_issues.append(
                    f"contract_id {intake.contract_id} does not belong to customer_id {resolved_customer_id}"
                )
    elif intake.opportunity_id:
        matched_keys["opportunity_id"] = intake.opportunity_id

    return MatchResult(
        match_status="matched" if not match_issues else "not_matched",
        matched_keys=matched_keys,
        match_issues=match_issues,
        candidate_matches=review_candidates[:5],
        confidence=top["confidence"] if not match_issues else 0,
        resolution_method=top["resolution_method"],
    )
