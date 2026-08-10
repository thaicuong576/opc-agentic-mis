from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from opc_mis.case_revisions import FactChange
from opc_mis.governance import GovernanceVersionConflict
from opc_mis.masking import mask_sensitive_payload, sanitize_display_text
from opc_mis.persistence import CaseDeletionBlocked, SQLitePersistenceStore


class SupabaseRequestError(RuntimeError):
    pass


class SupabaseRestClient:
    def __init__(self, url: str, service_role_key: str) -> None:
        self.url = url.rstrip("/")
        self.service_role_key = service_role_key

    def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        payload: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        target = f"{self.url}{path}"
        if query:
            target = f"{target}?{urlencode(query, safe='.*,():') }"
        body = None if payload is None else json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        request_headers = {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            **(headers or {}),
        }
        request = Request(target, data=body, method=method, headers=request_headers)
        try:
            with urlopen(request, timeout=30) as response:
                content = response.read()
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:1000]
            raise SupabaseRequestError(
                f"Supabase request failed with HTTP {error.code}: {detail}"
            ) from error
        return json.loads(content) if content else None

    def upload(self, bucket: str, object_path: str, content: bytes, mime_type: str) -> None:
        target = f"{self.url}/storage/v1/object/{quote(bucket)}/{quote(object_path, safe='/')}"
        request = Request(
            target,
            data=content,
            method="POST",
            headers={
                "apikey": self.service_role_key,
                "Authorization": f"Bearer {self.service_role_key}",
                "Content-Type": mime_type,
                "x-upsert": "true",
            },
        )
        try:
            with urlopen(request, timeout=60):
                return
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:1000]
            raise SupabaseRequestError(
                f"Supabase storage upload failed with HTTP {error.code}: {detail}"
            ) from error


