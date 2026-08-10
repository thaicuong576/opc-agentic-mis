(function registerDecisionReportRoom() {
  const text = (value, fallback = "Chưa có dữ liệu") =>
    value === null || value === undefined || value === "" ? fallback : String(value);

  const escapeHtml = (value, fallback) =>
    text(value, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  const recommendationLabels = {
    accept: "Chấp nhận",
    accept_with_conditions: "Chấp nhận kèm điều kiện",
    need_more_data: "Cần bổ sung dữ liệu",
    reject_or_no_recommendation: "Từ chối hoặc chưa thể khuyến nghị",
  };

  const riskLabels = {
    low: "Thấp",
    medium: "Trung bình",
    high: "Cao",
    critical: "Nghiêm trọng",
    unknown: "Chưa xác định",
  };

  const confidenceLabels = {
    high: "Cao",
    medium: "Trung bình",
    low: "Thấp",
  };

  const fieldLabels = {
    deadline_change_days: "Số ngày thay đổi tiến độ",
    expected_start_date: "Ngày bắt đầu dự kiến",
    delivery_deadline: "Hạn bàn giao",
    deadline_days: "Số ngày trễ",
    cost_change_vnd: "Mức thay đổi chi phí",
    estimated_cost: "Chi phí dự kiến",
    direct_cost: "Chi phí trực tiếp",
    cost_change_percent: "Tỷ lệ thay đổi chi phí",
    payment_delay_days: "Thời gian chậm thanh toán",
    payment_terms: "Điều khoản thanh toán",
    payment_due_date: "Ngày thanh toán",
    payment_percentage: "Tỷ lệ thanh toán",
    collateral_ratio_delta: "Mức thay đổi tỷ lệ tài sản bảo đảm",
    interest_rate: "Lãi suất",
    fee: "Phí tài chính",
    collateral: "Tài sản bảo đảm",
    financing_requirements: "Điều kiện tài chính",
    province_count: "Số tỉnh triển khai",
    location_scope: "Phạm vi địa lý",
    quantity: "Sản lượng",
    provinces: "Số tỉnh",
    orders: "Số đơn hàng",
    opportunity_description: "Phạm vi cơ hội",
  };

  const narrativeLabels = {
    accept_with_conditions: "chấp nhận kèm điều kiện",
    need_more_data: "yêu cầu bổ sung dữ liệu",
    payment_delay_days: "thời gian chậm thanh toán",
    payment_terms: "điều khoản thanh toán",
    cost_change_vnd: "mức thay đổi chi phí",
    cost_change_percent: "tỷ lệ thay đổi chi phí",
    estimated_cost: "chi phí dự kiến",
    deadline_change_days: "số ngày thay đổi tiến độ",
    collateral_ratio_delta: "mức thay đổi tỷ lệ tài sản bảo đảm",
    province_count: "số tỉnh triển khai",
    "Confirm funding coverage for the projected cash gap before execution.":
      "Xác nhận nguồn vốn bù đắp khoảng thiếu hụt dòng tiền trước khi thực hiện.",
    "Founder review is required before any execution or external submission.":
      "Founder phải xem xét trước khi thực hiện hoặc gửi thông tin ra bên ngoài.",
    "Resolve or explicitly accept the cited risk-rule exceptions.":
      "Khắc phục hoặc chấp nhận rõ các ngoại lệ theo quy tắc rủi ro được trích dẫn.",
    "RR-002": "tiêu chí dự trữ tiền mặt",
    "RR-003": "tiêu chí biên lợi nhuận",
    "RR-005": "tiêu chí quy mô quyết định tài chính",
    "RR-006": "tiêu chí độ chắc chắn",
    "CASH_RESERVE_BREACH": "vi phạm ngưỡng dự trữ tiền mặt",
    "hard gate": "điều kiện phê duyệt bắt buộc",
    "HITL": "phê duyệt của Founder",
    "case risk level high": "rủi ro hồ sơ ở mức cao",
    "case or operating": "hồ sơ hoặc vận hành",
    "company-wide": "toàn doanh nghiệp",
    "upstream": "đánh giá nguồn",
    "disposition": "trạng thái quyết định",
  };

  function businessNarrative(value) {
    const localized = Object.entries(narrativeLabels).reduce(
      (current, [technical, label]) => current.replaceAll(technical, label),
      text(value),
    );
    return localized
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/__([^_]+)__/g, "$1");
  }

  const metricLabels = {
    weighted_score: "Điểm đánh giá tổng hợp",
    funding_need: "Nhu cầu vốn",
    evidence_coverage: "Độ đầy đủ bằng chứng",
    gross_margin: "Biên lợi nhuận gộp",
    lowest_cash_period: "Giai đoạn áp lực nhất",
    "RR-001": "RR-001 · Giao dịch bất thường",
    "RR-002": "RR-002 · Dự trữ tiền mặt",
    "RR-003": "RR-003 · Biên lợi nhuận",
    "RR-004": "RR-004 · Phát hành tài liệu",
    "RR-005": "RR-005 · Quyết định tài chính lớn",
    "RR-006": "RR-006 · Chất lượng bằng chứng",
    "RR-007": "RR-007 · Chậm tiến độ",
  };

  const ruleStatusLabels = {
    passed: "Đạt",
    warning: "Cần lưu ý",
    hit: "Vi phạm ngưỡng",
    not_triggered: "Chưa kích hoạt",
    not_evaluable: "Chưa đánh giá",
    not_applicable: "Chưa đến giai đoạn áp dụng",
  };

  const dispositionLabels = {
    proceed: "Sẵn sàng để Founder quyết định",
    hold: "Tạm giữ",
    pending_founder_approval: "Chờ Founder phê duyệt",
    blocked: "Cần bổ sung dữ liệu",
  };

  function money(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) {
      return "Chưa có";
    }
    return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 }).format(Number(value))} VND`;
  }

  function percent(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) {
      return "Chưa có";
    }
    const number = Number(value);
    const normalized = number <= 1 ? number * 100 : number;
    return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(normalized)}%`;
  }

  function compactBillions(value) {
    if (value === null || value === undefined || value === "") return "";
    const amount = Number(value);
    if (!Number.isFinite(amount)) return "";
    return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(
      amount / 1_000_000_000,
    );
  }

  function factValue(value, unit) {
    if (unit === "VND") return money(value);
    if (unit === "percent") return `${text(value)}%`;
    if (unit === "days") return `${text(value)} ngày`;
    return text(value);
  }

  function renderCitationButtons(ids, citationOrder) {
    return (ids || [])
      .map((id) => {
        const number = citationOrder.indexOf(id) + 1;
        return number > 0
          ? `<button class="decision-report__citation" type="button" data-decision-citation="${escapeHtml(id)}" aria-label="Xem nguồn ${number}">[${number}]</button>`
          : "";
      })
      .join("");
  }

  function dashboardView(report) {
    if (report.dashboard_view) {
      const source = report.dashboard_view;
      const policy = report.policy_evaluation || source.policy_evaluation || {};
      const rules = policy.rule_evaluations || [];
      const metrics = (source.metrics || []).filter(
        (metric) => metric.code !== "evidence_coverage" || metric.value !== null && metric.value !== undefined
      );
      if (!metrics.some((metric) => metric.code === "gross_margin")) {
        const marginRule = rules.find((rule) => rule.rule_id === "RR-003");
        if (marginRule?.raw_value !== null && marginRule?.raw_value !== undefined) {
          metrics.push({
            code: "gross_margin",
            label: "Biên lợi nhuận gộp",
            value: marginRule.raw_value,
            unit: "ratio",
            tone: marginRule.status === "hit" ? "caution" : "positive",
            citation_ids: marginRule.citation_ids || [],
          });
        }
      }
      const heroIds = [];
      if (!rules.length) {
        [...(source.hero_rule_ids || [])].forEach((id) => {
          if (id && !heroIds.includes(id)) heroIds.push(id);
        });
      }
      rules
        .filter((rule) => ["hit", "warning"].includes(rule.status))
        .sort((left, right) =>
          Number(Boolean(right.hard_gate_triggered)) - Number(Boolean(left.hard_gate_triggered)) ||
          Number(left.weighted_points ?? 101) - Number(right.weighted_points ?? 101) ||
          Number(left.score ?? 6) - Number(right.score ?? 6) ||
          Number(right.weight || 0) - Number(left.weight || 0) ||
          Number(!(policy.decisive_rule_ids || []).includes(left.rule_id)) - Number(!(policy.decisive_rule_ids || []).includes(right.rule_id))
        )
        .forEach((rule) => {
          if (heroIds.length < 3 && !heroIds.includes(rule.rule_id)) heroIds.push(rule.rule_id);
        });
      return { ...source, metrics, hero_rule_ids: heroIds.slice(0, 3) };
    }
    const brief = report.decision_brief || {};
    const sectionDrivers = (report.sections || []).slice(0, 4).map((section, index) => {
      const claim = (section.claims || [])[0] || {};
      return {
        code: ["finance", "risk", "partner", "evidence"][index] || "evidence",
        label: section.title,
        finding: businessNarrative(claim.lead || claim.text),
        impact: claim.lead ? businessNarrative(claim.text) : "Xem lập luận chi tiết bên dưới.",
        tone: section.section_id === "risk_and_execution" ? "caution" : "neutral",
        citation_ids: claim.citation_ids || [],
      };
    });
    return {
      layout_version: "adaptive-v1",
      metrics: [
        { code: "funding_need", label: "Nhu cầu vốn cực đại", value: brief.funding_need, unit: "VND", tone: brief.funding_need > 0 ? "critical" : "positive", citation_ids: [] },
        { code: "risk_level", label: "Mức rủi ro", value: brief.risk_level, tone: ["critical", "high"].includes(brief.risk_level) ? "critical" : "neutral", citation_ids: [] },
        ...(brief.evidence_coverage === null || brief.evidence_coverage === undefined ? [] : [{ code: "evidence_coverage", label: "Bao phủ bằng chứng", value: brief.evidence_coverage, unit: "ratio", tone: brief.evidence_coverage >= 0.9 ? "positive" : "caution", citation_ids: [] }]),
      ],
      primary_visual: {
        type: "decision_drivers",
        title: "Các yếu tố dẫn tới khuyến nghị",
        takeaway: "Báo cáo lưu trữ chưa có chuỗi dữ liệu phù hợp để dựng biểu đồ; hệ thống giữ nguyên các nhận định có nguồn.",
        points: [],
        citation_ids: [],
      },
      drivers: sectionDrivers,
    };
  }

  function metricValue(metric) {
    if (metric.code === "weighted_score") {
      return metric.value === null || metric.value === undefined
        ? "Chưa đủ dữ liệu"
        : `${Number(metric.value).toFixed(1)}/100`;
    }
    if (metric.code === "funding_need") return money(metric.value);
    if (metric.code === "risk_level") return riskLabels[metric.value] || text(metric.value);
    if (metric.code === "evidence_coverage") {
      return metric.value === null || metric.value === undefined ? "Chưa đo được" : percent(metric.value);
    }
    if (metric.code === "gross_margin") return percent(metric.value);
    return text(metric.value);
  }

  function renderMetricStrip(view, citationOrder) {
    const order = ["funding_need", "lowest_cash_period", "gross_margin", "risk_level", "evidence_coverage"];
    const metrics = (view.metrics || [])
      .filter((metric) => metric.code !== "weighted_score" && metric.value !== null && metric.value !== undefined)
      .sort((left, right) => order.indexOf(left.code) - order.indexOf(right.code));
    return `<dl class="decision-report__metric-strip" aria-label="Các chỉ số quyết định">
      ${metrics.map((metric) => `
        <div class="is-${escapeHtml(metric.tone || "neutral")}">
          <dt>${escapeHtml(metric.label)}</dt>
          <dd>${escapeHtml(metricValue(metric))}${renderCitationButtons(metric.citation_ids, citationOrder)}</dd>
        </div>
      `).join("")}
    </dl>`;
  }

  function renderChartCoverage(coverage, citationOrder) {
    if (
      !coverage
      || coverage.coverage_ratio === null
      || coverage.coverage_ratio === undefined
      || coverage.coverage_ratio === ""
      || !Number.isFinite(Number(coverage.coverage_ratio))
    ) return "";
    const ratio = Math.max(0, Math.min(1, Number(coverage.coverage_ratio)));
    const width = (ratio * 100).toFixed(2);
    const scheduled = compactBillions(coverage.scheduled_revenue);
    const contract = compactBillions(coverage.contract_value);
    const amountSummary = scheduled && contract
      ? `<small>${escapeHtml(scheduled)} / ${escapeHtml(contract)} tỷ VND</small>`
      : "";
    return `<aside class="decision-report__chart-coverage" aria-label="Phạm vi dữ liệu biểu đồ">
      <span class="decision-report__label">Phạm vi dữ liệu biểu đồ</span>
      <strong>${escapeHtml(percent(ratio))} đã có lịch${renderCitationButtons(coverage.citation_ids, citationOrder)}</strong>
      ${amountSummary}
      <div class="decision-report__coverage-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${width}" aria-label="Tỷ lệ giá trị hợp đồng đã có lịch thu tiền"><span style="width:${width}%"></span></div>
    </aside>`;
  }

  function policyEvaluation(report, view) {
    return report.policy_evaluation || view.policy_evaluation || null;
  }

  function renderScoreHero(policy, citationOrder) {
    if (!policy) return "";
    const score = Number(policy.weighted_score);
    const hasReferenceScore = Number.isFinite(score);
    const complete = policy.score_status === "complete" && hasReferenceScore;
    const scorePosition = complete ? Math.max(0, Math.min(100, score)) : null;
    const hardGates = (policy.rule_evaluations || []).filter((rule) => rule.hard_gate_triggered && ["hit", "warning"].includes(rule.status));
    const scoredRules = (policy.rule_evaluations || []).filter((rule) => rule.score !== null && rule.score !== undefined).length;
    const totalRules = (policy.rule_evaluations || []).length;
    const scopeLabel = totalRules && scoredRules !== totalRules
      ? `${scoredRules}/${totalRules} tiêu chí đã chấm`
      : "7 Decision Rules";
    return `<section class="decision-report__score-summary" aria-labelledby="decision-score-title">
      <header class="decision-report__score-head">
        <span class="decision-report__label">${complete ? "Điểm tổng hợp" : "Điểm tham chiếu"} · ${escapeHtml(scopeLabel)}</span>
        <strong class="is-${escapeHtml(policy.disposition)}">${escapeHtml(dispositionLabels[policy.disposition] || policy.disposition)}</strong>
      </header>
      <div class="decision-report__score-instrument">
        <h4 id="decision-score-title">${hasReferenceScore ? `${score.toFixed(1)}<small>/100</small>` : "Chưa đủ dữ liệu"}</h4>
        ${hasReferenceScore ? `<div class="decision-report__score-rail" role="meter" aria-label="Điểm đánh giá tham chiếu" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${score.toFixed(1)}">
          <div class="decision-report__score-track"><span class="decision-report__score-marker" style="left:${scorePosition.toFixed(2)}%"></span></div>
          <ol aria-hidden="true"><li>0</li><li>50</li><li>70</li><li>85</li><li>100</li></ol>
        </div>` : ""}
      </div>
      <footer class="decision-report__score-footer">
        <p>${hardGates.length ? `${hardGates.length} điều kiện bắt buộc cần Founder xử lý.` : "Không có hard gate đang mở."}${complete ? "" : ` Đây là điểm tham chiếu trên ${Number(policy.assessed_weight || 0) * 100}% trọng số đã đánh giá; không phải điểm kết luận.`}</p>
        <button class="decision-report__detail-link" type="button" data-decision-detail="score">Xem cách tính và 7 tiêu chí <span aria-hidden="true">→</span></button>
      </footer>
    </section>`;
  }

  function ruleValue(rule) {
    const value = rule.raw_value;
    if (rule.status === "not_applicable") return "Không áp dụng ở phiên bản này";
    if (rule.status === "not_triggered") return "Chưa phát sinh sự kiện";
    if (value === null || value === undefined) return "Chưa có dữ liệu";
    if (["RR-002", "RR-005"].includes(rule.rule_id)) return money(value);
    if (["RR-003", "RR-006"].includes(rule.rule_id)) return percent(value);
    if (rule.rule_id === "RR-004") return value ? "Đã gửi ra ngoài" : "Chưa gửi ra ngoài";
    if (rule.rule_id === "RR-007") return `${Number(value)} ngày`;
    return text(value);
  }

  function ruleTitle(rule) {
    const label = metricLabels[rule.rule_id];
    return label?.includes("·") ? label.split("·").slice(1).join("·").trim() : text(rule.risk_type);
  }

  function ruleSummary(rule) {
    const summaries = {
      "RR-002": "Dòng tiền cuối kỳ thấp hơn mức dự trữ tối thiểu.",
      "RR-003": "Biên lợi nhuận thấp hơn mục tiêu của hợp đồng.",
      "RR-005": "Nhu cầu vốn vượt ngưỡng quyết định lớn và cần Founder phê duyệt.",
      "RR-006": "Độ chắc chắn của khuyến nghị cần được theo dõi.",
    };
    return summaries[rule.rule_id] || businessNarrative(rule.rationale);
  }

  function renderRuleVersionNote(rule, impacts = [], citationOrder = []) {
    const impact = impacts.find((item) => item.rule_id === rule.rule_id);
    if (!impact) return "";
    return `<p class="decision-report__rule-version-note">${escapeHtml(
      businessNarrative(impact.summary)
    )}${renderCitationButtons(impact.citation_ids, citationOrder)}</p>`;
  }

  function renderRuleScorecard(policy, citationOrder, options = {}) {
    if (!policy) return "";
    return `<section class="decision-report__scorecard" aria-labelledby="decision-scorecard-title">
      <header><div><span class="decision-report__label">Scorecard có ownership</span><h3 id="decision-scorecard-title">Bảy tiêu chí tạo nên quyết định</h3></div><p>Mỗi điểm do đúng agent sở hữu tính từ dữ liệu đã kiểm chứng; Decision Agent chỉ hợp nhất.</p></header>
      <div class="decision-report__rule-table" role="table">
        ${(policy.rule_evaluations || []).map((rule) => `<article class="is-${escapeHtml(rule.status)}" role="row">
          <div class="decision-report__rule-id"><strong>${escapeHtml(rule.rule_id)}</strong><span>${escapeHtml(ruleStatusLabels[rule.status] || rule.status)}</span></div>
          <div><small>${escapeHtml(rule.owner_agent)}</small><h4>${escapeHtml(ruleTitle(rule))}</h4><p>${escapeHtml(businessNarrative(rule.rationale))}${renderCitationButtons(rule.citation_ids, citationOrder)}</p>${renderRuleVersionNote(rule, options.versionImpacts, citationOrder)}${rule.rule_id === "RR-006" && options.showConfidenceDetail ? `<button class="decision-report__rule-detail" type="button" data-decision-detail="confidence">Xem cơ sở chấm điểm</button>` : ""}</div>
          <dl><div><dt>Giá trị</dt><dd>${escapeHtml(ruleValue(rule))}</dd></div><div><dt>Điểm</dt><dd>${rule.score ? `${rule.score}/5` : "—"}</dd></div><div><dt>Đóng góp</dt><dd>${rule.weighted_points === null || rule.weighted_points === undefined ? "—" : `${Number(rule.weighted_points).toFixed(1)} điểm`}</dd></div></dl>
        </article>`).join("")}
      </div>
    </section>`;
  }

  function renderOptionComparison(policy) {
    if (!policy) return "";
    return `<section class="decision-report__options" aria-labelledby="decision-options-title">
      <header><span class="decision-report__label">So sánh phương án</span><h3 id="decision-options-title">Tại sao chọn phương án này</h3></header>
      <div>${(policy.option_evaluations || []).map((option) => `<article class="${option.selected ? "is-selected" : ""} ${option.eligible ? "is-eligible" : "is-ineligible"}">
        <span>${option.selected ? "Khuyến nghị" : option.eligible ? "Có thể chọn" : "Không phù hợp"}</span>
        <h4>${escapeHtml(recommendationLabels[option.option] || option.option)}</h4>
        <p>${escapeHtml(option.trade_off)}</p>
        ${(option.blocker_rule_ids || []).length ? `<small>Điểm chặn: ${escapeHtml(option.blocker_rule_ids.join(", "))}</small>` : ""}
      </article>`).join("")}</div>
    </section>`;
  }

  function renderPartnerCandidates(view, citationOrder) {
    const candidates = view.partner_candidates || [];
    if (!candidates.length) return "";
    return `<section class="decision-report__partner-table" aria-labelledby="decision-partners-title">
      <header><span class="decision-report__label">Phương án tài chính được cấp quyền</span><h3 id="decision-partners-title">Các sản phẩm đang được xem xét</h3><p>Danh sách không ngầm khẳng định xếp hạng; Founder nhìn được chi phí và điều kiện thật của từng lựa chọn.</p></header>
      <div class="decision-report__table-scroll"><table><thead><tr><th>Sản phẩm</th><th>Ngân hàng</th><th>Mức tối thiểu</th><th>Lãi/phí năm</th><th>Tài sản bảo đảm</th><th>Trạng thái</th></tr></thead><tbody>${candidates.map((item) => `<tr class="${item.selected_for_review ? "is-selected" : ""}">
        <td><strong>${escapeHtml(item.product_name)}</strong>${renderCitationButtons(item.citation_ids, citationOrder)}</td><td>${escapeHtml(item.bank)}</td><td>${money(item.minimum_amount)}</td><td>${percent(item.annual_rate_or_fee)}</td><td>${item.collateral_cash_required === null || item.collateral_cash_required === undefined ? percent(item.collateral_ratio) : money(item.collateral_cash_required)}</td><td>${escapeHtml(item.automation_level)}</td>
      </tr>`).join("")}</tbody></table></div>
    </section>`;
  }

  function chartPointLabels(points) {
    if (points.length <= 7) return new Set(points.map((_, index) => index));
    return new Set([0, Math.floor(points.length / 2), points.length - 1]);
  }

  function renderCashflowChart(visual, citationOrder, scheduleCoverage = null) {
    const points = (visual.points || []).filter((point) =>
      point.period && Number.isFinite(Number(point.closing_cash)) && Number.isFinite(Number(point.reserve_gap))
    );
    if (points.length < 3) return "";
    const width = 760;
    const height = 260;
    const pad = { left: 42, right: 18, top: 22, bottom: 42 };
    const plotWidth = width - pad.left - pad.right;
    const plotHeight = height - pad.top - pad.bottom;
    const values = [0, ...points.map((point) => Number(point.closing_cash)), ...points.map((point) => Number(point.reserve_gap))];
    let minValue = Math.min(...values);
    let maxValue = Math.max(...values);
    if (minValue === maxValue) maxValue = minValue + 1;
    const range = maxValue - minValue;
    const x = (index) => pad.left + (points.length === 1 ? 0 : index * plotWidth / (points.length - 1));
    const y = (value) => pad.top + (maxValue - value) * plotHeight / range;
    const zeroY = y(0);
    const line = points.map((point, index) => `${x(index).toFixed(1)},${y(Number(point.closing_cash)).toFixed(1)}`).join(" ");
    const labels = chartPointLabels(points);
    const barWidth = Math.max(8, Math.min(28, plotWidth / points.length * 0.42));
    const bars = points.map((point, index) => {
      const reserve = Number(point.reserve_gap);
      const barTop = y(reserve);
      const barHeight = Math.max(0, zeroY - barTop);
      const peak = reserve === Math.max(...points.map((item) => Number(item.reserve_gap)));
      return `<g class="decision-report__exposure-bar ${peak && reserve > 0 ? "is-peak" : ""}" data-cashflow-index="${index}">
        <title>${escapeHtml(point.period)} · Khoảng vốn cần bù ${escapeHtml(money(reserve))} · Dòng tiền cuối kỳ ${escapeHtml(money(point.closing_cash))}</title>
        <rect x="${(x(index) - barWidth / 2).toFixed(1)}" y="${barTop.toFixed(1)}" width="${barWidth.toFixed(1)}" height="${barHeight.toFixed(1)}" rx="3"></rect>
      </g>`;
    }).join("");
    const hitWidth = points.length > 1 ? plotWidth / (points.length - 1) : plotWidth;
    const hitAreas = points.map((point, index) => {
      const left = Math.max(pad.left, x(index) - hitWidth / 2);
      const right = Math.min(width - pad.right, x(index) + hitWidth / 2);
      const closing = Number(point.closing_cash);
      const gap = Number(point.reserve_gap);
      const cashIn = Number(point.expected_cash_in);
      const cashOut = Number(point.expected_cash_out);
      const reserveMinimum = Number(point.reserve_minimum);
      const hasCashIn = point.expected_cash_in !== null && point.expected_cash_in !== undefined && Number.isFinite(cashIn);
      const hasCashOut = point.expected_cash_out !== null && point.expected_cash_out !== undefined && Number.isFinite(cashOut);
      const hasReserve = point.reserve_minimum !== null && point.reserve_minimum !== undefined && Number.isFinite(reserveMinimum);
      const accessibleLabel = `${point.period}. Dòng tiền cuối kỳ ${money(closing)}. Khoảng vốn cần bù ${money(gap)}.${hasCashIn ? ` Tiền vào dự kiến ${money(cashIn)}.` : ""}${hasCashOut ? ` Tiền ra dự kiến ${money(cashOut)}.` : ""}`;
      return `<g class="decision-report__cashflow-hit" data-cashflow-point data-cashflow-index="${index}" data-period="${escapeHtml(point.period, "")}" data-closing-cash="${closing}" data-reserve-gap="${gap}" data-expected-cash-in="${hasCashIn ? cashIn : ""}" data-expected-cash-out="${hasCashOut ? cashOut : ""}" data-reserve-minimum="${hasReserve ? reserveMinimum : ""}" tabindex="0" role="img" aria-label="${escapeHtml(accessibleLabel, "")}">
        <line class="decision-report__cashflow-guide" x1="${x(index).toFixed(1)}" x2="${x(index).toFixed(1)}" y1="${pad.top}" y2="${(pad.top + plotHeight).toFixed(1)}"></line>
        <rect x="${left.toFixed(1)}" y="${pad.top}" width="${Math.max(1, right - left).toFixed(1)}" height="${plotHeight.toFixed(1)}"></rect>
      </g>`;
    }).join("");
    const periodLabels = points.map((point, index) => labels.has(index)
      ? `<text x="${x(index).toFixed(1)}" y="${height - 14}" text-anchor="middle">${escapeHtml(point.period)}</text>`
      : "").join("");
    const coverage = renderChartCoverage(scheduleCoverage, citationOrder);
    return `<section class="decision-report__primary-visual" aria-labelledby="decision-visual-title">
      <header>
        <div><span class="decision-report__label">Dữ liệu quyết định</span><h4 id="decision-visual-title">${escapeHtml(visual.title)}</h4></div>
        ${coverage || `<p>${escapeHtml(visual.takeaway)}${renderCitationButtons(visual.citation_ids, citationOrder)}</p>`}
      </header>
      <div class="decision-report__chart-wrap">
        <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Diễn biến dòng tiền cuối kỳ và khoảng vốn cần bù theo thời gian" preserveAspectRatio="xMidYMid meet">
          <line class="decision-report__zero-line" x1="${pad.left}" x2="${width - pad.right}" y1="${zeroY.toFixed(1)}" y2="${zeroY.toFixed(1)}"></line>
          ${bars}
          <polyline class="decision-report__cash-line" points="${line}"></polyline>
          ${points.map((point, index) => `<circle class="decision-report__cash-dot" data-cashflow-index="${index}" cx="${x(index).toFixed(1)}" cy="${y(Number(point.closing_cash)).toFixed(1)}" r="4"><title>${escapeHtml(point.period)} · Dòng tiền cuối kỳ ${escapeHtml(money(point.closing_cash))}</title></circle>`).join("")}
          ${periodLabels}
          ${hitAreas}
        </svg>
        <div class="decision-report__chart-tooltip" data-cashflow-tooltip hidden>
          <strong data-cashflow-tooltip-period></strong>
          <dl>
            <div data-cashflow-tooltip-in-row><dt>Tiền vào dự kiến</dt><dd data-cashflow-tooltip-in></dd></div>
            <div data-cashflow-tooltip-out-row><dt>Tiền ra dự kiến</dt><dd data-cashflow-tooltip-out></dd></div>
            <div class="is-line"><dt>Dòng tiền cuối kỳ</dt><dd data-cashflow-tooltip-closing></dd></div>
            <div data-cashflow-tooltip-reserve-row><dt>Mức dự trữ tối thiểu</dt><dd data-cashflow-tooltip-reserve></dd></div>
            <div class="is-bar"><dt>Khoảng vốn cần bù</dt><dd data-cashflow-tooltip-gap></dd></div>
          </dl>
        </div>
        <div class="decision-report__chart-legend"><span class="is-line">Dòng tiền cuối kỳ</span><span class="is-bar">Khoảng vốn cần bù</span></div>
      </div>
    </section>`;
  }

  function renderDrivers(view, citationOrder, options = {}) {
    const drivers = view.drivers || [];
    return `<section class="decision-report__drivers ${options.primary ? "is-primary" : ""}" aria-labelledby="decision-drivers-title">
      <header><span class="decision-report__label">Logic quyết định</span><h4 id="decision-drivers-title">${escapeHtml(view.primary_visual?.type === "decision_drivers" ? view.primary_visual.title : "Các driver đã được hợp nhất")}</h4></header>
      <ol>
        ${drivers.map((driver) => `<li class="is-${escapeHtml(driver.tone || "neutral")}">
          <span aria-hidden="true"></span>
          <div><strong>${escapeHtml(driver.label)}</strong><p>${escapeHtml(businessNarrative(driver.finding))}${renderCitationButtons(driver.citation_ids, citationOrder)}</p><small>${escapeHtml(businessNarrative(driver.impact))}</small></div>
        </li>`).join("")}
      </ol>
      <div class="decision-report__logic-result"><span>Kết luận tổng hợp</span><strong>${escapeHtml(recommendationLabels[options.recommendation] || options.recommendation)}</strong></div>
    </section>`;
  }

  function renderHeroRules(policy, view, citationOrder, recommendation, versionImpacts = []) {
    if (!policy) return renderDrivers(view, citationOrder, { recommendation });
    const byId = new Map((policy.rule_evaluations || []).map((rule) => [rule.rule_id, rule]));
    const rules = (view.hero_rule_ids || []).map((id) => byId.get(id)).filter(Boolean).slice(0, 3);
    if (!rules.length) return renderDrivers(view, citationOrder, { recommendation });
    return `<section class="decision-report__hero-rules" aria-labelledby="decision-hero-rules-title">
      <header><span class="decision-report__label">Yếu tố quyết định</span><h4 id="decision-hero-rules-title">Ba tiêu chí tác động lớn nhất</h4></header>
      <ol>${rules.map((rule) => `<li class="is-${escapeHtml(rule.status)}">
        <div><span>${escapeHtml(rule.rule_id)}</span><small>${escapeHtml(ruleStatusLabels[rule.status] || rule.status)}</small></div>
        <h5>${escapeHtml(ruleTitle(rule))}</h5>
        <dl><div><dt>Giá trị</dt><dd>${escapeHtml(ruleValue(rule))}</dd></div><div><dt>Đóng góp</dt><dd>${rule.weighted_points === null || rule.weighted_points === undefined ? "Chưa có" : `${Number(rule.weighted_points).toFixed(1)} điểm`}</dd></div></dl>
        <p>${escapeHtml(ruleSummary(rule))}${renderCitationButtons(rule.citation_ids, citationOrder)}</p>
        ${renderRuleVersionNote(rule, versionImpacts, citationOrder)}
      </li>`).join("")}</ol>
      <button class="decision-report__detail-link" type="button" data-decision-detail="score">Mở toàn bộ scorecard</button>
    </section>`;
  }

  function renderPrimaryVisual(view, policy, citationOrder, recommendation, versionImpacts = []) {
    if (view.primary_visual?.type === "cashflow_timeline") {
      const chart = renderCashflowChart(
        view.primary_visual,
        citationOrder,
        view.schedule_coverage,
      );
      if (chart) return `<div class="decision-report__analysis-grid">${chart}${renderHeroRules(policy, view, citationOrder, recommendation, versionImpacts)}</div>`;
    }
    return `<div class="decision-report__analysis-grid is-fallback">
      ${renderDrivers(view, citationOrder, { primary: true, recommendation })}
      <aside class="decision-report__visual-fallback"><span class="decision-report__label">Nguyên tắc hiển thị</span><strong>Không dựng biểu đồ khi dữ liệu không đủ cấu trúc</strong><p>${escapeHtml(view.primary_visual?.takeaway)}</p></aside>
    </div>`;
  }

  function renderPartnerOption(report, citationOrder) {
    const brief = report.decision_brief || {};
    if (!brief.partner_product) return "";
    const partnerDriver = (dashboardView(report).drivers || []).find((driver) => driver.code === "partner");
    return `<section class="decision-report__partner">
      <span class="decision-report__label">Phương án được đề xuất</span>
      <h3>${escapeHtml(brief.partner_product)}</h3>
      ${brief.partner_name ? `<strong>${escapeHtml(brief.partner_name)}</strong>` : ""}
      ${partnerDriver ? `<p>${escapeHtml(businessNarrative(partnerDriver.impact))}${renderCitationButtons(partnerDriver.citation_ids, citationOrder)}</p>` : ""}
    </section>`;
  }

  function renderSections(report, citationOrder) {
    return (report.sections || [])
      .map(
        (section) => `
          <section class="decision-report__section">
            <h4>${escapeHtml(section.title)}</h4>
            ${(section.claims || [])
              .map(
                (claim) => `
                  <p>${
                    claim.lead
                      ? `<strong>${escapeHtml(businessNarrative(claim.lead))}</strong> `
                      : ""
                  }${escapeHtml(businessNarrative(claim.text))}${renderCitationButtons(
                    claim.citation_ids,
                    citationOrder
                  )}</p>
                `
              )
              .join("")}
          </section>
        `
      )
      .join("");
  }

  function renderVersionTabs(versions, selectedVersion) {
    const ordered = [...(versions || [])].sort(
      (left, right) => Number(left.decision_version) - Number(right.decision_version)
    );
    if (!ordered.length) return "";
    return `
      <nav class="decision-report__versions" aria-label="Các phiên bản báo cáo" role="tablist">
        ${ordered
          .map((version) => {
            const number = Number(version.decision_version);
            const selected = number === Number(selectedVersion);
            return `
              <button
                type="button"
                role="tab"
                aria-selected="${selected ? "true" : "false"}"
                class="${selected ? "is-selected" : ""}"
                data-decision-report-version="${escapeHtml(number)}"
              >
                <span>V${escapeHtml(number)}</span>
                <small>${selected ? "Đang xem" : "Mở báo cáo"}</small>
              </button>
            `;
          })
          .join("")}
      </nav>
    `;
  }

  function renderChanges(report, citationOrder) {
    if (!(report.change_summary || []).length) return "";
    return `
      <section class="decision-report__changes" aria-labelledby="decision-change-title">
        <div>
          <span class="decision-report__label">Dữ kiện đã xác nhận</span>
          <h4 id="decision-change-title">Điểm thay đổi trong lần đánh giá này</h4>
        </div>
        ${(report.change_summary || [])
          .map(
            (change) => `
              <div class="decision-report__change">
                <strong>${escapeHtml(fieldLabels[change.field] || change.field)}</strong>
                <dl>
                  <div><dt>Trước</dt><dd>${escapeHtml(
                    factValue(change.before, change.unit)
                  )}</dd></div>
                  <div><dt>Sau</dt><dd>${escapeHtml(
                    factValue(change.after, change.unit)
                  )}</dd></div>
                </dl>
                ${renderCitationButtons(change.citation_ids, citationOrder)}
              </div>
            `
          )
          .join("")}
      </section>
    `;
  }

  function renderComparison(comparison, citationOrder = []) {
    if (!comparison) return "";
    const metrics = (comparison.metric_changes || [])
      .map((item) => {
        const formatter = item.metric === "funding_need"
          ? money
          : item.metric === "evidence_coverage"
            ? percent
            : (value) => value === null || value === undefined ? "Chưa có" : `${Number(value).toFixed(1)} điểm`;
        return `
          <div>
            <span>${escapeHtml(metricLabels[item.metric] || item.metric)}</span>
            <strong>${escapeHtml(formatter(item.before))} → ${escapeHtml(
              formatter(item.after)
            )}</strong>
          </div>
        `;
      })
      .join("");
    const impactSteps = (comparison.impact_steps || []).map((step) => `
      <li class="is-${escapeHtml(step.stage || "decision")}">
        <span>${escapeHtml(step.title)}</span>
        <strong>${escapeHtml(businessNarrative(step.outcome))}</strong>
        <p>${escapeHtml(businessNarrative(step.rationale))}${renderCitationButtons(step.citation_ids, citationOrder)}</p>
      </li>
    `).join("");
    const changedCashflowRows = (comparison.cashflow_comparison || []).filter((point) => (
      point.previous_expected_cash_in !== point.current_expected_cash_in
      || point.previous_expected_cash_out !== point.current_expected_cash_out
      || point.previous_closing_cash !== point.current_closing_cash
      || point.previous_reserve_gap !== point.current_reserve_gap
    ));
    const financeStep = (comparison.impact_steps || []).find((step) => step.stage === "finance");
    const cashflowComparison = changedCashflowRows.length ? `
      <details class="decision-report__comparison-cashflow" open>
        <summary>Diễn giải dòng tiền trước và sau thay đổi</summary>
        <p>Chỉ hiển thị các kỳ có thay đổi. Tiền vào và tiền ra là dữ liệu đã được Finance đánh giá lại; khoảng vốn cần bù là phần thiếu để quay về mức dự trữ tối thiểu.${renderCitationButtons(financeStep?.citation_ids, citationOrder)}</p>
        <div class="decision-report__comparison-table-scroll"><table><thead><tr><th>Kỳ</th><th>Tiền vào</th><th>Tiền ra</th><th>Tiền cuối kỳ</th><th>Khoảng vốn cần bù</th></tr></thead><tbody>${changedCashflowRows.map((point) => `
          <tr><th>${escapeHtml(point.period)}</th><td><span>V1 ${escapeHtml(money(point.previous_expected_cash_in))}</span><strong>V2 ${escapeHtml(money(point.current_expected_cash_in))}</strong></td><td><span>V1 ${escapeHtml(money(point.previous_expected_cash_out))}</span><strong>V2 ${escapeHtml(money(point.current_expected_cash_out))}</strong></td><td><span>V1 ${escapeHtml(money(point.previous_closing_cash))}</span><strong>V2 ${escapeHtml(money(point.current_closing_cash))}</strong></td><td><span>V1 ${escapeHtml(money(point.previous_reserve_gap))}</span><strong>V2 ${escapeHtml(money(point.current_reserve_gap))}</strong></td></tr>
        `).join("")}</tbody></table></div>
      </details>
    ` : "";
    return `
      <section class="decision-report__comparison" aria-labelledby="decision-comparison-title">
        <span class="decision-report__label">So sánh phiên bản ${escapeHtml(
          comparison.previous_version
        )} và ${escapeHtml(comparison.current_version)}</span>
        <h4 id="decision-comparison-title">${
          comparison.recommendation_changed
            ? "Khuyến nghị đã thay đổi"
            : "Khuyến nghị được giữ nguyên"
        }</h4>
        <p>${escapeHtml(businessNarrative(comparison.explanation))}</p>
        ${
          comparison.stability_reason
            ? `<p class="decision-report__comparison-note">${escapeHtml(
                businessNarrative(comparison.stability_reason)
              )}</p>`
            : ""
        }
        ${metrics ? `<div class="decision-report__metric-deltas">${metrics}</div>` : ""}
        ${impactSteps ? `<section class="decision-report__comparison-impact" aria-label="Đánh giá tác động của thay đổi"><header><span class="decision-report__label">Đánh giá tác động của thay đổi</span><h5>Hệ thống đã đánh giá lại như thế nào</h5></header><ol>${impactSteps}</ol></section>` : ""}
        ${cashflowComparison}
      </section>
    `;
  }

  function renderConfidence(report, citationOrder, policy) {
    const rr006 = (policy?.rule_evaluations || []).find((rule) => rule.rule_id === "RR-006");
    const optionalNumber = (value) => {
      if (value === null || value === undefined || value === "") return null;
      const numeric = Number(value);
      return Number.isFinite(numeric) ? numeric : null;
    };
    const rawConfidence = optionalNumber(rr006?.raw_value);
    const reportConfidence = optionalNumber(report.confidence_score);
    const confidenceScore = Number.isFinite(reportConfidence)
      ? reportConfidence
      : Number.isFinite(rawConfidence)
        ? rawConfidence <= 1 ? rawConfidence * 100 : rawConfidence
        : null;
    const rawThreshold = optionalNumber(rr006?.threshold);
    const threshold = Number.isFinite(rawThreshold)
      ? rawThreshold <= 1 ? rawThreshold * 100 : rawThreshold
      : 65;
    const ruleScore = optionalNumber(rr006?.score);
    const weightedPoints = optionalNumber(rr006?.weighted_points);
    const ruleWeight = optionalNumber(rr006?.weight);
    const maximumWeightedPoints = ruleWeight === null ? null : ruleWeight * 100;
    const blocked = Boolean(rr006?.hard_gate_triggered) || (
      Number.isFinite(confidenceScore) && Number.isFinite(threshold) && confidenceScore < threshold
    );
    const formatPoint = (value) => Number.isInteger(Number(value))
      ? String(Number(value))
      : Number(value).toFixed(1);
    const factorItems = report.confidence_factors || [];
    const equation = factorItems
      .map((factor) => {
        const points = Number(factor.points || 0);
        const maximum = Number(factor.max_points || 0);
        return maximum > 0
          ? `${formatPoint(points)}/${formatPoint(maximum)}`
          : `${points >= 0 ? "+" : "-"} ${formatPoint(Math.abs(points))}`;
      })
      .join(" + ")
      .replace(/\+ - /g, "- ");
    const factors = factorItems
      .map((factor) => {
        const points = Number(factor.points || 0);
        const score = factor.max_points > 0
          ? `${points}/${factor.max_points} điểm`
          : `${points} điểm`;
        return `
          <li>
            <div class="decision-report__confidence-factor-copy">
              <strong>${escapeHtml(factor.label)}</strong>
              <p>${escapeHtml(factor.rationale)}${renderCitationButtons(
                factor.citation_ids,
                citationOrder
              )}</p>
            </div>
            <span class="decision-report__confidence-factor-score">${escapeHtml(score)}</span>
          </li>
        `;
      })
      .join("");
    return `
      <section class="decision-report__confidence">
        <header class="decision-report__confidence-summary">
          <div class="decision-report__confidence-result">
            <span class="decision-report__label">Độ chắc chắn khuyến nghị</span>
            <div>
              <h4>${escapeHtml(
                Number.isFinite(confidenceScore)
                  ? `${Math.round(confidenceScore)}%`
                  : confidenceLabels[report.confidence] || report.confidence
              )}</h4>
              <span>${escapeHtml(confidenceLabels[report.confidence] || report.confidence)}</span>
            </div>
          </div>
          <p>${escapeHtml(report.confidence_basis)}</p>
        </header>
        <dl class="decision-report__confidence-rule-metrics">
          <div><dt>Ngưỡng chặn</dt><dd>${escapeHtml(`${formatPoint(threshold)}%`)}</dd></div>
          <div><dt>Điểm RR-006</dt><dd>${Number.isFinite(ruleScore) ? `${formatPoint(ruleScore)}/5` : "Chưa có"}</dd></div>
          <div><dt>Trọng số</dt><dd>${Number.isFinite(maximumWeightedPoints) ? `${formatPoint(maximumWeightedPoints)}%` : "Chưa có"}</dd></div>
          <div><dt>Đóng góp vào tổng điểm</dt><dd>${Number.isFinite(weightedPoints) && Number.isFinite(maximumWeightedPoints) ? `${weightedPoints.toFixed(1)}/${formatPoint(maximumWeightedPoints)} điểm` : "Chưa có"}</dd></div>
        </dl>
        ${equation && Number.isFinite(confidenceScore) ? `<div class="decision-report__confidence-equation"><span>Cách hình thành mức chắc chắn</span><strong>${escapeHtml(`${equation} = ${formatPoint(confidenceScore)}/100`)}</strong></div>` : ""}
        ${factors ? `<ol class="decision-report__confidence-factors">${factors}</ol>` : ""}
        <aside class="decision-report__confidence-impact ${blocked ? "is-blocked" : "is-pass"}">
          <span>Ý nghĩa đối với quyết định</span>
          <strong>${blocked ? "RR-006 đang chặn khuyến nghị" : "RR-006 không chặn khuyến nghị"}</strong>
          <p>${blocked
            ? `Mức chắc chắn ${Number.isFinite(confidenceScore) ? `${formatPoint(confidenceScore)}%` : "hiện tại"} thấp hơn ngưỡng ${formatPoint(threshold)}%. Hệ thống cần thêm bằng chứng hoặc không đưa ra khuyến nghị.`
            : `Mức chắc chắn ${Number.isFinite(confidenceScore) ? `${formatPoint(confidenceScore)}%` : "hiện tại"} đạt ngưỡng ${formatPoint(threshold)}%. RR-006 được quy đổi thành ${Number.isFinite(ruleScore) ? `${formatPoint(ruleScore)}/5` : "điểm chưa xác định"}${Number.isFinite(weightedPoints) ? ` và đóng góp ${weightedPoints.toFixed(1)} điểm vào tổng điểm` : ""}.`}</p>
        </aside>
      </section>
    `;
  }

  function renderDetailNavigation(view, report, artifacts = {}) {
    const artifactKeys = ["finance_assessment", "risk_assessment", "decision_draft"];
    const firstArtifact = artifactKeys.find((key) => artifacts?.[key]);
    const artifactPanel = firstArtifact
      ? `artifact:${firstArtifact.replace("_assessment", "").replace("_draft", "")}`
      : null;
    const items = [
      ["score", "7 tiêu chí", "Điểm, ownership và rationale"],
      ["options", "Các phương án", "Vì sao chọn khuyến nghị hiện tại"],
      ["report", "Báo cáo đầy đủ", "Narrative từ Decision Agent"],
      ...(artifactPanel ? [[artifactPanel, "Nguồn phân tích", "Finance, Risk và cách tổng hợp quyết định"]] : []),
      ...((view.partner_candidates || []).length ? [["partners", "Phương án tài chính", "Chi phí và điều kiện đối tác"]] : []),
    ];
    return `<nav class="decision-report__detail-nav" aria-label="Mở thông tin chi tiết">
      ${items.map(([key, label, description]) => `<button type="button" data-decision-detail="${key}"><strong>${label}</strong><span>${description}</span><i aria-hidden="true">→</i></button>`).join("")}
    </nav>`;
  }

  function evidenceFilenameMap(documents) {
    const lookup = new Map();
    (documents || []).forEach((document) => {
      const filename = String(document?.filename || "").trim();
      if (!filename) return;
      (document?.blocks || []).forEach((block) => {
        const evidenceId = String(block?.evidence_id || "").trim();
        if (evidenceId) lookup.set(evidenceId, filename);
      });
    });
    return lookup;
  }

  function readableLineage(lineage, options = {}) {
    const filenameByEvidence = evidenceFilenameMap(options.evidenceDocuments);
    const attachedDocuments = [...new Set((options.attachedDocuments || []).map((item) => String(item || "").trim()).filter(Boolean))];
    const groups = new Map();
    (lineage || []).forEach((step) => {
      const label = String(step?.display_label || "").trim();
      if (!label) return;
      const sourceType = String(step?.source_type || "unknown");
      const key = `${sourceType}:${label}`;
      if (!groups.has(key)) groups.set(key, { label, sourceType, sourceIds: new Set() });
      groups.get(key).sourceIds.add(String(step?.source_id || label));
    });
    return [...groups.values()].map((group) => {
      const count = group.sourceIds.size;
      if (group.sourceType === "submitted_evidence") {
        const mappedDocuments = [...new Set([...group.sourceIds].map((sourceId) => filenameByEvidence.get(sourceId)).filter(Boolean))];
        const documents = mappedDocuments.length ? mappedDocuments : attachedDocuments;
        if (documents.length) {
          return {
            label: `${count} nguồn bằng chứng từ ${documents.length} tài liệu hồ sơ`,
            documents,
          };
        }
        return {
          label: count > 1
            ? `${count} nguồn bằng chứng từ hồ sơ doanh nghiệp đã xác nhận`
            : group.label,
          documents: [],
        };
      }
      if (group.sourceType === "team_pack" && count > 1) {
        return { label: `${group.label} (${count} nguồn đối chiếu)`, documents: [] };
      }
      if (count > 1) return { label: `${group.label} (${count} nguồn)`, documents: [] };
      return { label: group.label, documents: [] };
    });
  }

  const artifactTabLabels = {
    finance: "Finance Assessment",
    risk: "Risk Assessment",
    decision: "Tổng hợp quyết định",
  };

  function artifactVersion(artifact) {
    const matched = String(artifact?.artifact_id || "").match(/:v(\d+)$/i);
    return matched ? Number(matched[1]) : null;
  }

  function artifactCitation(report, artifact) {
    if (!artifact?.artifact_id) return null;
    return (report.citations || []).find(
      (citation) => citation.source_type === "agent_artifact" && citation.source_id === artifact.artifact_id
    ) || null;
  }

  function inspectorArtifacts(options = {}) {
    const source = options.artifacts || {};
    return {
      finance: source.finance_assessment || null,
      risk: source.risk_assessment || null,
      decision: source.decision_draft || null,
    };
  }

  function decisionPolicyFromArtifacts(artifacts, fallback) {
    return artifacts?.decision?.policy_evaluation
      || artifacts?.decision?.payload?.decision_policy
      || fallback
      || null;
  }

  function renderArtifactTabs(artifacts) {
    const available = Object.entries(artifacts).filter(([, artifact]) => artifact);
    if (!available.length) return "";
    return `<nav class="decision-report__artifact-tabs" data-decision-artifact-tabs role="tablist" aria-label="Nguồn phân tích">
      ${available.map(([key, artifact]) => {
        const version = artifactVersion(artifact);
        return `<button type="button" role="tab" aria-selected="false" data-decision-detail="artifact:${key}"><strong>${escapeHtml(artifactTabLabels[key])}</strong>${version ? `<span>V${version}</span>` : ""}</button>`;
      }).join("")}
    </nav>`;
  }

  function renderArtifactSources(citation, options) {
    if (!citation) return `<section class="decision-report__artifact-sources"><header><span class="decision-report__label">Nguồn kiểm chứng</span><h4>Lineage chưa có trong báo cáo này</h4></header><p>Artifact vẫn được lưu trong workflow, nhưng báo cáo hiện tại chưa gắn nguồn chi tiết để Founder mở tại đây.</p></section>`;
    const lineage = readableLineage(citation.lineage, options);
    return `<section class="decision-report__artifact-sources">
      <header><span class="decision-report__label">Nguồn kiểm chứng</span><h4>${escapeHtml(businessNarrative(citation.display_label))}</h4></header>
      <ol>${lineage.map((item) => item.documents.length
        ? `<li class="decision-report__source-documents"><details><summary>${escapeHtml(item.label)}</summary><ul>${item.documents.map((filename) => `<li>${escapeHtml(filename)}</li>`).join("")}</ul></details></li>`
        : `<li><span>${escapeHtml(item.label)}</span></li>`).join("") || "<li><span>Nguồn đã được kiểm tra trực tiếp.</span></li>"}</ol>
    </section>`;
  }

  function policyRules(policy, owner) {
    return (policy?.rule_evaluations || []).filter((rule) => rule.owner_agent === owner);
  }

  function renderArtifactRules(rules, title) {
    if (!rules.length) return "";
    return `<section class="decision-report__artifact-rules"><header><span class="decision-report__label">Decision Rules</span><h4>${escapeHtml(title)}</h4></header><div>
      ${rules.map((rule) => `<article class="is-${escapeHtml(rule.status)}"><div><strong>${escapeHtml(rule.rule_id)}</strong><span>${escapeHtml(ruleStatusLabels[rule.status] || rule.status)}</span></div><h5>${escapeHtml(ruleTitle(rule))}</h5><p>${escapeHtml(businessNarrative(rule.rationale))}</p><dl><div><dt>Giá trị</dt><dd>${escapeHtml(ruleValue(rule))}</dd></div><div><dt>Điểm</dt><dd>${rule.score ? `${rule.score}/5` : "Chưa chấm"}</dd></div><div><dt>Đóng góp</dt><dd>${rule.weighted_points === null || rule.weighted_points === undefined ? "Chưa có" : `${Number(rule.weighted_points).toFixed(1)} điểm`}</dd></div></dl></article>`).join("")}
    </div></section>`;
  }

  function financeLimitation(item) {
    const labels = {
      PARTIAL_CONTRACT_SCHEDULE: `Đã có lịch thu–chi cho ${money(item.scheduled_revenue)} trên tổng giá trị hợp đồng ${money(item.contract_value)} (${percent(item.coverage_ratio)}); phần ${money(item.unscheduled_contract_value)} còn lại chưa có lịch.` ,
      UNISSUED_INVOICE_MODELED_FROM_ORDER_DUE_DATE: `${item.invoice_count || 0} hóa đơn chưa phát hành được mô phỏng theo ngày đến hạn của đơn hàng, tổng giá trị ${money(item.invoice_amount)}.`,
      BASELINE_SCOPE_NOT_SEPARATELY_TAGGED: "Team Pack chưa cho biết số dư cuối tháng đã bao gồm hợp đồng này hay chưa, nên Finance kiểm tra cả hai cách tính thay vì tự chọn một cách.",
      ORDER_OUTSIDE_BASELINE_HORIZON: "Có lịch thu–chi nằm ngoài khoảng tháng của bảng dòng tiền nền; phần này được ghi nhận nhưng chưa đưa vào các tháng đang hiển thị.",
      MONTHLY_CLOSING_CASH_SNAPSHOTS: "Số dư cuối kỳ là snapshot do OPC cung cấp. Team Pack không có đủ driver để tái lập số này chỉ từ tiền vào và tiền ra của từng tháng.",
    };
    return labels[item?.code] || businessNarrative(item?.message || "Giới hạn mô hình đã được ghi nhận.");
  }

  function renderFinanceArtifact(artifact, policy, citation, options) {
    if (!artifact) return "";
    const payload = artifact.payload || {};
    const calculation = artifact.calculation || payload.project_cashflow || {};
    const metrics = payload.finance_metrics || {};
    const periods = calculation.periods || [];
    const scenarios = calculation.scenarios || [];
    const provisional = (payload.cashflow_model_status || calculation.calculation_status) === "provisional";
    const assessmentCompleted = payload.assessment_status === "completed";
    const scheduleCoverage = payload.schedule_coverage || {};
    const scheduledRevenue = Math.max(
      Number(scheduleCoverage.scheduled_revenue ?? metrics.contract_value ?? 0)
        - (scheduleCoverage.scheduled_revenue === undefined
          ? Number(calculation.unscheduled_contract_value ?? metrics.unscheduled_contract_value ?? 0)
          : 0),
      0
    );
    const contractValue = scheduleCoverage.contract_value ?? metrics.contract_value;
    const coverage = scheduleCoverage.coverage_ratio ?? calculation.schedule_coverage_ratio ?? metrics.schedule_coverage_ratio;
    const unscheduled = scheduleCoverage.unscheduled_contract_value ?? calculation.unscheduled_contract_value ?? metrics.unscheduled_contract_value;
    return `<section data-decision-detail-panel="artifact:finance" hidden class="decision-report__artifact-panel">
      <header class="decision-report__artifact-head"><div><span class="decision-report__label">Data & Finance Agent</span><h3>Finance Assessment${artifactVersion(artifact) ? ` v${artifactVersion(artifact)}` : ""}</h3></div><span>${assessmentCompleted ? "Đánh giá hoàn tất" : "Đã kiểm chứng"}${provisional ? " · Mô hình còn tạm tính" : ""}</span></header>
      <section class="decision-report__artifact-conclusion"><span class="decision-report__label">Kết luận</span><p>${escapeHtml(businessNarrative(artifact.summary))}</p></section>
      <dl class="decision-report__artifact-metrics"><div><dt>${provisional ? "Khoản thiếu vốn lớn nhất (tạm tính)" : "Khoản thiếu vốn lớn nhất"}</dt><dd>${escapeHtml(money(calculation.peak_funding_gap))}</dd></div><div><dt>Kỳ áp lực nhất</dt><dd>${escapeHtml(calculation.lowest_cash_period)}</dd></div><div><dt>Biên lợi nhuận gộp</dt><dd>${escapeHtml(percent(metrics.gross_margin))}</dd></div><div><dt>Giá trị hợp đồng</dt><dd>${escapeHtml(money(metrics.contract_value))}</dd></div></dl>
      ${provisional ? `<section class="decision-report__artifact-notes"><header><span class="decision-report__label">Mức dữ liệu đã có lịch</span><h4>${escapeHtml(money(scheduledRevenue))} / ${escapeHtml(money(contractValue))} · ${escapeHtml(percent(coverage))}</h4></header><p>Còn ${escapeHtml(money(unscheduled))} chưa có lịch thu–chi. Finance vẫn hoàn tất assessment trên dữ liệu đã xác nhận, nhưng không tự phân bổ phần chưa biết vào các tháng.</p></section>` : ""}
      ${scenarios.length ? `<section class="decision-report__artifact-table"><header><span class="decision-report__label">Các cách tính đã kiểm tra</span><h4>${scenarios.length} cách hiểu hợp lệ từ dữ liệu hiện có</h4></header><div><table><thead><tr><th>Cách tính</th><th>Khoản thiếu vốn lớn nhất</th><th>Kỳ áp lực nhất</th><th>Cách đọc</th></tr></thead><tbody>${scenarios.map((scenario, index) => `<tr><th>${escapeHtml(scenario.title || `Cách tính ${index + 1}`)}</th><td>${escapeHtml(money(scenario.peak_funding_gap))}</td><td>${escapeHtml(scenario.lowest_cash_period)}</td><td>${escapeHtml(businessNarrative(scenario.explanation))}</td></tr>`).join("")}</tbody></table></div></section>` : ""}
      ${periods.length ? (() => {
        const isTeamPackSnapshot = periods.every((period) => period.closing_cash_basis === "team_pack_monthly_snapshot");
        const heading = isTeamPackSnapshot ? "Dòng tiền nền OPC theo kỳ" : "Dòng tiền theo kỳ";
        const note = isTeamPackSnapshot ? "Số dư cuối kỳ là snapshot do OPC cung cấp; không được tái lập từ hai cột thu–chi và không cộng lại các đơn hàng đã đối chiếu." : "";
        const headers = isTeamPackSnapshot
          ? "<th>Kỳ</th><th>Tiền vào dự kiến</th><th>Tiền ra dự kiến</th><th>Số dư cuối kỳ dự kiến</th><th>Thiếu so với dự trữ</th>"
          : "<th>Kỳ</th><th>Tiền vào hợp đồng</th><th>Chi dự án</th><th>Tiền cuối kỳ</th><th>Khoảng vốn cần bù</th>";
        const rows = periods.map((period) => isTeamPackSnapshot
          ? `<tr><th>${escapeHtml(period.period)}</th><td>${escapeHtml(money(period.expected_cash_in))}</td><td>${escapeHtml(money(period.expected_cash_out))}</td><td>${escapeHtml(money(period.closing_cash))}</td><td>${escapeHtml(money(period.reserve_gap))}</td></tr>`
          : `<tr><th>${escapeHtml(period.period)}</th><td>${escapeHtml(money(period.contract_inflow))}</td><td>${escapeHtml(money(period.project_outflow))}</td><td>${escapeHtml(money(period.closing_cash))}</td><td>${escapeHtml(money(period.reserve_gap))}</td></tr>`
        ).join("");
        return `<section class="decision-report__artifact-table"><header><span class="decision-report__label">Project Cashflow Calculator</span><h4>${heading}</h4>${note ? `<p>${note}</p>` : ""}</header><div><table><thead><tr>${headers}</tr></thead><tbody>${rows}</tbody></table></div></section>`;
      })() : ""}
      ${(payload.limitations || []).length ? `<section class="decision-report__artifact-notes"><header><span class="decision-report__label">Giới hạn mô hình</span><h4>Điều Founder cần biết khi đọc kết quả</h4></header><ul>${payload.limitations.map((item) => `<li>${escapeHtml(financeLimitation(item))}</li>`).join("")}</ul></section>` : ""}
      ${(payload.requested_evidence || []).length ? `<section class="decision-report__artifact-notes"><header><span class="decision-report__label">Bằng chứng cần bổ sung</span><h4>Dữ liệu giúp chốt mô hình toàn hợp đồng chính xác hơn</h4></header><ul>${payload.requested_evidence.map((item) => `<li>${escapeHtml(businessNarrative(item.label || item.message))}</li>`).join("")}</ul></section>` : ""}
      ${renderArtifactRules(policyRules(policy, "Data & Finance Agent"), "Các tiêu chí Finance chịu trách nhiệm")}
      ${renderArtifactSources(citation, options)}
    </section>`;
  }

  function renderRiskArtifact(artifact, policy, citation, options) {
    if (!artifact) return "";
    const payload = artifact.payload || {};
    const exposure = payload.contract_exposure || {};
    const capacity = payload.delivery_capacity || {};
    const checkpointLabels = {
      "Founder review required for high or critical risk.": "Founder phải xem xét khi mức rủi ro của hồ sơ ở ngưỡng cao hoặc nghiêm trọng.",
    };
    const checkpoints = (payload.human_checkpoints || []).map((item) => checkpointLabels[item] || businessNarrative(item));
    const rules = (payload.governance_evaluations || []).length
      ? payload.governance_evaluations
      : policyRules(policy, "Risk & Compliance Agent");
    return `<section data-decision-detail-panel="artifact:risk" hidden class="decision-report__artifact-panel">
      <header class="decision-report__artifact-head"><div><span class="decision-report__label">Risk & Compliance Agent</span><h3>Risk Assessment${artifactVersion(artifact) ? ` v${artifactVersion(artifact)}` : ""}</h3></div><span>Đã kiểm chứng</span></header>
      <section class="decision-report__artifact-conclusion"><span class="decision-report__label">Kết luận</span><p>${escapeHtml(businessNarrative(artifact.summary))}</p></section>
      <dl class="decision-report__artifact-metrics"><div><dt>Rủi ro của hồ sơ</dt><dd>${escapeHtml(riskLabels[payload.case_risk_level || payload.risk_level] || payload.case_risk_level || payload.risk_level)}</dd></div><div><dt>Bối cảnh toàn công ty</dt><dd>${escapeHtml(riskLabels[payload.company_context_level] || payload.company_context_level)}</dd></div><div><dt>Penalty exposure</dt><dd>${exposure.penalty_status === "not_evaluable" ? "Chưa đủ dữ liệu" : escapeHtml(money(exposure.penalty_exposure))}</dd></div><div><dt>Capacity shortfall</dt><dd>${capacity.status === "not_evaluable" ? "Chưa đủ dữ liệu" : escapeHtml(capacity.shortfall)}</dd></div></dl>
      ${checkpoints.length ? `<section class="decision-report__artifact-notes"><header><span class="decision-report__label">Human checkpoints</span><h4>Điểm kiểm soát bắt buộc</h4></header><ul>${checkpoints.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>` : ""}
      ${renderArtifactRules(rules, "Các tiêu chí Risk chịu trách nhiệm")}
      ${renderArtifactSources(citation, options)}
    </section>`;
  }

  function renderDecisionArtifact(artifact, policy, artifacts) {
    if (!artifact) return "";
    const payload = artifact.payload || {};
    const recommendation = policy?.recommendation || artifact.recommendation;
    const score = Number(policy?.weighted_score);
    const financeVersion = artifactVersion(artifacts.finance);
    const riskVersion = artifactVersion(artifacts.risk);
    return `<section data-decision-detail-panel="artifact:decision" hidden class="decision-report__artifact-panel">
      <header class="decision-report__artifact-head"><div><span class="decision-report__label">Decision & Partner Agent</span><h3>Cách hệ thống tổng hợp quyết định</h3></div><span>Đã kiểm chứng</span></header>
      <section class="decision-report__artifact-conclusion"><span class="decision-report__label">Kết quả hợp nhất</span><h4>${escapeHtml(recommendationLabels[recommendation] || recommendation)}</h4><p>${escapeHtml(businessNarrative(policy?.rationale || "Decision Agent đã hợp nhất các assessment được kiểm chứng."))}</p></section>
      <dl class="decision-report__artifact-metrics"><div><dt>Điểm tổng hợp</dt><dd>${Number.isFinite(score) ? `${score.toFixed(1)}/100` : "Chưa đủ dữ liệu"}</dd></div><div><dt>Trạng thái</dt><dd>${escapeHtml(dispositionLabels[policy?.disposition] || policy?.disposition)}</dd></div><div><dt>Phương án tài chính</dt><dd>${escapeHtml(payload.partner_recommendation)}</dd></div><div><dt>Founder approval</dt><dd>${policy?.founder_approval_required ? "Bắt buộc" : "Không bắt buộc"}</dd></div></dl>
      <section class="decision-report__artifact-handoffs"><header><span class="decision-report__label">Assessment đầu vào</span><h4>Chuỗi bàn giao đã được xác nhận</h4></header><ol><li>Finance Assessment${financeVersion ? ` v${financeVersion}` : ""}</li><li>Risk Assessment${riskVersion ? ` v${riskVersion}` : ""}</li><li>Decision Draft${artifactVersion(artifact) ? ` v${artifactVersion(artifact)}` : ""}</li><li>Decision Report</li></ol></section>
      ${(payload.required_actions || []).length ? `<section class="decision-report__artifact-notes"><header><span class="decision-report__label">Điều kiện và hành động</span><h4>Những việc cần xử lý trước khi thực hiện</h4></header><ul>${payload.required_actions.map((item) => `<li>${escapeHtml(businessNarrative(item))}</li>`).join("")}</ul></section>` : ""}
      ${renderArtifactRules(policyRules(policy, "Decision & Partner Agent"), "Tiêu chí Decision chịu trách nhiệm")}
      ${renderOptionComparison(policy)}
    </section>`;
  }

  function renderDrawer(report, view, policy, citationOrder, options = {}) {
    const artifacts = inspectorArtifacts(options);
    const resolvedPolicy = decisionPolicyFromArtifacts(artifacts, policy);
    return `
      <aside class="decision-report__drawer" data-decision-detail-drawer hidden data-mode="detail" aria-labelledby="decision-detail-title" tabindex="-1">
        <div class="decision-report__drawer-head">
          <div>
            <span class="decision-report__label">Decision detail</span>
            <h3 id="decision-detail-title" data-decision-detail-title>Thông tin chi tiết</h3>
          </div>
          <button type="button" data-decision-detail-close aria-label="Đóng chi tiết">Đóng</button>
        </div>
        ${renderArtifactTabs(artifacts)}
        <div class="decision-report__drawer-body">
          <section data-decision-detail-panel="score" hidden>${renderRuleScorecard(policy, citationOrder, { showConfidenceDetail: Boolean((report.confidence_factors || []).length), versionImpacts: options.versionImpacts || [] })}</section>
          <section data-decision-detail-panel="options" hidden>${renderOptionComparison(policy)}</section>
          <section data-decision-detail-panel="report" hidden>
            <div class="decision-report__rationale"><header><span class="decision-report__label">Báo cáo của Decision Agent</span><h3>Căn cứ phía sau khuyến nghị</h3><p>Mỗi nhận định giữ nguồn truy vết để Founder kiểm tra.</p></header><p class="decision-report__executive-rationale">${escapeHtml(businessNarrative(report.executive_rationale))}</p><div class="decision-report__sections">${renderSections(report, citationOrder)}</div></div>
          </section>
          <section data-decision-detail-panel="partners" hidden>${renderPartnerCandidates(view, citationOrder)}</section>
          <section data-decision-detail-panel="confidence" hidden>${renderConfidence(report, citationOrder, policy)}</section>
          ${renderFinanceArtifact(artifacts.finance, resolvedPolicy, artifactCitation(report, artifacts.finance), options)}
          ${renderRiskArtifact(artifacts.risk, resolvedPolicy, artifactCitation(report, artifacts.risk), options)}
          ${renderDecisionArtifact(artifacts.decision, resolvedPolicy, artifacts)}
        ${(report.citations || [])
          .map(
            (citation, index) => `
              <section data-decision-detail-panel="citation:${escapeHtml(
                citation.citation_id
              )}" ${citation.source_type === "agent_artifact" && Object.values(artifacts).some((artifact) => artifact?.artifact_id === citation.source_id) ? `data-decision-artifact-target="artifact:${citation.source_id.includes(":finance:") ? "finance" : citation.source_id.includes(":risk:") ? "risk" : "decision"}"` : ""} hidden class="decision-report__source-detail">
                <strong>[${index + 1}] ${escapeHtml(businessNarrative(citation.display_label))}</strong>
                <ol>
                  ${readableLineage(citation.lineage, options)
                    .map((item) => item.documents.length
                      ? `<li class="decision-report__source-documents"><details><summary>${escapeHtml(item.label)}</summary><ul>${item.documents.map((filename) => `<li>${escapeHtml(filename)}</li>`).join("")}</ul></details></li>`
                      : `<li><span>${escapeHtml(item.label)}</span></li>`)
                    .join("") || "<li><span>Nguồn đã được kiểm tra trực tiếp.</span></li>"}
                </ol>
              </section>
            `
          )
          .join("")}
        </div>
      </aside>
    `;
  }

  function render(report, comparison = null, options = {}) {
    if (!report) return "";
    const citationOrder = (report.citations || []).map((item) => item.citation_id);
    const view = dashboardView(report);
    const policy = policyEvaluation(report, view);
    const versionImpacts = comparison?.rule_version_impacts || [];
    return `
      <div class="decision-report" data-decision-report>
        <div class="decision-report__top">
          ${renderVersionTabs(
            options.versions,
            options.selectedVersion || report.decision_version
          )}
          <section class="decision-report__recommendation" aria-labelledby="decision-recommendation-title">
            <div class="decision-report__recommendation-meta"><span class="decision-report__label">Khuyến nghị sau quy trình đánh giá</span><small>Decision Report · V${escapeHtml(report.decision_version)}</small></div>
            <div class="decision-report__recommendation-copy"><h3 id="decision-recommendation-title">${escapeHtml(
              recommendationLabels[report.recommendation] || report.recommendation
            )}</h3></div>
            ${renderScoreHero(policy, citationOrder)}
          </section>
          ${renderMetricStrip(view, citationOrder)}
          ${renderChanges(report, citationOrder)}
          ${renderComparison(comparison, citationOrder)}
        </div>
        <div class="decision-report__layout">
          <main class="decision-report__main">
            ${renderPrimaryVisual(view, policy, citationOrder, report.recommendation, versionImpacts)}
            ${renderDetailNavigation(view, report, options.artifacts || {})}
          </main>
          <aside class="decision-report__rail">
            ${renderPartnerOption(report, citationOrder)}
            ${options.actionsMarkup || ""}
          </aside>
        </div>
        ${renderDrawer(report, view, policy, citationOrder, { ...options, versionImpacts })}
      </div>
    `;
  }

  function bind(root = document) {
    const report = root.querySelector("[data-decision-report]");
    if (!report) return;
    const drawer = report.querySelector("[data-decision-detail-drawer]");
    const drawerTitle = report.querySelector("[data-decision-detail-title]");
    const titles = {
      score: "Điểm đánh giá và 7 tiêu chí",
      options: "So sánh các phương án",
      report: "Báo cáo đầy đủ từ Decision Agent",
      partners: "Phương án tài chính và đối tác",
      confidence: "Cơ sở chấm RR-006",
    };
    const openDetail = (key) => {
      if (!drawer) return;
      if (window.liveState) window.liveState.decisionDrawerOpen = key;
      const requestedPanel = [...report.querySelectorAll("[data-decision-detail-panel]")]
        .find((panel) => panel.dataset.decisionDetailPanel === key);
      const resolvedKey = requestedPanel?.dataset.decisionArtifactTarget || key;
      report.querySelectorAll("[data-decision-detail-panel]").forEach((panel) => {
        panel.hidden = panel.dataset.decisionDetailPanel !== resolvedKey;
      });
      report.querySelectorAll("[data-decision-artifact-tabs] [role='tab']").forEach((tab) => {
        tab.setAttribute("aria-selected", String(tab.dataset.decisionDetail === resolvedKey));
      });
      drawer.dataset.mode = resolvedKey.startsWith("artifact:") ? "artifact" : "detail";
      if (drawerTitle) drawerTitle.textContent = resolvedKey.startsWith("artifact:") ? "Nguồn phân tích" : key.startsWith("citation:") ? "Căn cứ cho nhận định" : (titles[key] || "Thông tin chi tiết");
      drawer.hidden = false;
      drawer.focus();
    };
    report.querySelectorAll("[data-decision-detail]").forEach((button) => {
      button.addEventListener("click", () => openDetail(button.dataset.decisionDetail));
    });
    report.querySelectorAll("[data-decision-citation]").forEach((button) => {
      button.addEventListener("click", () => {
        openDetail(`citation:${button.dataset.decisionCitation}`);
      });
    });
    report.querySelectorAll(".decision-report__chart-wrap").forEach((chart) => {
      const tooltip = chart.querySelector("[data-cashflow-tooltip]");
      if (!tooltip) return;
      const period = tooltip.querySelector("[data-cashflow-tooltip-period]");
      const closing = tooltip.querySelector("[data-cashflow-tooltip-closing]");
      const gap = tooltip.querySelector("[data-cashflow-tooltip-gap]");
      const cashIn = tooltip.querySelector("[data-cashflow-tooltip-in]");
      const cashOut = tooltip.querySelector("[data-cashflow-tooltip-out]");
      const reserve = tooltip.querySelector("[data-cashflow-tooltip-reserve]");
      const cashInRow = tooltip.querySelector("[data-cashflow-tooltip-in-row]");
      const cashOutRow = tooltip.querySelector("[data-cashflow-tooltip-out-row]");
      const reserveRow = tooltip.querySelector("[data-cashflow-tooltip-reserve-row]");
      const clearActive = () => {
        chart.querySelectorAll("[data-cashflow-index].is-active").forEach((mark) => mark.classList.remove("is-active"));
      };
      const hideTooltip = () => {
        tooltip.hidden = true;
        clearActive();
      };
      const showTooltip = (target) => {
        const index = target.dataset.cashflowIndex;
        clearActive();
        chart.querySelectorAll(`[data-cashflow-index="${index}"]`).forEach((mark) => mark.classList.add("is-active"));
        if (period) period.textContent = target.dataset.period || "";
        if (closing) closing.textContent = money(Number(target.dataset.closingCash));
        if (gap) gap.textContent = money(Number(target.dataset.reserveGap));
        const setOptionalValue = (row, output, raw) => {
          const value = raw === undefined || raw === "" ? null : Number(raw);
          const available = value !== null && Number.isFinite(value);
          if (row) row.hidden = !available;
          if (output) output.textContent = available ? money(value) : "";
        };
        setOptionalValue(cashInRow, cashIn, target.dataset.expectedCashIn);
        setOptionalValue(cashOutRow, cashOut, target.dataset.expectedCashOut);
        setOptionalValue(reserveRow, reserve, target.dataset.reserveMinimum);
        tooltip.hidden = false;
        const chartBox = chart.getBoundingClientRect();
        const targetBox = target.getBoundingClientRect();
        const tooltipBox = tooltip.getBoundingClientRect();
        const desired = targetBox.left + targetBox.width / 2 - chartBox.left;
        const half = tooltipBox.width / 2;
        const clamped = Math.max(half + 8, Math.min(chartBox.width - half - 8, desired));
        tooltip.style.left = `${clamped}px`;
      };
      chart.querySelectorAll("[data-cashflow-point]").forEach((target) => {
        target.addEventListener("mouseenter", () => showTooltip(target));
        target.addEventListener("mouseleave", hideTooltip);
        target.addEventListener("focus", () => showTooltip(target));
        target.addEventListener("blur", hideTooltip);
      });
    });
    report
      .querySelector("[data-decision-detail-close]")
      ?.addEventListener("click", () => {
        drawer.hidden = true;
        if (window.liveState) window.liveState.decisionDrawerOpen = "";
        if (typeof window.renderRoom === "function") window.renderRoom();
      });
    report.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && drawer && !drawer.hidden) {
        drawer.hidden = true;
        if (window.liveState) window.liveState.decisionDrawerOpen = "";
      }
    });
    report.querySelectorAll("[data-decision-report-version]").forEach((button) => {
      button.addEventListener("click", () => {
        const version = Number(button.dataset.decisionReportVersion);
        if (!Number.isFinite(version)) return;
        const context =
          typeof window.OPCMISRoomContext === "function"
            ? window.OPCMISRoomContext()
            : null;
        context?.actions?.selectDecisionReportVersion?.(version);
      });
    });
  }

  window.OPCMISDecisionReport = { render, bind };
})();
