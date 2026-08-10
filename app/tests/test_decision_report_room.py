from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ROOM_JS = ROOT / "frontend" / "rooms" / "decision-report-room.js"
ROOM_CSS = ROOT / "frontend" / "styles" / "rooms" / "decision-report-room.css"
WORKSPACE_HTML = ROOT / "frontend" / "founder_decision_workspace.html"
OVERVIEW_JS = ROOT / "frontend" / "rooms" / "overview-room.js"


def _report() -> dict:
    return {
        "report_id": "CASE-001:decision-report:v2",
        "case_id": "CASE-001",
        "revision_id": "REV-002",
        "decision_version": 2,
        "recommendation": "accept_with_conditions",
        "executive_rationale": (
            "Phương án có thể thực hiện nếu xác nhận đủ nguồn vốn trước khi ký."
        ),
        "sections": [
            {
                "section_id": "financial_viability",
                "title": "Khả năng tài chính",
                "claims": [
                    {
                        "claim_id": "financial-gap",
                        "lead": "Dòng tiền cần được khóa trước khi ký.",
                        "text": "Nhu cầu vốn cực đại dự kiến là 1,718 tỷ đồng.",
                        "citation_ids": ["CIT-FINANCE-V2"],
                    }
                ],
            },
            {
                "section_id": "risk_and_execution",
                "title": "Rủi ro và khả năng thực thi",
                "claims": [
                    {
                        "claim_id": "risk-level",
                        "lead": "Rủi ro thực thi đang ở ngưỡng nghiêm trọng.",
                        "text": "Mức rủi ro tổng hợp được đánh giá là nghiêm trọng.",
                        "citation_ids": ["CIT-RISK-V2"],
                    }
                ],
            },
        ],
        "decisive_reasons": ["Dòng tiền có khoảng thiếu hụt."],
        "required_conditions": ["Xác nhận nguồn bù đắp trước khi thực hiện."],
        "confidence": "medium",
        "confidence_score": 70,
        "confidence_basis": (
            "Mức chắc chắn của khuyến nghị 70%: bao phủ bằng chứng 50%; "
            "Finance lineage 15/15; Risk lineage 15/15; nhất quán liên-agent 10/10."
        ),
        "confidence_factors": [
            {
                "code": "evidence_coverage",
                "label": "Bao phủ bằng chứng trọng yếu",
                "points": 30,
                "max_points": 60,
                "rationale": "Evidence Gate xác nhận mức bao phủ 50%.",
                "citation_ids": ["CIT-FINANCE-V2"],
            },
            {
                "code": "finance_lineage",
                "label": "Truy vết Finance Assessment",
                "points": 15,
                "max_points": 15,
                "rationale": "Finance Assessment có nguồn truy vết.",
                "citation_ids": ["CIT-FINANCE-V2"],
            },
            {
                "code": "risk_lineage",
                "label": "Truy vết Risk Assessment",
                "points": 15,
                "max_points": 15,
                "rationale": "Risk Assessment có nguồn truy vết.",
                "citation_ids": ["CIT-RISK-V2"],
            },
            {
                "code": "cross_agent_consistency",
                "label": "Nhất quán giữa các assessment",
                "points": 10,
                "max_points": 10,
                "rationale": "Không có xung đột chưa xử lý giữa Finance và Risk.",
                "citation_ids": ["CIT-FINANCE-V2", "CIT-RISK-V2"],
            },
        ],
        "citations": [
            {
                "citation_id": "CIT-FINANCE-V2",
                "source_type": "agent_artifact",
                "source_id": "INTAKE-8FAD0647:finance:v2",
                "display_label": "Finance Assessment v2",
                "lineage": [
                    {
                        "source_type": "calculation",
                        "source_id": "project_cashflow",
                        "display_label": "Project Cashflow Calculator",
                    },
                    {
                        "source_type": "team_pack",
                        "source_id": "09_CASHFLOW",
                        "display_label": "Team Pack · 09_CASHFLOW",
                    },
                    {
                        "source_type": "submitted_evidence",
                        "source_id": "EVD-FIN-001",
                        "display_label": "Hồ sơ doanh nghiệp đã xác nhận",
                    },
                    {
                        "source_type": "submitted_evidence",
                        "source_id": "EVD-FIN-002",
                        "display_label": "Hồ sơ doanh nghiệp đã xác nhận",
                    },
                    {
                        "source_type": "submitted_evidence",
                        "source_id": "EVD-FIN-003",
                        "display_label": "Hồ sơ doanh nghiệp đã xác nhận",
                    },
                    {
                        "source_type": "team_pack",
                        "source_id": "06_ORDERS:ORD-001",
                        "display_label": "Team Pack · 06_ORDERS",
                    },
                    {
                        "source_type": "team_pack",
                        "source_id": "06_ORDERS:ORD-002",
                        "display_label": "Team Pack · 06_ORDERS",
                    },
                ],
            },
            {
                "citation_id": "CIT-RISK-V2",
                "source_type": "agent_artifact",
                "source_id": "INTAKE-8FAD0647:risk:v2",
                "display_label": "Risk Assessment v2",
                "lineage": [
                    {
                        "source_type": "risk_rule",
                        "source_id": "RR-005",
                        "display_label": "Quy tắc rủi ro RR-005",
                    }
                ],
            },
        ],
        "decision_brief": {
            "funding_need": 1_718_000_000,
            "currency": "VND",
            "risk_level": "critical",
            "evidence_coverage": 1,
            "partner_product": "SME working capital line",
            "partner_name": "VietinBank",
            "protective_condition": "Xác nhận nguồn bù đắp trước khi thực hiện.",
        },
        "change_summary": [
            {
                "change_type": "payment_change",
                "field": "payment_terms",
                "before": "Net 30",
                "after": "Net 60",
                "unit": "text",
                "citation_ids": ["CIT-FINANCE-V2"],
            }
        ],
        "dashboard_view": {
            "layout_version": "adaptive-v1",
            "schedule_coverage": {
                "scheduled_revenue": 3_100_000_000,
                "contract_value": 4_200_000_000,
                "coverage_ratio": 3_100_000_000 / 4_200_000_000,
                "unscheduled_contract_value": 1_100_000_000,
                "citation_ids": ["CIT-FINANCE-V2"],
            },
            "metrics": [
                {"code": "funding_need", "label": "Nhu cầu vốn cực đại", "value": 1_718_000_000, "unit": "VND", "tone": "critical", "citation_ids": ["CIT-FINANCE-V2"]},
                {"code": "lowest_cash_period", "label": "Kỳ áp lực nhất", "value": "2026-08", "tone": "caution", "citation_ids": ["CIT-FINANCE-V2"]},
                {"code": "risk_level", "label": "Mức rủi ro", "value": "critical", "tone": "critical", "citation_ids": ["CIT-RISK-V2"]},
                {"code": "evidence_coverage", "label": "Bao phủ bằng chứng", "value": 1, "unit": "ratio", "tone": "positive", "citation_ids": ["CIT-FINANCE-V2"]},
            ],
            "primary_visual": {
                "type": "cashflow_timeline",
                "title": "Áp lực vốn tập trung tại kỳ dòng tiền thấp nhất",
                "takeaway": "Khoảng thiếu hụt vốn cực đại là 1,718 tỷ đồng tại 2026-08.",
                "points": [
                    {"period": "2026-06", "closing_cash": 420_000_000, "reserve_gap": 0, "expected_cash_in": 428_000_000, "expected_cash_out": 610_000_000, "reserve_minimum": 550_000_000},
                    {"period": "2026-07", "closing_cash": -610_000_000, "reserve_gap": 910_000_000, "expected_cash_in": 390_000_000, "expected_cash_out": 1_030_000_000, "reserve_minimum": 550_000_000},
                    {"period": "2026-08", "closing_cash": -1_418_000_000, "reserve_gap": 1_718_000_000, "expected_cash_in": 260_000_000, "expected_cash_out": 720_000_000, "reserve_minimum": 550_000_000},
                    {"period": "2026-09", "closing_cash": 180_000_000, "reserve_gap": 120_000_000, "expected_cash_in": 1_600_000_000, "expected_cash_out": 880_000_000, "reserve_minimum": 550_000_000},
                ],
                "citation_ids": ["CIT-FINANCE-V2"],
            },
            "drivers": [
                {"code": "finance", "label": "Thanh khoản", "finding": "Thiếu hụt vốn cực đại 1,718 tỷ đồng.", "impact": "Cần khóa nguồn vốn trước khi thực hiện.", "tone": "critical", "citation_ids": ["CIT-FINANCE-V2"]},
                {"code": "risk", "label": "Rủi ro thực thi", "finding": "Mức rủi ro tổng hợp: nghiêm trọng.", "impact": "Không phê duyệt vô điều kiện.", "tone": "critical", "citation_ids": ["CIT-RISK-V2"]},
                {"code": "partner", "label": "Phương án vốn", "finding": "SME working capital line của VietinBank.", "impact": "Có phương án để tiếp tục xem xét.", "tone": "positive", "citation_ids": ["CIT-FINANCE-V2"]},
            ],
        },
    }