class SupabasePersistenceStore:
    def __init__(self, url: str, service_role_key: str) -> None:
        self.client = SupabaseRestClient(url, service_role_key)

    def _select(
        self,
        table: str,
        *,
        filters: dict[str, str] | None = None,
        order: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        query = {"select": "*", **(filters or {})}
        if order:
            query["order"] = order
        if limit:
            query["limit"] = str(limit)
        return self.client.request("GET", f"/rest/v1/{table}", query=query) or []

    def _upsert(self, table: str, payload: dict[str, Any] | list[dict[str, Any]]) -> None:
        self.client.request(
            "POST",
            f"/rest/v1/{table}",
            payload=payload,
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def _insert(self, table: str, payload: dict[str, Any] | list[dict[str, Any]]) -> None:
        if isinstance(payload, list) and not payload:
            return
        self.client.request(
            "POST",
            f"/rest/v1/{table}",
            payload=payload,
            headers={"Prefer": "return=minimal"},
        )

    def _patch(self, table: str, filters: dict[str, str], payload: dict[str, Any]) -> None:
        self.client.request("PATCH", f"/rest/v1/{table}", query=filters, payload=payload)

    def _delete(self, table: str, filters: dict[str, str]) -> None:
        self.client.request("DELETE", f"/rest/v1/{table}", query=filters)

    def _rpc(self, function: str, payload: dict[str, Any]) -> Any:
        return self.client.request(
            "POST",
            f"/rest/v1/rpc/{function}",
            payload=payload,
        )

    def create_case(self, record: dict[str, Any]) -> None:
        self._upsert(
            "cases",
            {
                "id": record["case_submission_id"],
                "title": record["case_title"],
                "request_type": record["request_type"],
                "requested_action": record["requested_action"],
                "customer_hint": record["customer_hint"],
                "operator_note": record.get("operator_note"),
                "created_by": record["created_by"],
                "created_at": record["created_at"],
                "current_status": record.get("current_status", "created"),
            },
        )

    def update_case_status(self, case_id: str, status: str) -> None:
        self._patch("cases", {"id": f"eq.{case_id}"}, {"current_status": status})

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        rows = self._select("cases", filters={"id": f"eq.{case_id}"}, limit=1)
        if not rows:
            return None
        row = rows[0]
        return {
            "case_submission_id": row["id"],
            "case_title": row["title"],
            "request_type": row["request_type"],
            "requested_action": row["requested_action"],
            "customer_hint": row["customer_hint"],
            "operator_note": row.get("operator_note"),
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "current_status": row["current_status"],
        }

    def list_cases(self) -> list[dict[str, Any]]:
        rows = self._select("cases", order="created_at.desc")
        return [
            {
                "case_submission_id": row["id"],
                "case_title": row["title"],
                "request_type": row["request_type"],
                "requested_action": row["requested_action"],
                "customer_hint": row["customer_hint"],
                "operator_note": row.get("operator_note"),
                "created_by": row["created_by"],
                "created_at": row["created_at"],
                "current_status": row["current_status"],
            }
            for row in rows
        ]

    def add_document(self, record: dict[str, Any], extracted_text: str) -> None:
        self._upsert(
            "case_documents",
            {
                "id": record["document_id"],
                "case_id": record["case_submission_id"],
                "filename": record["filename"],
                "mime_type": record["mime_type"],
                "storage_path": record["storage_path"],
                "document_role": record["document_role"],
                "uploaded_by": record["uploaded_by"],
                "uploaded_at": record["uploaded_at"],
                "extraction_status": record["extraction_status"],
                "extracted_text": extracted_text,
                "extracted_text_summary": record.get("extracted_text_summary"),
                "sha256": record.get("sha256", ""),
                "extractor": record.get("extractor", "pending"),
                "blocks_json": record.get("blocks", []),
                "warnings_json": record.get("warnings", []),
            },
        )

    def store_binary(self, bucket: str, path: str, content: bytes, mime_type: str) -> None:
        self.client.upload(bucket, path, content, mime_type)

    def documents_for_case(self, case_id: str, *, include_text: bool = False) -> list[dict[str, Any]]:
        rows = self._select(
            "case_documents",
            filters={"case_id": f"eq.{case_id}"},
            order="uploaded_at.asc",
        )
        documents = []
        for row in rows:
            item = {
                "document_id": row["id"],
                "case_submission_id": row["case_id"],
                "filename": row["filename"],
                "mime_type": row["mime_type"],
                "storage_path": row["storage_path"],
                "document_role": row["document_role"],
                "uploaded_by": row["uploaded_by"],
                "uploaded_at": row["uploaded_at"],
                "extraction_status": row["extraction_status"],
                "extracted_text_summary": row.get("extracted_text_summary"),
                "sha256": row.get("sha256", ""),
                "extractor": row.get("extractor", "pending"),
                "blocks": row.get("blocks_json") or [],
                "warnings": row.get("warnings_json") or [],
            }
            if include_text:
                item["extracted_text"] = row.get("extracted_text") or ""
            documents.append(item)
        return documents

    def get_document(self, case_id: str, document_id: str, *, include_text: bool = False) -> dict[str, Any] | None:
        return next(
            (
                item
                for item in self.documents_for_case(case_id, include_text=include_text)
                if item["document_id"] == document_id
            ),
            None,
        )

    def save_security_redaction_version(self, record: dict[str, Any], *, token_mapping: dict[str, str]) -> None:
        self._insert(
            "security_redaction_versions",
            {
                "id": record["redaction_version_id"],
                "case_id": record["case_id"],
                "status": record["status"],
                "policy_source": record.get("policy_source", {}),
                "document_sha256": record.get("document_sha256", {}),
                "review_payload": record,
                "token_mapping": token_mapping,
                "masked_fields": record.get("masked_fields", []),
                "detection_summary": record.get("detection_summary", {}),
                "token_count": record.get("token_count", 0),
                "redaction_count": record.get("redaction_count", 0),
                "created_at": record["created_at"],
                "approved_by": record.get("approved_by"),
                "approved_at": record.get("approved_at"),
            },
        )

    def latest_security_redaction_version(self, case_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "security_redaction_versions",
            filters={"case_id": f"eq.{case_id}"},
            order="created_at.desc",
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            **(row.get("review_payload") or {}),
            "status": row["status"],
            "approved_by": row.get("approved_by"),
            "approved_at": row.get("approved_at"),
            "token_mapping": row.get("token_mapping") or {},
        }

    def confirm_security_redaction_version(self, redaction_version_id: str, *, approved_by: str, approved_at: str) -> None:
        self._patch(
            "security_redaction_versions",
            {"id": f"eq.{redaction_version_id}"},
            {"status": "confirmed", "approved_by": approved_by, "approved_at": approved_at},
        )

    def next_draft_version(self, case_id: str) -> int:
        rows = self._select(
            "intake_drafts",
            filters={"case_id": f"eq.{case_id}"},
            order="version.desc",
            limit=1,
        )
        return int(rows[0]["version"]) + 1 if rows else 1

    def save_draft(self, record: dict[str, Any]) -> None:
        self._patch(
            "intake_drafts",
            {"case_id": f"eq.{record['case_submission_id']}", "status": "neq.confirmed"},
            {"status": "superseded"},
        )
        self._insert(
            "intake_drafts",
            {
                "id": record["draft_id"],
                "case_id": record["case_submission_id"],
                "version": record["version"],
                "draft_payload": record["normalized_intake"],
                "evidence_map": record["evidence_map"],
                "missing_fields": record["missing_fields"],
                "confidence_flags": record["confidence_flags"],
                "field_confidence": record.get("field_confidence", {}),
                "conflicting_fields": record.get("conflicting_fields", []),
                "canonicalization_events": record.get("canonicalization_events", []),
                "extraction_notes": record["extraction_notes"],
                "created_by_model": record["created_by_model"],
                "created_at": record["created_at"],
                "status": record["status"],
            },
        )

    def latest_draft(self, case_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "intake_drafts",
            filters={"case_id": f"eq.{case_id}"},
            order="version.desc",
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "draft_id": row["id"],
            "case_submission_id": row["case_id"],
            "version": row["version"],
            "normalized_intake": row["draft_payload"],
            "evidence_map": row["evidence_map"],
            "missing_fields": row["missing_fields"],
            "confidence_flags": row["confidence_flags"],
            "field_confidence": row.get("field_confidence") or {},
            "conflicting_fields": row.get("conflicting_fields") or [],
            "canonicalization_events": row.get("canonicalization_events") or [],
            "extraction_notes": row["extraction_notes"],
            "created_by_model": row["created_by_model"],
            "created_at": row["created_at"],
            "status": row["status"],
        }

    def save_confirmed_intake(self, record: dict[str, Any]) -> None:
        lifecycle_status = record.get("lifecycle_status", "active")
        if lifecycle_status == "active":
            self._patch(
                "confirmed_intakes",
                {
                    "case_id": f"eq.{record['case_submission_id']}",
                    "lifecycle_status": "eq.active",
                    "id": f"neq.{record['confirmed_intake_id']}",
                },
                {"lifecycle_status": "superseded"},
            )
        self._upsert(
            "confirmed_intakes",
            {
                "id": record["confirmed_intake_id"],
                "case_id": record["case_submission_id"],
                "draft_id": record["draft_id"],
                "intake_payload": record["intake"],
                "evidence_map": record.get("evidence_map", {}),
                "corrections": record.get("corrections", []),
                "lifecycle_status": lifecycle_status,
                "confirmed_by": record["confirmed_by"],
                "confirmed_at": record["confirmed_at"],
            },
        )
        self._patch("intake_drafts", {"id": f"eq.{record['draft_id']}"}, {"status": "confirmed"})

    def latest_confirmed_intake(self, case_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "confirmed_intakes",
            filters={
                "case_id": f"eq.{case_id}",
                "lifecycle_status": "eq.active",
            },
            order="confirmed_at.desc",
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "confirmed_intake_id": row["id"],
            "case_submission_id": row["case_id"],
            "draft_id": row["draft_id"],
            "intake": row["intake_payload"],
            "evidence_map": row.get("evidence_map") or {},
            "corrections": row.get("corrections") or [],
            "lifecycle_status": row.get("lifecycle_status", "active"),
            "confirmed_by": row["confirmed_by"],
            "confirmed_at": row["confirmed_at"],
        }

    def latest_candidate_intake(self, case_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "confirmed_intakes",
            filters={
                "case_id": f"eq.{case_id}",
                "lifecycle_status": "eq.candidate",
            },
            order="confirmed_at.desc",
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "confirmed_intake_id": row["id"],
            "case_submission_id": row["case_id"],
            "draft_id": row["draft_id"],
            "intake": row["intake_payload"],
            "evidence_map": row.get("evidence_map") or {},
            "corrections": row.get("corrections") or [],
            "lifecycle_status": row.get("lifecycle_status", "candidate"),
            "confirmed_by": row["confirmed_by"],
            "confirmed_at": row["confirmed_at"],
        }

    def promote_candidate_intake(
        self, case_id: str, confirmed_intake_id: str
    ) -> None:
        self._rpc(
            "promote_upload_candidate_intake",
            {
                "p_case_id": case_id,
                "p_candidate_intake_id": confirmed_intake_id,
            },
        )

    def save_finance_input_snapshot(self, case_id: str, run_id: str, payload: dict[str, Any]) -> None:
        if not case_id or not run_id:
            raise ValueError("Finance input snapshots require case_id and run_id.")
        if not SQLitePersistenceStore._finance_snapshot_is_safe(payload):
            raise ValueError("Finance input snapshot cannot contain raw document content or token mappings.")
        self._upsert(
            "finance_input_snapshots",
            {
                "case_id": case_id,
                "run_id": run_id,
                "snapshot_payload": payload,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def get_finance_input_snapshot(self, case_id: str, run_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "finance_input_snapshots",
            filters={"case_id": f"eq.{case_id}", "run_id": f"eq.{run_id}"},
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "case_id": case_id,
            "run_id": run_id,
            "created_at": row["created_at"],
            **(row.get("snapshot_payload") or {}),
        }

    def create_run(self, record: dict[str, Any]) -> None:
        self._upsert(
            "workflow_runs",
            {
                "id": record["run_id"],
                "case_id": record["case_id"],
                "intake_id": record.get("intake_id"),
                "trace_id": record["trace_id"],
                "run_status": record.get("run_status", "running"),
                "provider": record.get("provider"),
                "model_route": record.get("model_route"),
                "reasoning_tier": record.get("reasoning_tier"),
                "estimated_complexity": record.get("estimated_complexity"),
                "estimated_risk_level": record.get("estimated_risk_level"),
                "route_metadata": record.get("route_metadata", {}),
                "result_payload": record.get("result_payload"),
                "started_at": record["started_at"],
                "finished_at": record.get("finished_at"),
                "revision_id": record.get("revision_id"),
                "parent_run_id": record.get("parent_run_id"),
                "rerun_reason": record.get("rerun_reason"),
                "starting_stage": record.get("starting_stage"),
            },
        )

    def claim_revision_run(
        self,
        record: dict[str, Any],
    ) -> tuple[dict[str, Any], bool]:
        """Claim the permanent single attempt; retries require a new revision."""

        result = self._rpc("claim_case_revision_run", {"p_run": record})
        if result is None:
            # Recording test doubles return no RPC payload.
            return dict(record), True
        payload = result[0] if isinstance(result, list) else result
        persisted = dict(payload.get("run") or {})
        if "id" in persisted and "run_id" not in persisted:
            persisted["run_id"] = persisted.pop("id")
        return persisted, bool(payload.get("claimed"))

    def create_case_revision(self, record: dict[str, Any]) -> None:
        self._insert(
            "case_revisions",
            {
                "id": record["revision_id"],
                "case_id": record["case_id"],
                "revision_number": record["revision_number"],
                "parent_revision_id": record.get("parent_revision_id"),
                "source": record["source"],
                "status": record.get("status", "confirmed"),
                "created_by": record["created_by"],
                "created_at": record["created_at"],
                "confirmed_at": record.get("confirmed_at"),
            },
        )

    def append_confirmed_revision(
        self,
        *,
        revision: dict[str, Any],
        facts: dict[str, Any],
        evidence_map: dict[str, list[str]],
        deltas: list[dict[str, Any]],
        created_at: str,
        candidate_intake_id: str | None = None,
    ) -> None:
        if not deltas:
            raise ValueError("A revision requires at least one fact delta.")
        changes = [FactChange.model_validate(delta) for delta in deltas]
        self._rpc(
            "append_confirmed_case_revision",
            {
                "p_revision": revision,
                "p_facts": facts,
                "p_evidence_map": evidence_map,
                "p_deltas": [
                    change.model_dump(mode="json") for change in changes
                ],
                "p_created_at": created_at,
                "p_candidate_intake_id": candidate_intake_id,
            },
        )

    def revision_for_case(self, case_id: str, revision_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "case_revisions",
            filters={"case_id": f"eq.{case_id}", "id": f"eq.{revision_id}"},
            limit=1,
        )
        if not rows:
            return None
        record = dict(rows[0])
        record["revision_id"] = record.pop("id")
        return record

    def revisions_for_case(self, case_id: str) -> list[dict[str, Any]]:
        rows = self._select(
            "case_revisions",
            filters={"case_id": f"eq.{case_id}"},
            order="revision_number.desc",
        )
        records = []
        for row in rows:
            record = dict(row)
            record["revision_id"] = record.pop("id")
            records.append(record)
        return records

    def save_fact_snapshot(self, record: dict[str, Any]) -> None:
        self._insert(
            "case_fact_snapshots",
            {
                "revision_id": record["revision_id"],
                "case_id": record["case_id"],
                "facts_payload": record["facts"],
                "evidence_map": record.get("evidence_map", {}),
                "created_at": record["created_at"],
            },
        )

    def fact_snapshot(self, case_id: str, revision_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "case_fact_snapshots",
            filters={
                "case_id": f"eq.{case_id}",
                "revision_id": f"eq.{revision_id}",
            },
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "revision_id": row["revision_id"],
            "case_id": row["case_id"],
            "facts": row.get("facts_payload") or {},
            "evidence_map": row.get("evidence_map") or {},
            "created_at": row["created_at"],
        }

    def save_fact_deltas(
        self,
        case_id: str,
        revision_id: str,
        deltas: list[dict[str, Any]],
        *,
        created_at: str,
    ) -> None:
        if not deltas:
            raise ValueError("A revision requires at least one fact delta.")
        changes = [FactChange.model_validate(delta) for delta in deltas]
        self._insert(
            "case_fact_deltas",
            [
                {
                    "case_id": case_id,
                    "revision_id": revision_id,
                    "ordinal": ordinal,
                    "change_type": change.change_type,
                    "field_name": change.field,
                    "before_payload": change.before,
                    "after_payload": change.after,
                    "unit": change.unit,
                    "source_refs": change.source_refs,
                    "created_at": created_at,
                }
                for ordinal, change in enumerate(changes, start=1)
            ],
        )

    def fact_deltas(self, case_id: str, revision_id: str) -> list[dict[str, Any]]:
        rows = self._select(
            "case_fact_deltas",
            filters={
                "case_id": f"eq.{case_id}",
                "revision_id": f"eq.{revision_id}",
            },
            order="ordinal.asc",
        )
        return [
            {
                "change_type": row["change_type"],
                "field": row["field_name"],
                "before": row.get("before_payload"),
                "after": row.get("after_payload"),
                "unit": row["unit"],
                "source_refs": row.get("source_refs") or [],
            }
            for row in rows
        ]

    def healthcheck(self) -> dict[str, Any]:
        self._select("cases", limit=1)
        return {
            "ready": True,
            "backend": "supabase",
            "schema_version": None,
        }

    def save_agent_artifact(self, record: dict[str, Any]) -> None:
        self._insert(
            "agent_artifacts",
            {
                "artifact_id": record["artifact_id"],
                "case_id": record["case_id"],
                "revision_id": record["revision_id"],
                "run_id": record.get("run_id"),
                "kind": record["kind"],
                "produced_by": record["produced_by"],
                "version": record["version"],
                "supersedes_artifact_id": record.get("supersedes_artifact_id"),
                "evidence_refs": record.get("evidence_refs", []),
                "artifact_payload": record["artifact_payload"],
                "created_at": record["created_at"],
            },
        )

    def artifacts_for_revision(self, case_id: str, revision_id: str) -> list[dict[str, Any]]:
        return self._select(
            "agent_artifacts",
            filters={
                "case_id": f"eq.{case_id}",
                "revision_id": f"eq.{revision_id}",
            },
            order="version.asc,artifact_id.asc",
        )

    def save_decision_report(self, record: dict[str, Any]) -> None:
        self._insert(
            "decision_reports",
            {
                "report_id": record["report_id"],
                "case_id": record["case_id"],
                "revision_id": record["revision_id"],
                "run_id": record.get("run_id"),
                "decision_version": record["decision_version"],
                "report_payload": record["report_payload"],
                "created_at": record["created_at"],
            },
        )

    def decision_reports_for_case(self, case_id: str) -> list[dict[str, Any]]:
        return self._select(
            "decision_reports",
            filters={"case_id": f"eq.{case_id}"},
            order="decision_version.desc",
        )

    def decision_report_by_version(
        self, case_id: str, decision_version: int
    ) -> dict[str, Any] | None:
        rows = self._select(
            "decision_reports",
            filters={
                "case_id": f"eq.{case_id}",
                "decision_version": f"eq.{decision_version}",
            },
            limit=1,
        )
        return rows[0] if rows else None

    def create_revision_conversation(self, record: dict[str, Any]) -> None:
        self._insert(
            "revision_conversations",
            {
                "id": record["conversation_id"],
                "case_id": record["case_id"],
                "parent_revision_id": record["parent_revision_id"],
                "run_id": record.get("run_id"),
                "status": record["status"],
                "interpretation_payload": record.get("interpretation", {}),
                "confirmed_revision_id": record.get("confirmed_revision_id"),
                "created_by": record["created_by"],
                "created_at": record["created_at"],
                "updated_at": record["updated_at"],
            },
        )

    def update_revision_conversation(
        self,
        conversation_id: str,
        *,
        status: str,
        interpretation: dict[str, Any],
        updated_at: str,
        confirmed_revision_id: str | None = None,
    ) -> None:
        payload = {
            "status": status,
            "interpretation_payload": interpretation,
            "updated_at": updated_at,
        }
        if confirmed_revision_id is not None:
            payload["confirmed_revision_id"] = confirmed_revision_id
        self._patch(
            "revision_conversations",
            {"id": f"eq.{conversation_id}"},
            payload,
        )

    def append_revision_conversation_message(
        self, record: dict[str, Any]
    ) -> None:
        self._insert(
            "revision_conversation_messages",
            {
                "conversation_id": record["conversation_id"],
                "role": record["role"],
                "content": record["content"],
                "message_payload": record.get("payload", {}),
                "created_at": record["created_at"],
            },
        )

    def revision_conversation(
        self, case_id: str, conversation_id: str
    ) -> dict[str, Any] | None:
        rows = self._select(
            "revision_conversations",
            filters={
                "case_id": f"eq.{case_id}",
                "id": f"eq.{conversation_id}",
            },
            limit=1,
        )
        if not rows:
            return None
        record = rows[0]
        record["conversation_id"] = record.pop("id")
        record["interpretation"] = record.pop("interpretation_payload", {})
        messages = self._select(
            "revision_conversation_messages",
            filters={"conversation_id": f"eq.{conversation_id}"},
            order="id.asc",
        )
        record["messages"] = [
            {
                "role": item["role"],
                "content": item["content"],
                "payload": item.get("message_payload", {}),
                "created_at": item["created_at"],
            }
            for item in messages
        ]
        return record

    def latest_open_revision_conversation(
        self, case_id: str
    ) -> dict[str, Any] | None:
        rows = self._select(
            "revision_conversations",
            filters={
                "case_id": f"eq.{case_id}",
                "status": "neq.confirmed",
            },
            order="updated_at.desc",
            limit=1,
        )
        if not rows:
            return None
        return self.revision_conversation(case_id, rows[0]["id"])

    def finish_run(self, run_id: str, record: dict[str, Any]) -> None:
        self._patch(
            "workflow_runs",
            {"id": f"eq.{run_id}"},
            {
                "run_status": record["run_status"],
                "provider": record.get("provider"),
                "model_route": record.get("model_route"),
                "reasoning_tier": record.get("reasoning_tier"),
                "estimated_complexity": record.get("estimated_complexity"),
                "estimated_risk_level": record.get("estimated_risk_level"),
                "route_metadata": record.get("route_metadata", {}),
                "result_payload": record.get("result_payload"),
                "finished_at": record.get("finished_at"),
            },
        )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        rows = self._select("workflow_runs", filters={"id": f"eq.{run_id}"}, limit=1)
        if not rows:
            return None
        row = rows[0]
        row["run_id"] = row.pop("id")
        return row

    def update_run_result(
        self,
        run_id: str,
        *,
        run_status: str,
        result_payload: dict[str, Any],
        finished_at: str,
    ) -> None:
        self._patch(
            "workflow_runs",
            {"id": f"eq.{run_id}"},
            {
                "run_status": run_status,
                "result_payload": result_payload,
                "finished_at": finished_at,
            },
        )

    def runs_for_case(self, case_id: str) -> list[dict[str, Any]]:
        rows = self._select(
            "workflow_runs",
            filters={"case_id": f"eq.{case_id}"},
            order="started_at.desc",
        )
        for row in rows:
            row["run_id"] = row.pop("id")
        return rows

    def latest_run_for_case(self, case_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "workflow_runs",
            filters={"case_id": f"eq.{case_id}"},
            order="started_at.desc",
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        row["run_id"] = row.pop("id")
        return row

    def delete_case_with_dependents(
        self,
        case_id: str,
        *,
        deletion_audit: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Use the database-side transaction so object and relational cleanup agree."""
        if self.get_case(case_id) is None:
            return None
        try:
            result = self.client.request(
                "POST",
                "/rest/v1/rpc/delete_case_with_dependents",
                payload={
                    "p_case_id": case_id,
                    "p_audit_event": self._masked_audit_event(deletion_audit),
                },
            )
        except SupabaseRequestError as error:
            if "CASE_DELETE_RUNNING" in str(error):
                raise CaseDeletionBlocked("Workflow is still running.") from error
            raise
        return result or {"case_id": case_id, "run_ids": [], "document_paths": []}

    def save_events(self, run_id: str, events: list[dict[str, Any]]) -> None:
        self._delete("workflow_events", {"run_id": f"eq.{run_id}"})
        self._insert(
            "workflow_events",
            [
                {
                    "run_id": run_id,
                    "trace_id": item["trace_id"],
                    "stage": item["stage"],
                    "event_type": item["event_type"],
                    "status": item["status"],
                    "summary": item["summary"],
                    "sequence_no": item.get("sequence_no", 0),
                    "payload": item,
                    "created_at": item["timestamp"],
                }
                for item in events
            ],
        )

    def append_event(self, run_id: str, item: dict[str, Any]) -> None:
        self._insert(
            "workflow_events",
            {
                "run_id": run_id,
                "trace_id": item["trace_id"],
                "stage": item["stage"],
                "event_type": item["event_type"],
                "status": item["status"],
                "summary": item["summary"],
                "sequence_no": item.get("sequence_no", 0),
                "payload": item,
                "created_at": item["timestamp"],
            },
        )

    def events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._select(
            "workflow_events",
            filters={"run_id": f"eq.{run_id}"},
            order="sequence_no.asc",
        )
        return [row["payload"] for row in rows]

    def save_api_calls(self, run_id: str, calls: list[dict[str, Any]]) -> None:
        self._delete("api_calls", {"run_id": f"eq.{run_id}"})
        self._insert(
            "api_calls",
            [
                {
                    "id": call["call_id"],
                    "run_id": run_id,
                    "trace_id": call["trace_id"],
                    "call_payload": call,
                    "created_at": call["timestamp"],
                }
                for call in calls
            ],
        )

    def api_calls_for_run(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._select(
            "api_calls",
            filters={"run_id": f"eq.{run_id}"},
            order="created_at.asc",
        )
        return [row["call_payload"] for row in rows]

    def save_outputs(self, run_id: str, payload: dict[str, Any], created_at: str) -> None:
        self._delete("agent_outputs", {"run_id": f"eq.{run_id}"})
        self._insert(
            "agent_outputs",
            [
                {
                    "run_id": run_id,
                    "agent_name": agent["agent_name"],
                    "output_payload": agent,
                    "openai_used": True,
                    "created_at": created_at,
                }
                for agent in payload.get("zone_agent_workflow", {}).get("agents", [])
            ],
        )
        decision = payload.get("zone_decision_dashboard", {}).get("decision_card")
        if decision:
            self._delete("decision_cards", {"run_id": f"eq.{run_id}"})
            self._insert(
                "decision_cards",
                {
                    "run_id": run_id,
                    "recommended_decision": decision["recommended_decision"],
                    "confidence": decision["confidence"],
                    "decision_payload": decision,
                    "created_at": created_at,
                },
            )

    def save_approval_action(self, record: dict[str, Any]) -> None:
        self._insert(
            "approval_actions",
            {
                "run_id": record["run_id"],
                "action": record["action"],
                "note": record.get("note"),
                "acted_by": record["acted_by"],
                "acted_at": record["acted_at"],
                "decision_version": record.get("decision_version"),
            },
        )

    def approval_actions_for_run(self, run_id: str) -> list[dict[str, Any]]:
        return self._select(
            "approval_actions",
            filters={"run_id": f"eq.{run_id}"},
            order="id.asc",
        )

    def active_governance_rule_set(self) -> dict[str, Any] | None:
        rows = self._select(
            "governance_rule_sets",
            filters={"status": "eq.active"},
            order="version.desc",
            limit=1,
        )
        return rows[0] if rows else None

    def governance_rule_set_versions(self) -> list[dict[str, Any]]:
        return self._select("governance_rule_sets", order="version.desc")

    def publish_governance_rule_set(
        self,
        record: dict[str, Any],
        *,
        base_version: int | None,
        audit_event: dict[str, Any] | None = None,
    ) -> None:
        safe_audit = self._masked_audit_event(audit_event) if audit_event else None
        try:
            self.client.request(
                "POST",
                "/rest/v1/rpc/publish_governance_rule_set",
                payload={
                    "p_record": {**record, "status": "active"},
                    "p_base_version": base_version,
                    "p_audit_event": safe_audit,
                },
            )
        except SupabaseRequestError as error:
            if "GOVERNANCE_VERSION_CONFLICT" in str(error):
                raise GovernanceVersionConflict(str(error)) from error
            raise

    @staticmethod
    def _masked_audit_event(record: dict[str, Any]) -> dict[str, Any]:
        metadata, summary = mask_sensitive_payload(record.get("metadata", {}))
        masked_fields = list(dict.fromkeys([
            *record.get("masked_fields", []),
            *summary.get("masked_fields", []),
        ]))
        return {
            **record,
            "summary": sanitize_display_text(str(record.get("summary", ""))),
            "metadata": metadata,
            "masked_fields": masked_fields,
        }

    def append_audit_event(self, record: dict[str, Any]) -> None:
        self._insert("audit_events", self._masked_audit_event(record))

    def get_audit_event(self, audit_event_id: str) -> dict[str, Any] | None:
        rows = self._select(
            "audit_events",
            filters={"audit_event_id": f"eq.{audit_event_id}"},
            limit=1,
        )
        return rows[0] if rows else None

    def list_audit_events(
        self,
        *,
        actor: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        case_id: str | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        filters = {
            column: f"eq.{value}"
            for column, value in (
                ("actor_id", actor), ("action", action), ("resource_type", resource_type),
                ("case_id", case_id), ("run_id", run_id), ("trace_id", trace_id),
            )
            if value
        }
        if date_from:
            filters["occurred_at"] = f"gte.{date_from}"
        if date_to:
            filters["and"] = f"(occurred_at.lte.{date_to})"
        rows = self._select("audit_events", filters=filters, order="occurred_at.desc")
        start = max(page - 1, 0) * page_size
        return {
            "items": rows[start:start + page_size],
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        }
