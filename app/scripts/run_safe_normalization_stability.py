"""Generate a repeatable SafeBusinessContext normalization stability report.

This runner is deliberately a validation tool: scenario names and expectations
live here, while production routing reads only SafeBusinessContext facts and
shared taxonomy rules.  It sends no raw document, token mapping, or API call.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
CORE_ROOT = APP_ROOT / "backend" / "core"
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

from opc_mis.contracts import IntakeDraftPayload, NormalizationModelOutput, SafeIntakePayload
from opc_mis.intake_normalization import _canonicalize_candidate
from opc_mis.security_review import build_safe_business_context


SCENARIOS = (
    {
        "name": "Dược An Khang",
        "safe_clause": "Service renewal requested for the next period.",
        "expected": ("contract_continuation_review", "decide_continue_or_renegotiate"),
    },
    {
        "name": "Mekong",
        "safe_clause": "New opportunity requires a quotation review.",
        "expected": ("opportunity_acceptance_review", "decide_go_to_contracting"),
    },
    {
        "name": "Hải Đăng",
        "safe_clause": "Trade finance pre-check requested before external outreach.",
        "expected": ("partner_precheck_review", "decide_external_precheck_or_hold"),
    },
    {
        "name": "Synthetic external regression",
        "safe_clause": "New contract assessment is needed.",
        "expected": ("opportunity_acceptance_review", "decide_go_to_contracting"),
    },
)


def _payload(safe_clause: str, evidence_id: str) -> SafeIntakePayload:
    block = {
        "evidence_id": evidence_id,
        "document_id": f"DOC-{evidence_id}",
        "filename": "excluded-from-external-payload.txt",
        "source_location": {"line_start": 1, "line_end": 1},
        "safe_content": safe_clause,
    }
    provisional = SafeIntakePayload.model_validate({
        "safe_payload_version": "safe-intake-v2",
        "redaction_version_id": f"RED-{evidence_id}",
        "case_reference": "TOK-DAT-STABILITY",
        "safe_evidence_blocks": [block],
    })
    return provisional.model_copy(update={
        "safe_business_context": build_safe_business_context(
            provisional.safe_evidence_blocks,
            policy_source={"policy_sha256": "policy-stability-test"},
        ),
        "evidence_references": [evidence_id],
        "policy_source": {"policy_sha256": "policy-stability-test"},
    })


def _candidate(iteration: int, evidence_id: str) -> NormalizationModelOutput:
    """Vary a model candidate to prove canonical result is not model-dependent."""
    return NormalizationModelOutput(
        normalized_intake=IntakeDraftPayload(
            request_type="partner_precheck_review" if iteration % 2 else None,
            requested_action="decide_external_precheck_or_hold" if iteration % 3 else None,
            customer_name="TOK-ORG-UNVERIFIED",
            opportunity_description="A safe business scope clause.",
        ),
        evidence_map={
            "request_type": [evidence_id],
            "requested_action": [evidence_id],
            "opportunity_description": [evidence_id],
            "customer_name": ["EVD-INVALID"],
        },
    )


def run(iterations: int) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    for scenario in SCENARIOS:
        evidence_id = "EVD-STABILITY-001"
        payload = _payload(str(scenario["safe_clause"]), evidence_id)
        actual: list[dict[str, Any]] = []
        for index in range(iterations):
            draft, evidence_map, fallbacks, events = _canonicalize_candidate(
                payload,
                _candidate(index, evidence_id),
            )
            actual.append({
                "request_type": draft.request_type,
                "requested_action": draft.requested_action,
                "request_evidence": evidence_map.get("request_type", []),
                "customer_removed_without_valid_evidence": draft.customer_name is None,
                "fallback_count": len(fallbacks),
                "canonicalization_event_count": len(events),
            })
        expected_type, expected_action = scenario["expected"]
        expected = {
            "request_type": expected_type,
            "requested_action": expected_action,
            "request_evidence": [evidence_id],
            "customer_removed_without_valid_evidence": True,
        }
        passed = all(
            all(item.get(key) == value for key, value in expected.items())
            for item in actual
        )
        cases.append({
            "name": scenario["name"],
            "iterations": iterations,
            "expected": expected,
            "actual": actual,
            "passed": passed,
        })
    return {
        "report_version": "safe-normalization-stability-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "boundary": "SafeBusinessContext only; no raw documents, safe block content, or token mapping included.",
        "overall_passed": all(case["passed"] for case in cases),
        "cases": cases,
    }


def markdown(report: dict[str, Any]) -> str:
    rows = [
        "# Safe normalization stability report",
        "",
        f"Overall: **{'PASS' if report['overall_passed'] else 'FAIL'}**",
        "",
        "| Scenario | Iterations | Expected route | Actual stable | Result |",
        "| --- | ---: | --- | --- | --- |",
    ]
    for case in report["cases"]:
        expected = case["expected"]
        actual_routes = {
            f"{item['request_type']} / {item['requested_action']}" for item in case["actual"]
        }
        rows.append(
            f"| {case['name']} | {case['iterations']} | {expected['request_type']} / {expected['requested_action']} | "
            f"{', '.join(sorted(actual_routes))} | {'PASS' if case['passed'] else 'FAIL'} |"
        )
    rows.extend([
        "",
        "The runner validates only safe context and candidate canonicalization. It does not load fixture folders or call an external model.",
    ])
    return "\n".join(rows) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--output-dir", type=Path, default=Path("tmp"))
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be at least 1")
    report = run(args.iterations)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "safe_normalization_stability_report.json"
    md_path = args.output_dir / "safe_normalization_stability_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(json_path)
    print(md_path)
    return 0 if report["overall_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