def _render(
    *,
    provisional_finance: bool = False,
    partner_product: str | None = "SME working capital line",
    missing_schedule_amounts: bool = False,
    missing_schedule_ratio: bool = False,
    missing_rr006_values: bool = False,
    markdown_wrapped: bool = False,
) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required")
    script = r"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const report = JSON.parse(process.argv[2]);
const provisionalFinance = process.argv[3] === "provisional-finance";
const missingScheduleAmounts = process.argv[4] === "missing-schedule-amounts";
const missingScheduleRatio = process.argv[5] === "missing-schedule-ratio";
const missingRR006Values = process.argv[6] === "missing-rr006-values";
if (missingScheduleAmounts) {
  report.dashboard_view.schedule_coverage.scheduled_revenue = null;
  report.dashboard_view.schedule_coverage.contract_value = null;
}
if (missingScheduleRatio) {
  report.dashboard_view.schedule_coverage.coverage_ratio = null;
}
const ruleOwners = {
  "RR-001": "Risk & Compliance Agent",
  "RR-002": "Data & Finance Agent",
  "RR-003": "Data & Finance Agent",
  "RR-004": "Risk & Compliance Agent",
  "RR-005": "Data & Finance Agent",
  "RR-006": "Decision & Partner Agent",
  "RR-007": "Risk & Compliance Agent"
};
const rules = Object.entries(ruleOwners).map(([ruleId, owner], index) => ({
  rule_id: ruleId,
  risk_type: `Rule ${ruleId}`,
  owner_agent: owner,
  trigger_condition: "verified threshold",
  severity: index === 4 ? "High" : "Medium",
  required_action: "Review evidence",
  status: index === 4 ? "hit" : "passed",
  raw_value: ruleId === "RR-005" ? 420000000 : ruleId === "RR-006" ? 0.7 : 0.9,
  threshold: ruleId === "RR-005" ? 300000000 : ruleId === "RR-006" ? 0.65 : null,
  score: ruleId === "RR-005" ? 2 : ruleId === "RR-006" ? 3 : 4,
  weight: [0.20, 0.15, 0.10, 0.10, 0.20, 0.15, 0.10][index],
  weighted_points: [16, 12, 8, 8, 8, 9, 8][index],
  rationale: `${ruleId} được tính từ dữ liệu đã kiểm chứng.`,
  citation_ids: index === 0 || index === 3 || index === 6 ? ["CIT-RISK-V2"] : ["CIT-FINANCE-V2"],
  hard_gate_triggered: index === 4
}));
if (missingRR006Values) {
  const rr006 = rules.find((rule) => rule.rule_id === "RR-006");
  rr006.raw_value = null;
  rr006.threshold = null;
  rr006.score = null;
  rr006.weighted_points = null;
}
report.policy_evaluation = {
  model_version: "seven-rule-v1",
  score_status: "complete",
  weighted_score: 72,
  assessed_weight: 1,
  recommendation: "accept_with_conditions",
  disposition: "pending_founder_approval",
  founder_approval_required: true,
  hard_gate_rule_ids: ["RR-005"],
  missing_rule_ids: [],
  rationale: "Tổng điểm 72/100; RR-005 yêu cầu Founder phê duyệt.",
  rule_evaluations: rules,
  option_evaluations: [
    { option: "accept", eligible: false, selected: false, supporting_rule_ids: [], blocker_rule_ids: ["RR-005"], trade_off: "Chưa phù hợp để chấp nhận vô điều kiện." },
    { option: "accept_with_conditions", eligible: true, selected: true, supporting_rule_ids: ["RR-002", "RR-006"], blocker_rule_ids: [], trade_off: "Giữ cơ hội với điều kiện kiểm soát." },
    { option: "need_more_data", eligible: false, selected: false, supporting_rule_ids: [], blocker_rule_ids: [], trade_off: "Bằng chứng hiện đã đủ để chấm." },
    { option: "reject_or_no_recommendation", eligible: false, selected: false, supporting_rule_ids: [], blocker_rule_ids: [], trade_off: "Rủi ro chưa tới ngưỡng từ chối." }
  ]
};
report.dashboard_view.policy_evaluation = report.policy_evaluation;
report.dashboard_view.partner_candidates = [{
  product_id: "BP-001", bank: "VietinBank", product_name: "SME working capital line",
  minimum_amount: 300000000, annual_rate_or_fee: 0.09, processing_fee_rate: 0.01,
  collateral_ratio: 0.2, collateral_cash_required: 343600000,
  automation_level: "Human approval", selected_for_review: true,
  citation_ids: ["CIT-FINANCE-V2"]
}];
const comparison = {
  previous_version: 1,
  current_version: 2,
  recommendation_changed: false,
  previous_recommendation: "accept_with_conditions",
  current_recommendation: "accept_with_conditions",
  explanation: "Quyết định giữ nguyên sau khi đánh giá lại payment_terms.",
  stability_reason: "Nhu cầu vốn tăng nhưng chưa làm đổi ngưỡng khuyến nghị.",
  metric_changes: [{ metric: "funding_need", before: 1426000000, after: 1718000000, direction: "increased" }]
};
const artifacts = {
  finance_assessment: {
    artifact_id: "INTAKE-8FAD0647:finance:v2",
    kind: "finance_assessment",
    summary: "Đánh giá dòng tiền xác định bằng Project Cashflow Calculator: đỉnh thiếu hụt vốn là 1.718.000.000 VND tại 2026-08.",
    calculation: {
      peak_funding_gap: 1718000000,
      lowest_cash_period: "2026-08",
      periods: [
        { period: "2026-07", contract_inflow: 0, project_outflow: 0, closing_cash: -610000000, reserve_gap: 910000000 },
        { period: "2026-08", contract_inflow: 1600000000, project_outflow: 1216000000, closing_cash: -1418000000, reserve_gap: 1718000000 }
      ]
    },
    payload: {
      finance_metrics: { gross_margin: 0.24, contract_value: 4200000000 },
      limitations: [{ code: "PARTIAL_CONTRACT_SCHEDULE", coverage_ratio: 0.74, unscheduled_contract_value: 1100000000 }]
    }
  },
  risk_assessment: {
    artifact_id: "INTAKE-8FAD0647:risk:v2",
    kind: "risk_assessment",
    summary: "Đánh giá rủi ro xác định mức nghiêm trọng và giữ riêng cảnh báo toàn công ty.",
    payload: {
      risk_level: "critical",
      case_risk_level: "critical",
      company_context_level: "critical",
      contract_exposure: { penalty_status: "not_evaluable" },
      delivery_capacity: { status: "not_evaluable" },
      human_checkpoints: ["Founder review required for high or critical risk."]
    }
  },
  decision_draft: {
    artifact_id: "INTAKE-8FAD0647:decision:v2",
    kind: "decision_draft",
    recommendation: "accept_with_conditions",
    payload: {
      partner_recommendation: "SME working capital line",
      required_actions: ["Confirm funding coverage for the projected cash gap before execution."],
      decision_policy: report.policy_evaluation
    }
  }
};
if (provisionalFinance) {
  artifacts.finance_assessment.summary = "Kết quả tạm tính: khoản thiếu vốn lớn nhất nằm trong khoảng 705.000.000–710.000.000 VND.";
  artifacts.finance_assessment.calculation = {
    calculation_status: "provisional",
    conclusion_stability: "stable",
    schedule_coverage_ratio: 0.1875,
    unscheduled_contract_value: 585000000,
    peak_funding_gap: 710000000,
    lowest_cash_period: "2026-08",
    scenarios: [
      { scenario_id: "baseline_as_reported", title: "Cách tính 1", peak_funding_gap: 710000000, lowest_cash_period: "2026-08", explanation: "Giữ nguyên số dư Team Pack.", periods: [] },
      { scenario_id: "baseline_plus_known_orders", title: "Cách tính 2", peak_funding_gap: 705000000, lowest_cash_period: "2026-08", explanation: "Cộng phần đơn hàng đã có lịch.", periods: [] }
    ],
    periods: [
      { period: "2026-07", contract_inflow: 0, project_outflow: 0, closing_cash: -130000000, reserve_gap: 680000000 },
      { period: "2026-08", contract_inflow: 135000000, project_outflow: 43000000, closing_cash: -150000000, reserve_gap: 700000000 }
    ]
  };
  artifacts.finance_assessment.payload.finance_metrics = {
    gross_margin: 0.30,
    contract_value: 720000000,
    schedule_coverage_ratio: 0.1875,
    unscheduled_contract_value: 585000000
  };
  artifacts.finance_assessment.payload.assessment_status = "completed";
  artifacts.finance_assessment.payload.cashflow_model_status = "provisional";
  artifacts.finance_assessment.payload.schedule_coverage = {
    scheduled_revenue: 135000000,
    contract_value: 720000000,
    coverage_ratio: 0.1875,
    unscheduled_contract_value: 585000000
  };
  artifacts.finance_assessment.payload.unknowns = [
    { code: "REMAINING_PAYMENT_TIMING_UNKNOWN", message: "ChÆ°a biáº¿t thá»i Ä‘iá»ƒm thu tiá»n cá»§a pháº§n cÃ²n láº¡i." }
  ];
  artifacts.finance_assessment.payload.requested_evidence = [
    { code: "REMAINING_PAYMENT_MILESTONES", label: "L\u1ecbch thanh to\u00e1n cho ph\u1ea7n gi\u00e1 tr\u1ecb h\u1ee3p \u0111\u1ed3ng c\u00f2n l\u1ea1i" }
  ];
  artifacts.finance_assessment.payload.limitations = [
    { code: "PARTIAL_CONTRACT_SCHEDULE", scheduled_revenue: 135000000, contract_value: 720000000, coverage_ratio: 0.1875, unscheduled_contract_value: 585000000 },
    { code: "BASELINE_SCOPE_NOT_SEPARATELY_TAGGED" }
  ];
}
const window = {};
vm.runInNewContext(source, { window, Intl, Number, String, Array, Object });
process.stdout.write(window.OPCMISDecisionReport.render(report, comparison, {
  versions: [
    { decision_version: 3, revision_id: "REV-003", created_at: "2026-07-30T10:00:00+07:00" },
    { decision_version: 2, revision_id: "REV-002", created_at: "2026-07-30T09:00:00+07:00" },
    { decision_version: 1, revision_id: "REV-001", created_at: "2026-07-30T08:00:00+07:00" }
  ],
  selectedVersion: 2,
  artifacts,
  evidenceDocuments: [
    { filename: "02_company_profile.pdf", blocks: [{ evidence_id: "EVD-FIN-001" }, { evidence_id: "EVD-FIN-002" }] },
    { filename: "04_commercial_schedule.xlsx", blocks: [{ evidence_id: "EVD-FIN-003" }] }
  ],
  attachedDocuments: ["02_company_profile.pdf", "04_commercial_schedule.xlsx"]
}));
"""
    report_data = _report()
    report_data["decision_brief"]["partner_product"] = partner_product
    if markdown_wrapped:
        report_data["executive_rationale"] = "**Liên hiệp HTX Xanh** cần rà soát <script>alert(1)</script>."
        report_data["sections"][0]["claims"][0]["lead"] = "**Dòng tiền cần được khóa.**"
    result = subprocess.run(
        [
            node,
            "-e",
            script,
            str(ROOM_JS),
            json.dumps(report_data, ensure_ascii=False),
            "provisional-finance" if provisional_finance else "complete-finance",
            "missing-schedule-amounts" if missing_schedule_amounts else "schedule-amounts-present",
            "missing-schedule-ratio" if missing_schedule_ratio else "schedule-ratio-present",
            "missing-rr006-values" if missing_rr006_values else "rr006-values-present",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_partner_summary_is_hidden_when_no_product_was_selected() -> None:
    html = _render(partner_product=None)

    assert '<section class="decision-report__partner">' not in html


def test_business_report_removes_markdown_markers_but_keeps_html_escaped() -> None:
    html = _render(markdown_wrapped=True)

    assert "**Liên hiệp HTX Xanh**" not in html
    assert "Liên hiệp HTX Xanh" in html
    assert "**Dòng tiền cần được khóa.**" not in html
    assert "Dòng tiền cần được khóa." in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_chart_coverage_does_not_invent_zero_when_amounts_are_missing() -> None:
    html = _render(missing_schedule_amounts=True)

    assert "73,81%" in html
    assert "0 / 0 tỷ VND" not in html


def test_chart_coverage_is_omitted_when_ratio_is_missing() -> None:
    html = _render(missing_schedule_ratio=True)

    assert 'class="decision-report__chart-coverage"' not in html


def test_provisional_finance_artifact_explains_coverage_and_two_calculation_methods() -> None:
    html = _render(provisional_finance=True)

    assert "Kết quả tạm tính" in html
    assert "135.000.000" in html
    assert "720.000.000" in html
    assert "585.000.000" in html
    assert "18,75%" in html
    assert "\u0110\u00e1nh gi\u00e1 ho\u00e0n t\u1ea5t" in html
    assert "M\u00f4 h\u00ecnh c\u00f2n t\u1ea1m t\u00ednh" in html
    assert "B\u1eb1ng ch\u1ee9ng c\u1ea7n b\u1ed5 sung" in html
    assert "L\u1ecbch thanh to\u00e1n cho ph\u1ea7n gi\u00e1 tr\u1ecb h\u1ee3p \u0111\u1ed3ng c\u00f2n l\u1ea1i" in html
    assert "Cách tính 1" in html and "Cách tính 2" in html
    assert "705.000.000" in html and "710.000.000" in html
    assert "Peak funding gap" not in html


def test_report_room_exists_and_uses_existing_trust_palette() -> None:
    assert ROOM_JS.exists()
    assert ROOM_CSS.exists()
    styles = ROOM_CSS.read_text(encoding="utf-8")
    assert "var(--teal)" in styles
    assert "gradient" not in styles.lower()
    workspace = WORKSPACE_HTML.read_text(encoding="utf-8")
    assert "/static/rooms/decision-report-room.js?v=87" in workspace
    assert "/static/styles/rooms/decision-report-room.css?v=87" in workspace
    assert "OPCMISDecisionReport.render" in OVERVIEW_JS.read_text(encoding="utf-8")
    assert "Mức chắc chắn" in ROOM_JS.read_text(encoding="utf-8")


def test_confidence_detail_is_owned_by_rr006_not_standalone_navigation() -> None:
    html = _render()

    detail_nav = re.search(
        r'<nav class="decision-report__detail-nav".*?</nav>', html, re.DOTALL
    )
    assert detail_nav is not None
    assert 'data-decision-detail="confidence"' not in detail_nav.group(0)

    rr006 = re.search(
        r'<article class="is-[^"]+" role="row">.*?'
        r'<strong>RR-006</strong>.*?</article>',
        html,
        re.DOTALL,
    )
    assert rr006 is not None
    assert 'data-decision-detail="confidence"' in rr006.group(0)
    assert "Xem cơ sở chấm điểm" in rr006.group(0)

    rr005 = re.search(
        r'<article class="is-[^"]+" role="row">.*?'
        r'<strong>RR-005</strong>.*?</article>',
        html,
        re.DOTALL,
    )
    assert rr005 is not None
    assert 'data-decision-detail="confidence"' not in rr005.group(0)


def test_confidence_drawer_explains_rr006_threshold_score_and_factors() -> None:
    html = _render()

    assert 'class="decision-report__confidence-summary"' in html
    assert "70%" in html
    assert "Ngưỡng chặn" in html and "65%" in html
    assert "Điểm RR-006" in html and "3/5" in html
    assert "Đóng góp vào tổng điểm" in html and "9.0/15 điểm" in html
    assert "30/60 + 15/15 + 15/15 + 10/10 = 70/100" in html
    assert "RR-006 không chặn khuyến nghị" in html
    assert 'class="decision-report__confidence-impact is-pass"' in html
    assert "Bao phủ bằng chứng trọng yếu" in html
    assert "Nhất quán giữa các assessment" in html


def test_confidence_drawer_does_not_invent_zero_for_missing_rr006_values() -> None:
    html = _render(missing_rr006_values=True)

    assert "Ngưỡng chặn</dt><dd>65%" in html
    assert "Điểm RR-006</dt><dd>Chưa có" in html
    assert "Đóng góp vào tổng điểm</dt><dd>Chưa có" in html


def test_report_has_reading_order_brief_citations_and_comparison_without_raw_ids() -> None:
    html = _render()

    order = [
        html.index("Chấp nhận kèm điều kiện"),
        html.index("Phương án có thể thực hiện"),
        html.index("Khả năng tài chính"),
        html.index("Rủi ro và khả năng thực thi"),
    ]
    assert order == sorted(order)
    assert "1.718.000.000" in html
    assert "Nghiêm trọng" in html
    assert "70%" in html
    assert "Mức chắc chắn" in html
    assert "Dữ liệu quyết định" in html
    assert "Áp lực vốn tập trung tại kỳ dòng tiền thấp nhất" in html
    assert "decision-report__cash-line" in html
    assert 'data-cashflow-point' in html
    assert 'data-cashflow-tooltip hidden' in html
    assert 'data-cashflow-tooltip-closing' in html
    assert 'data-cashflow-tooltip-gap' in html
    assert 'data-cashflow-tooltip-in' in html
    assert 'data-cashflow-tooltip-out' in html
    assert 'data-cashflow-tooltip-reserve' in html
    assert 'data-expected-cash-in="428000000"' in html
    assert 'data-expected-cash-out="610000000"' in html
    assert 'data-reserve-minimum="550000000"' in html
    assert "Phạm vi dữ liệu biểu đồ" in html
    assert "73,81%" in html
    assert 'class="decision-report__chart-coverage"' in html
    assert 'aria-label="Phạm vi dữ liệu biểu đồ"' in html
    assert "3,1 / 4,2 tỷ VND" in html
    assert 'class="decision-report__schedule-coverage"' not in html


    assert 'role="progressbar"' in html
    assert html.index("decision-report__chart-coverage") < html.index(
        "decision-report__chart-wrap"
    )
    assert 'tabindex="0" role="img"' in html
    assert "72.0<small>/100</small>" in html
    assert "RR-001" in html and "RR-007" in html
    assert "decision-report__scorecard" in html
    assert "decision-report__options" in html
    assert "decision-report__partner-table" in html
    assert "Khoảng vốn cần bù" in html
    assert "Ba tiêu chí tác động lớn nhất" in html
    assert 'data-decision-detail="score"' in html
    assert 'data-decision-detail-drawer hidden' in html
    assert 'class="decision-report__score-instrument"' in html
    assert 'class="decision-report__score-rail"' in html
    assert 'class="decision-report__score-marker" style="left:72.00%"' in html
    assert 'aria-valuenow="72.0"' in html
    assert "Xem cách tính và 7 tiêu chí" in html
    assert all(f">{threshold}<" in html for threshold in (0, 50, 70, 85, 100))
    assert html.index("</main>") < html.index("decision-report__scorecard")
    assert "Phương án được đề xuất" in html
    assert "30/60 điểm" in html
    assert "Bao phủ bằng chứng trọng yếu" in html
    assert "Finance Assessment v2" in html
    assert "Project Cashflow Calculator" in html
    assert "3 nguồn bằng chứng từ 2 tài liệu hồ sơ" in html
    assert "02_company_profile.pdf" in html
    assert "04_commercial_schedule.xlsx" in html
    assert "decision-report__source-documents" in html
    assert "Team Pack · 06_ORDERS (2 nguồn đối chiếu)" in html
    assert "Nguồn phân tích" in html
    assert "Finance Assessment</strong><span>V2" in html
    assert "Risk Assessment</strong><span>V2" in html
    assert "Tổng hợp quyết định</strong><span>V2" in html
    assert 'data-decision-detail-panel="artifact:finance"' in html
    assert 'data-decision-detail-panel="artifact:risk"' in html
    assert 'data-decision-detail-panel="artifact:decision"' in html
    assert "Project Cashflow Calculator" in html
    assert "Dòng tiền theo kỳ" in html
    assert "Các tiêu chí Finance chịu trách nhiệm" in html
    assert "Các tiêu chí Risk chịu trách nhiệm" in html
    assert "Chuỗi bàn giao đã được xác nhận" in html
    assert "INTAKE-8FAD0647:finance:v2" not in html
    assert "INTAKE-8FAD0647:risk:v2" not in html
    assert "Quyết định giữ nguyên" in html
    assert "Trước" in html and "Sau" in html
    assert "<strong>Dòng tiền cần được khóa trước khi ký.</strong>" in html
    assert 'data-decision-report-version="1"' in html
    assert 'data-decision-report-version="2"' in html
    assert 'data-decision-report-version="3"' in html
    assert 'aria-selected="true"' in html
    assert "EVD-CA83FCF3A6C4-0001" not in html
    assert "INTAKE-8FAD0647" not in html
    assert "accept_with_conditions" not in html
    assert "payment_terms" not in html
    assert "điều khoản thanh toán" in html

    source = ROOM_JS.read_text(encoding="utf-8")
    styles = ROOM_CSS.read_text(encoding="utf-8")
    assert 'target.addEventListener("mouseenter"' in source
    assert 'target.addEventListener("focus"' in source
    assert ".decision-report__chart-tooltip" in styles
    assert ".decision-report__cashflow-guide" in styles
    assert ".decision-report__chart-coverage" in styles
    assert ".decision-report__schedule-coverage" not in styles
    assert ".decision-report__score-instrument" in styles
    assert ".decision-report__score-rail" in styles


def test_revision_comparison_exposes_agent_impact_and_cashflow_evidence() -> None:
    source = ROOM_JS.read_text(encoding="utf-8")
    styles = ROOM_CSS.read_text(encoding="utf-8")

    assert "comparison-impact" in source
    assert "comparison-cashflow" in source
    assert "cashflow_comparison" in source
    assert "rule_version_impacts" in source
    assert "decision-report__rule-version-note" in source
    assert "decision-report__comparison-impact" in styles
    assert "decision-report__comparison-cashflow" in styles
    assert "decision-report__rule-version-note" in styles


def test_founder_gate_does_not_render_one_shared_decision_note() -> None:
    overview = OVERVIEW_JS.read_text(encoding="utf-8")
    approval = (
        ROOT / "frontend" / "app" / "controllers" / "approval-controller.js"
    ).read_text(encoding="utf-8")

    assert "data-overview-approval-note" not in overview
    assert "Ghi chú quyết định Founder" not in approval
    assert "data-founder-action-flow" in approval
    assert 'aria-label="Mô tả yêu cầu điều chỉnh"' in approval
    assert "Decision Agent sẽ tiếp nhận yêu cầu ở bước trao đổi tiếp theo." not in approval
    assert "reportVersionFromLocation" in approval
    assert "persistReportVersionInLocation" in approval
    assert "Phiên bản lưu trữ" in overview
    assert "Hành động mới chỉ áp dụng trên phiên bản mới nhất." in overview
