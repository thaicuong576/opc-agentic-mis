from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd


REQUEST_TYPE_TO_CREDIT_KEYWORDS = {
    "contract_acceptance_review": ["Performance bond", "Working capital line"],
    "contract_continuation_review": ["Working capital line"],
    "working_capital_request": ["Working capital line", "Micro working capital"],
    "performance_bond_request": ["Performance bond"],
    "partner_precheck_review": ["Working capital line", "Performance bond", "Trade finance"],
}
CONTEXT_BOUND_REVIEW_REQUEST_TYPES = {
    "contract_acceptance_review",
    "contract_continuation_review",
    "partner_precheck_review",
}


def _canonical_keywords(values: list[str]) -> list[str]:
    keywords: list[str] = []
    combined = " ".join(str(value or "") for value in values).lower()
    if "performance bond" in combined:
        keywords.append("Performance bond")
    if "working capital" in combined:
        keywords.append("Working capital")
    if "trade finance" in combined or "lc" in combined:
        keywords.append("Trade finance/LC")
    return keywords


def _cashflow_record_key(value: object) -> str:
    if pd.isna(value):
        return ""
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return str(value)
    return parsed.strftime("%Y-%m")


def _severity_rank(value: object) -> int:
    return {
        "critical": 3,
        "high": 2,
        "medium": 1,
        "low": 0,
    }.get(str(value or "").lower(), -1)


def _ordered_cashflow_frame(cashflow: pd.DataFrame) -> pd.DataFrame:
    if cashflow.empty or "month" not in cashflow:
        return cashflow.copy()

    ordered = cashflow.copy()
    ordered["_month_sort"] = pd.to_datetime(ordered["month"], errors="coerce")
    sortable = ordered[ordered["_month_sort"].notna()].sort_values("_month_sort")
    unsortable = ordered[ordered["_month_sort"].isna()]
    combined = pd.concat([sortable, unsortable], ignore_index=True)
    return combined.drop(columns="_month_sort")


