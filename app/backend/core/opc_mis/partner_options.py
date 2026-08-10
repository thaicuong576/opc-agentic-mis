"""Deterministic, evidence-bounded evaluation of approved partner options."""

from __future__ import annotations

from copy import deepcopy
from typing import Any


_FUNDING_TERMS = (
    "working capital",
    "credit line",
    "trade finance",
    "invoice factoring",
    "factoring",
    "lending",
)


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _ratio(value: Any) -> float:
    """Accept both stored ratios and human percentage notation."""

    number = _number(value)
    return number / 100 if abs(number) > 1 else number


def _product_id(product: dict[str, Any], index: int) -> str:
    return str(
        product.get("bank_product_id")
        or product.get("product_id")
        or product.get("id")
        or f"approved-product-{index}"
    )


def _is_cash_funding_product(product: dict[str, Any]) -> bool:
    searchable = " ".join(
        str(product.get(key) or "")
        for key in ("product_name", "name", "description")
    ).lower()
    return any(term in searchable for term in _FUNDING_TERMS)


def evaluate_partner_options(
    products: list[dict[str, Any]],
    *,
    reference_amount: float,
    confirmed_changes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Apply confirmed case-level conditions and rank authorized options.

    The source product dictionaries are copied. This projection never mutates
    Team Pack data and never introduces a product outside the supplied list.
    """

    finance_changes = [
        deepcopy(change)
        for change in confirmed_changes
        if change.get("change_type") == "finance_condition_change"
    ]
    candidates: list[dict[str, Any]] = []
    for index, source in enumerate(products, start=1):
        product = deepcopy(source)
        original = {
            "annual_rate_or_fee": _number(product.get("annual_rate_or_fee")),
            "processing_fee_rate": _number(product.get("processing_fee_rate")),
            "collateral_ratio": _number(product.get("collateral_ratio")),
            "absolute_fee_vnd": 0.0,
        }
        adjusted = dict(original)
        manual_conditions: list[dict[str, Any]] = []
        for change in finance_changes:
            field = str(change.get("field") or "")
            after = change.get("after")
            if field == "collateral_ratio_delta":
                adjusted["collateral_ratio"] = max(
                    0.0,
                    min(1.0, adjusted["collateral_ratio"] + _ratio(after)),
                )
            elif field == "interest_rate":
                adjusted["annual_rate_or_fee"] = max(0.0, _ratio(after))
            elif field == "fee":
                adjusted["absolute_fee_vnd"] = max(0.0, _number(after))
            elif field in {"collateral", "financing_requirements"}:
                manual_conditions.append(
                    {"field": field, "value": after, "unit": change.get("unit")}
                )

        minimum_amount = _number(product.get("minimum_amount"))
        meets_minimum = reference_amount <= 0 or reference_amount >= minimum_amount
        funding_fit = reference_amount <= 0 or _is_cash_funding_product(product)
        estimated_cash_burden = (
            max(reference_amount, 0.0)
            * (
                adjusted["annual_rate_or_fee"]
                + adjusted["processing_fee_rate"]
                + adjusted["collateral_ratio"]
            )
            + adjusted["absolute_fee_vnd"]
        )
        candidates.append(
            {
                "product_id": _product_id(product, index),
                "bank": product.get("bank") or product.get("bank_name"),
                "product_name": (
                    product.get("product_name")
                    or product.get("name")
                    or _product_id(product, index)
                ),
                "description": product.get("description"),
                "minimum_amount": minimum_amount,
                "annual_rate_or_fee": adjusted["annual_rate_or_fee"],
                "processing_fee_rate": adjusted["processing_fee_rate"],
                "collateral_ratio": adjusted["collateral_ratio"],
                "absolute_fee_vnd": adjusted["absolute_fee_vnd"],
                "automation_level": product.get("automation_level"),
                "fit_note": product.get("fit_note"),
                "funding_fit": funding_fit,
                "meets_minimum_amount": meets_minimum,
                "estimated_cash_burden": estimated_cash_burden,
                "original_conditions": original,
                "adjusted_conditions": adjusted,
                "manual_conditions": manual_conditions,
            }
        )

    candidates.sort(
        key=lambda candidate: (
            not candidate["funding_fit"],
            not candidate["meets_minimum_amount"],
            candidate["estimated_cash_burden"],
            candidate["product_id"],
        )
    )
    for rank, candidate in enumerate(candidates, start=1):
        candidate["rank"] = rank
        candidate["selected_for_review"] = rank == 1
        candidate["selection_basis"] = (
            "Phù hợp nhu cầu bổ sung dòng tiền, đáp ứng mức tối thiểu và có gánh nặng tiền mặt thấp nhất trong các phương án cùng mức phù hợp."
            if rank == 1 and candidate["funding_fit"] and candidate["meets_minimum_amount"]
            else "Được xếp sau theo mức phù hợp nhu cầu vốn, điều kiện số tiền tối thiểu và gánh nặng tiền mặt đã kiểm chứng."
        )

    selected = candidates[0] if candidates else None
    return {
        "re_evaluated": bool(finance_changes),
        "reference_amount": reference_amount,
        "ranking_method": (
            "Ưu tiên phương án cấp vốn phù hợp nhu cầu dòng tiền; sau đó kiểm tra mức tối thiểu, "
            "gánh nặng lãi/phí/tài sản bảo đảm và dùng mã sản phẩm để phá hòa."
        ),
        "applied_changes": finance_changes,
        "selected_product_id": selected["product_id"] if selected else None,
        "selected_product_name": selected["product_name"] if selected else None,
        "candidates": candidates,
    }