class WorkbookRepository:
    def __init__(self, sheets: dict[str, pd.DataFrame]):
        self._sheets = {
            name: frame.copy() if isinstance(frame, pd.DataFrame) else pd.DataFrame(frame)
            for name, frame in sheets.items()
        }

    @classmethod
    def from_frames(cls, sheets: dict[str, pd.DataFrame]) -> "WorkbookRepository":
        return cls(sheets)

    @classmethod
    def from_excel(cls, workbook_path: str | Path) -> "WorkbookRepository":
        sheets = pd.read_excel(workbook_path, sheet_name=None)
        return cls({name: frame for name, frame in sheets.items()})

    def get_sheet(self, sheet_name: str) -> pd.DataFrame:
        frame = self._sheets.get(sheet_name)
        if frame is None:
            return pd.DataFrame()
        return frame.copy()

    def opc_profile(self) -> dict[str, object]:
        """Return the immutable OPC baseline as a field/value mapping."""
        profile = self.get_sheet("02_OPC_PROFILE")
        if profile.empty or not {"field", "value"}.issubset(profile.columns):
            return {}
        return {
            str(row["field"]): row["value"]
            for row in profile[["field", "value"]].fillna("").to_dict(orient="records")
            if str(row["field"]).strip()
        }

    def service_catalog(self) -> list[dict]:
        """Return the Team Pack service catalog without inventing products."""
        return self.get_sheet("05_PRODUCTS").to_dict(orient="records")

    def relevant_services_for_case(
        self,
        *,
        orders: list[dict] | None = None,
        opportunity_description: str | None = None,
    ) -> list[dict]:
        """Select traceable catalog evidence; fall back to no service match, never a guess."""
        catalog = self.service_catalog()
        by_id = {
            str(service.get("service_id")): service
            for service in catalog
            if service.get("service_id")
        }
        selected: list[dict] = []
        selected_ids: set[str] = set()
        for order in orders or []:
            service_id = str(order.get("service_id") or "")
            service = by_id.get(service_id)
            if service and service_id not in selected_ids:
                selected.append({**service, "match_reason": "order_service_id"})
                selected_ids.add(service_id)

        # A new opportunity often has no internal order.  Match only complete,
        # normalized service-name phrases so the catalog remains evidence rather
        # than a speculative recommendation.
        description = self.normalize_entity_text(opportunity_description)
        if description:
            for service in catalog:
                service_id = str(service.get("service_id") or "")
                service_name = self.normalize_entity_text(service.get("service_name"))
                if service_id and service_name and service_name in description and service_id not in selected_ids:
                    selected.append({**service, "match_reason": "opportunity_service_name"})
                    selected_ids.add(service_id)
        return selected

    def find_customer(self, customer_id: str) -> dict | None:
        customers = self.get_sheet("03_CUSTOMERS")
        if customers.empty:
            return None
        matches = customers[customers["customer_id"] == customer_id]
        if matches.empty:
            return None
        return matches.iloc[0].to_dict()

    @staticmethod
    def normalize_entity_text(value: object) -> str:
        normalized = unicodedata.normalize("NFKD", str(value or ""))
        ascii_text = "".join(char for char in normalized if not unicodedata.combining(char))
        return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()

    def customer_candidates(
        self,
        *,
        customer_id: str | None = None,
        customer_name: str | None = None,
        tax_code: str | None = None,
        location_scope: str | None = None,
    ) -> list[dict]:
        customers = self.get_sheet("03_CUSTOMERS")
        if customers.empty:
            return []
        candidates: list[dict] = []
        normalized_name = self.normalize_entity_text(customer_name)
        normalized_location = self.normalize_entity_text(location_scope)
        for record in customers.to_dict(orient="records"):
            score = 0.0
            method = ""
            if customer_id and str(record.get("customer_id")) == customer_id:
                score, method = 1.0, "internal_id_exact"
            elif tax_code and "tax_code" in record and str(record.get("tax_code")) == tax_code:
                score, method = 1.0, "tax_code_exact"
            elif normalized_name:
                candidate_name = self.normalize_entity_text(record.get("customer_name"))
                if candidate_name == normalized_name:
                    score, method = 0.98, "legal_name_exact"
                else:
                    score = SequenceMatcher(None, normalized_name, candidate_name).ratio()
                    method = "name_similarity"
                    if normalized_location and self.normalize_entity_text(record.get("province")) == normalized_location:
                        score = min(0.97, score + 0.08)
                        method = "name_location_similarity"
            if score >= 0.55:
                candidates.append(
                    {
                        "customer_id": str(record.get("customer_id")),
                        "customer_name": record.get("customer_name"),
                        "province": record.get("province"),
                        "confidence": round(score, 4),
                        "resolution_method": method,
                    }
                )
        return sorted(candidates, key=lambda item: item["confidence"], reverse=True)

    def contracts_for_customer(self, customer_id: str | None) -> list[dict]:
        if not customer_id:
            return []
        contracts = self.get_sheet("04_CONTRACTS")
        if contracts.empty:
            return []
        return contracts[contracts["customer_id"] == customer_id].to_dict(orient="records")

    def find_contract(self, contract_id: str) -> dict | None:
        contracts = self.get_sheet("04_CONTRACTS")
        if contracts.empty:
            return None
        matches = contracts[contracts["contract_id"] == contract_id]
        if matches.empty:
            return None
        return matches.iloc[0].to_dict()

    def orders_for_contract(self, contract_id: str | None) -> list[dict]:
        if not contract_id:
            return []
        orders = self.get_sheet("06_ORDERS")
        if orders.empty:
            return []
        matches = orders[orders["contract_id"] == contract_id]
        return matches.to_dict(orient="records")

    def invoices_for_customer(self, customer_id: str) -> list[dict]:
        invoices = self.get_sheet("07_INVOICES")
        if invoices.empty:
            return []
        matches = invoices[invoices["customer_id"] == customer_id]
        return matches.to_dict(orient="records")

    def bank_txns_for_customer(self, customer_id: str) -> list[dict]:
        bank_txns = self.get_sheet("08_BANK_TXN")
        if bank_txns.empty:
            return []
        matches = bank_txns[bank_txns["counterparty_id"] == customer_id]
        return matches.to_dict(orient="records")

    def critical_company_transaction_ids(self) -> set[str]:
        alerts = self.get_sheet("14_ALERTS")
        if alerts.empty or "related_record" not in alerts:
            return set()

        severity_series = (
            alerts["severity"].fillna("").astype(str).str.lower()
            if "severity" in alerts
            else pd.Series([""] * len(alerts), index=alerts.index)
        )
        critical_alerts = alerts[severity_series == "critical"]

        transaction_ids: set[str] = set()
        for related_record in critical_alerts["related_record"].fillna("").astype(str):
            transaction_ids.update(
                match.upper()
                for match in re.findall(r"TXN-[A-Z0-9]+", related_record, flags=re.IGNORECASE)
            )
        return transaction_ids

    def bank_txns_for_case(self, customer_id: str) -> list[dict]:
        bank_txns = self.get_sheet("08_BANK_TXN")
        if bank_txns.empty:
            return []

        if "counterparty_id" not in bank_txns or "txn_id" not in bank_txns:
            return self.bank_txns_for_customer(customer_id)

        critical_txn_ids = {txn_id.upper() for txn_id in self.critical_company_transaction_ids()}
        txn_id_series = bank_txns["txn_id"].fillna("").astype(str).str.upper()
        mask = bank_txns["counterparty_id"] == customer_id
        if critical_txn_ids:
            mask = mask | txn_id_series.isin(critical_txn_ids)

        matches = bank_txns[mask]
        return matches.drop_duplicates(subset=["txn_id"]).to_dict(orient="records")

    def cashflow_series(self) -> list[dict]:
        cashflow = self.get_sheet("09_CASHFLOW")
        if cashflow.empty:
            return []
        return _ordered_cashflow_frame(cashflow).to_dict(orient="records")

    def cashflow_snapshot(self) -> dict | None:
        cashflow = self.get_sheet("09_CASHFLOW")
        if cashflow.empty:
            return None
        normalized_keys = (
            cashflow["month"].apply(_cashflow_record_key)
            if "month" in cashflow
            else pd.Series([], dtype="object")
        )
        cashflow_by_key = {
            month_key: cashflow.loc[index].to_dict()
            for index, month_key in normalized_keys.items()
            if month_key
        }
        if cashflow_by_key:
            alerts = self.get_sheet("14_ALERTS")
            if not alerts.empty and "related_record" in alerts:
                related_series = alerts["related_record"].fillna("").astype(str)
                alert_matches = alerts[related_series.isin(cashflow_by_key.keys())].copy()
                if not alert_matches.empty:
                    if "severity" in alert_matches:
                        alert_matches["_severity_rank"] = alert_matches["severity"].apply(_severity_rank)
                    else:
                        alert_matches["_severity_rank"] = -1
                    if "alert_date" in alert_matches:
                        alert_matches["_alert_date_sort"] = pd.to_datetime(
                            alert_matches["alert_date"],
                            errors="coerce",
                            unit="D",
                            origin="1899-12-30",
                        )
                    else:
                        alert_matches["_alert_date_sort"] = pd.NaT
                    selected_alert = alert_matches.sort_values(
                        by=["_severity_rank", "_alert_date_sort", "related_record"],
                        ascending=[False, False, False],
                    ).iloc[0]
                    return cashflow_by_key[str(selected_alert["related_record"])]
        if "month" in cashflow:
            ordered_cashflow = _ordered_cashflow_frame(cashflow)
            if not ordered_cashflow.empty:
                return ordered_cashflow.iloc[-1].to_dict()
        return cashflow.iloc[-1].to_dict()

    def cashflow_alert_record_ids(self, cashflow_snapshot: dict | None = None) -> set[str]:
        cashflow = self.get_sheet("09_CASHFLOW")
        if cashflow.empty or "month" not in cashflow:
            return set()

        related_ids: set[str] = set()
        if cashflow_snapshot and cashflow_snapshot.get("month"):
            related_ids.add(_cashflow_record_key(cashflow_snapshot["month"]))

        if {"projected_closing_cash", "cash_reserve_minimum"}.issubset(cashflow.columns):
            projected = pd.to_numeric(cashflow["projected_closing_cash"], errors="coerce")
            reserve = pd.to_numeric(cashflow["cash_reserve_minimum"], errors="coerce")
            stressed_rows = cashflow[projected < reserve]
            related_ids.update(
                _cashflow_record_key(month)
                for month in stressed_rows["month"].tolist()
                if _cashflow_record_key(month)
            )

        return related_ids

    def credit_profile_for_request(self, request_type: str, contract_id: str | None = None) -> dict | None:
        credit_profiles = self.credit_profiles_for_request(request_type, contract_id)
        return credit_profiles[0] if credit_profiles else None

    def credit_profiles_for_request(
        self,
        request_type: str,
        contract_id: str | None = None,
    ) -> list[dict]:
        profiles = self.get_sheet("10_CREDIT_PROFILE")
        if profiles.empty:
            return []

        keywords = REQUEST_TYPE_TO_CREDIT_KEYWORDS.get(request_type, [])
        request_series = profiles["request_type"].fillna("").astype(str)
        basis_series = (
            profiles["collateral_or_basis"].fillna("").astype(str)
            if "collateral_or_basis" in profiles
            else pd.Series([""] * len(profiles), index=profiles.index)
        )

        ordered_matches: list[dict] = []
        seen_credit_case_ids: set[str] = set()

        def append_matches(frame: pd.DataFrame) -> None:
            if frame.empty:
                return
            for record in frame.to_dict(orient="records"):
                credit_case_id = str(record.get("credit_case_id") or "")
                dedupe_key = credit_case_id or str(record)
                if dedupe_key in seen_credit_case_ids:
                    continue
                seen_credit_case_ids.add(dedupe_key)
                ordered_matches.append(record)

        contract_matches = pd.DataFrame(columns=profiles.columns)
        if contract_id:
            contract_matches = profiles[basis_series.str.contains(contract_id, case=False, regex=False)]
            if not contract_matches.empty:
                scoped_request_series = contract_matches["request_type"].fillna("").astype(str)
                append_matches(contract_matches[scoped_request_series == request_type])
                for keyword in keywords:
                    matches = contract_matches[
                        scoped_request_series.str.contains(keyword, case=False, regex=False)
                    ]
                    append_matches(matches)

        append_matches(profiles[request_series == request_type])
        for keyword in keywords:
            matches = profiles[request_series.str.contains(keyword, case=False, regex=False)]
            append_matches(matches)

        # A direct contract reference is verified case-scoped evidence even when an
        # older or generic intake label does not name the exact financing product.
        # Keep request-intent matches first, then retain the remaining linked rows.
        append_matches(contract_matches)

        return ordered_matches

    def alerts_for_records(self, record_ids: set[str]) -> list[dict]:
        if not record_ids:
            return []
        alerts = self.get_sheet("14_ALERTS")
        if alerts.empty:
            return []
        related_series = alerts["related_record"].fillna("").astype(str)
        mask = related_series.apply(
            lambda value: any(record_id in value for record_id in record_ids if record_id)
        )
        return alerts[mask].to_dict(orient="records")

    def alerts_for_record(self, record_id: str | None) -> list[dict]:
        if not record_id:
            return []
        return self.alerts_for_records({record_id})

    def risk_rules(self) -> list[dict]:
        return self.get_sheet("13_RISK_RULES").to_dict(orient="records")

    def bank_products(self) -> list[dict]:
        return self.get_sheet("11_BANK_PRODUCTS").to_dict(orient="records")

    def api_catalog(self) -> list[dict]:
        """Reference metadata only; this never creates a real bank/API client."""
        return self.get_sheet("12_API_CATALOG").to_dict(orient="records")

    def api_handling_rules(self) -> list[dict]:
        return self.get_sheet("22_API_HANDLING_RULES").to_dict(orient="records")

    def bank_products_for_case(
        self,
        request_type: str,
        *,
        contract: dict | None = None,
        customer: dict | None = None,
        credit_profile: dict | None = None,
        orders: list[dict] | None = None,
        products: list[dict] | None = None,
    ) -> list[dict]:
        bank_products = (
            pd.DataFrame(products)
            if products is not None
            else self.get_sheet("11_BANK_PRODUCTS")
        )
        if bank_products.empty:
            return []

        orders = orders or []
        order_notes = " ".join(str(order.get("delivery_note", "")) for order in orders).lower()
        if "resource bottleneck" in order_notes or "contractor" in order_notes:
            return []

        context_keywords: list[str] = []
        if credit_profile and credit_profile.get("request_type"):
            context_keywords.append(str(credit_profile["request_type"]))
        if contract and contract.get("payment_terms"):
            context_keywords.append(str(contract["payment_terms"]))
        context_keywords.extend(
            str(order.get("delivery_note", "")) for order in orders if order.get("delivery_note")
        )

        keyword_pool = _canonical_keywords(context_keywords)
        if not keyword_pool:
            keyword_pool = _canonical_keywords(REQUEST_TYPE_TO_CREDIT_KEYWORDS.get(request_type, []))
        product_series = bank_products["product_name"].fillna("").astype(str)
        mask = product_series.apply(
            lambda value: any(
                keyword.lower() in str(value).lower()
                for keyword in keyword_pool
                if keyword
            )
        )
        filtered = bank_products[mask]
        amount_candidates = [
            (contract or {}).get("contract_value"),
            (credit_profile or {}).get("requested_amount"),
        ]
        evidenced_amounts = [
            float(value) for value in amount_candidates
            if value is not None and not pd.isna(value)
        ]
        if evidenced_amounts and "minimum_amount" in filtered.columns:
            context_amount = max(evidenced_amounts)
            selected_indices: list[int] = []
            for keyword in keyword_pool:
                candidates = filtered[
                    filtered["product_name"].fillna("").astype(str).str.contains(
                        keyword, case=False, regex=False
                    )
                ]
                eligible = candidates[
                    pd.to_numeric(candidates["minimum_amount"], errors="coerce").fillna(0)
                    <= context_amount
                ]
                if eligible.empty:
                    continue
                minimums = pd.to_numeric(eligible["minimum_amount"], errors="coerce").fillna(0)
                selected_indices.extend(eligible[minimums == minimums.max()].index.tolist())
            if selected_indices:
                filtered = filtered.loc[list(dict.fromkeys(selected_indices))]
        return filtered.to_dict(orient="records")
