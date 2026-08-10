(function registerOverviewRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});

  const safeText = (value, fallback = "Chưa có dữ liệu") => {
    if (value === null || value === undefined || value === "") return fallback;
    return String(value);
  };

  const businessText = (value) => {
    const replacements = {
      "Confirm funding coverage for the projected cash gap before execution.":
        "Xác nhận nguồn vốn bù đắp khoảng thiếu hụt dòng tiền trước khi thực hiện.",
      "Founder review is required before any execution or external submission.":
        "Founder phải xem xét trước khi thực hiện hoặc gửi thông tin ra bên ngoài.",
      "Resolve or explicitly accept the cited risk-rule exceptions.":
        "Khắc phục hoặc chấp nhận rõ các ngoại lệ theo quy tắc rủi ro được trích dẫn.",
    };
    const localized = Object.entries(replacements).reduce(
      (current, [source, label]) => current.replaceAll(source, label),
      safeText(value),
    );
    return localized
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/__([^_]+)__/g, "$1");
  };

  const escapeHtml = (value, fallback = "Chưa có dữ liệu") =>
    safeText(value, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  const firstValue = (...values) => values.find((value) => value !== null && value !== undefined && value !== "");

  function payloadFor(record) {
    return record?.latest_run?.result_payload || record?.latest_run?.payload || record?.payload || null;
  }

  function caseIdFor(record, payload = payloadFor(record)) {
    return safeText(
      firstValue(
        record?.case_submission_id,
        record?.case_id,
        payload?.meta?.case_id,
        record?.latest_run?.case_id,
        record?.latest_run?.run_id
      ),
      ""
    );
  }

  function runIdFor(record, context) {
    return safeText(firstValue(record?.latest_run?.run_id, context?.selectedRunId), "");
  }

  function recordKey(record, context) {
    return caseIdFor(record) || runIdFor(record, context);
  }

  function sameCase(left, right) {
    const leftId = caseIdFor(left);
    const rightId = caseIdFor(right);
    if (leftId && rightId && leftId === rightId) return true;
    return Boolean(left?.latest_run?.run_id && left?.latest_run?.run_id === right?.latest_run?.run_id);
  }

  function recordsFromContext(context) {
    const source = Array.isArray(context?.cases) ? context.cases : [];
    const records = [];
    source.forEach((record, sourceIndex) => {
      if (!record || records.some((item) => sameCase(item.record, record))) return;
      records.push({ record: { ...record }, sourceIndex });
    });

    const payload = context?.dashboardPayload;
    if (payload) {
      const selectedCaseId = safeText(context?.selectedCaseId, "");
      const persistedSelection = records.find(({ record }) =>
        [record?.case_submission_id, record?.case_id].filter(Boolean).includes(selectedCaseId)
      );
      const activeRecord = {
        case_submission_id: persistedSelection?.record?.case_submission_id,
        case_id: firstValue(
          persistedSelection?.record?.case_id,
          persistedSelection?.record?.case_submission_id,
          payload?.meta?.case_id
        ),
        case_title: firstValue(persistedSelection?.record?.case_title, payload?.meta?.case_id),
        latest_run: {
          run_id: context?.selectedRunId || "",
          result_payload: payload,
        },
      };
      const existing = persistedSelection || records.find((item) => sameCase(item.record, activeRecord));
      if (existing) {
        existing.record = {
          ...existing.record,
          latest_run: {
            ...(existing.record.latest_run || {}),
            run_id: firstValue(activeRecord.latest_run.run_id, existing.record.latest_run?.run_id),
            result_payload: payload,
          },
        };
      } else {
        records.unshift({ record: activeRecord, sourceIndex: -1 });
      }
    }

    return records;
  }

  function statusKeyFor(record) {
    const payload = payloadFor(record);
    const approval = payload?.status?.approval_status;
    if (["approved", "approved_with_conditions"].includes(approval)) return "approved";
    if (["rejected", "rejected_by_founder"].includes(approval)) return "rejected";
    if (approval === "pending_founder_approval") return "approval_pending";
    const status = firstValue(
      payload?.status?.dashboard_status,
      record?.expected_terminal_state,
      record?.latest_run?.run_status,
      record?.current_status,
      record?.case_status
    );
    if (["processing", "running"].includes(status)) return "running";
    if (["created", "security_review_required", "intake_review_required", "intake_confirmed"].includes(status)) return "need_more_data";
    if (["need_more_data", "approval_pending", "decision_ready", "failed", "blocked", "not_matched"].includes(status)) return status;
    return status || "unknown";
  }

  function statusLabelFor(record) {
    if (typeof window.overviewStatus === "function") return window.overviewStatus(record);
    switch (statusKeyFor(record)) {
      case "running":
      case "processing":
        return "Đang phân tích";
      case "need_more_data":
        return "Cần bổ sung dữ liệu";
      case "approval_pending":
        return "Chờ Founder phê duyệt";
      case "decision_ready":
        return "Đã xử lý";
      case "approved":
        return "Đã duyệt";
      case "rejected":
        return "Đã từ chối";
      case "failed":
      case "blocked":
        return "Lỗi xử lý";
      case "created":
      case "not_matched":
        return "Cần bổ sung dữ liệu";
      default:
        return typeof window.businessStateLabel === "function"
          ? window.businessStateLabel(statusKeyFor(record))
          : "Cần bổ sung dữ liệu";
    }
  }

  function statusTone(statusKey) {
    if (["approved", "decision_ready"].includes(statusKey)) return "good";
    if (["running", "processing", "approval_pending"].includes(statusKey)) return "warning";
    if (["need_more_data", "failed", "blocked", "rejected", "not_matched"].includes(statusKey)) return "danger";
    return "neutral";
  }

  function formattedDate(value) {
    if (typeof window.formatOverviewDate === "function") return window.formatOverviewDate(value);
    if (!value) return "Chưa cập nhật";
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? safeText(value)
      : new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).format(date);
  }

  function updatedAtFor(record) {
    return firstValue(
      record?.latest_run?.finished_at,
      record?.latest_run?.started_at,
      record?.created_at,
      payloadFor(record)?.meta?.generated_at
    );
  }

  function customerOrOpportunityFor(record) {
    const payload = payloadFor(record);
    const entities = payload?.zone_input_data?.matched_entities || {};
    const customer = firstValue(entities.customer?.customer_name, entities.customer?.customer_id, record?.customer_hint);
    const scope = firstValue(
      entities.contract?.contract_id,
      entities.opportunity?.opportunity_id,
      payload?.meta?.request_type,
      record?.opportunity_id
    );
    return [customer, scope].filter(Boolean).join(" · ") || "Chưa có thông tin đối chiếu";
  }

  function titleFor(record) {
    const payload = payloadFor(record);
    return firstValue(record?.case_title, record?.label, payload?.meta?.case_id, caseIdFor(record)) || "Hồ sơ chưa đặt tên";
  }

  function recommendationFor(record) {
    const payload = payloadFor(record);
    if (payload && typeof window.payloadHeadline === "function") return window.payloadHeadline(payload);
    if (payload?.status?.recommended_decision) return typeof window.decisionLabel === "function"
      ? window.decisionLabel(payload.status.recommended_decision)
      : safeText(payload.status.recommended_decision);
    return "Chờ kết quả phân tích";
  }

  function valueOrMissing(value, formatter = (item) => safeText(item)) {
    if (value === null || value === undefined || value === "") return "Chưa có";
    return formatter(value);
  }

  function money(value) {
    if (value === null || value === undefined || value === "") {
      return "Chưa đủ dữ liệu để ước tính";
    }
    const formatted = typeof window.formatMoney === "function" ? window.formatMoney(value) : safeText(value);
    return formatted === "N/A" ? "Chưa có" : formatted;
  }

  function percent(value) {
    if (value === null || value === undefined || value === "") return "Chưa có";
    const number = Number(value);
    if (Number.isNaN(number)) return safeText(value);
    return `${Math.round(number <= 1 ? number * 100 : number)}%`;
  }

  function confidence(value) {
    if (typeof window.confidenceLabel === "function") return window.confidenceLabel(value);
    return { high: "Cao", medium: "Trung bình", low: "Thấp" }[value] || valueOrMissing(value);
  }

  function selectedRecord(records, context) {
    const selectedId = safeText(context?.selectedCaseId, "");
    const selectedRun = safeText(context?.selectedRunId, "");
    return records.find(({ record }) => {
      const payload = payloadFor(record);
      return [caseIdFor(record, payload), record?.latest_run?.run_id, payload?.meta?.case_id].includes(selectedId)
        || (selectedRun && record?.latest_run?.run_id === selectedRun);
    }) || null;
  }

  function reasonsFor(payload) {
    const card = payload?.zone_decision_dashboard?.decision_card || {};
    const gate = payload?.zone_input_data?.data_health || {};
    const candidates = [
      ...(Array.isArray(card.top_reasons) ? card.top_reasons : []),
      ...(Array.isArray(card.risk_notes) ? card.risk_notes : []),
      ...(Array.isArray(gate.missing_evidence) ? gate.missing_evidence : []),
      ...(Array.isArray(gate.match_issues) ? gate.match_issues : []),
    ];
    return [...new Set(candidates.filter(Boolean).map((item) => safeText(item)))].slice(0, 3);
  }

  function partnersFor(payload, hasFundingNeed) {
    if (!hasFundingNeed) return [];
    const options = payload?.zone_decision_dashboard?.partner_options;
    return Array.isArray(options) ? options.slice(0, 2) : [];
  }

  function protectionFor(payload) {
    const decision = payload?.zone_decision_dashboard || {};
    const approval = decision.approval_panel || {};
    const riskAgent = payload?.zone_agent_workflow?.agents?.find((agent) => Array.isArray(agent.risk_flags) && agent.risk_flags.length);
    return firstValue(
      approval.approval_conditions?.[0],
      decision.decision_card?.required_actions?.[0],
      riskAgent?.risk_flags?.[0]
    );
  }

  function founderGateState(payload) {
    const approval = payload?.zone_decision_dashboard?.approval_panel || {};
    const approvalStatus = firstValue(approval.approval_status, payload?.status?.approval_status);
    const terminalState = firstValue(payload?.status?.terminal_state, payload?.status?.dashboard_status);
    const pending = approvalStatus === "pending_founder_approval"
      || (!approvalStatus && terminalState === "approval_pending");
    const revisionRequested = approvalStatus === "revision_requested";
    const completed = terminalState === "decision_ready" && ["approved", "approved_with_conditions"].includes(approvalStatus);
    const wasTriggered = Boolean(
      approval.requires_human_approval ||
      pending ||
      completed ||
      approval.founder_action ||
      approval.human_approval_id
    );
    return {
      approval,
      pending,
      completed,
      revisionRequested,
      wasTriggered,
      label: pending
        ? "Chờ Founder phê duyệt"
        : revisionRequested
          ? "Đang đánh giá lại theo yêu cầu"
          : completed
            ? "Founder đã phê duyệt"
            : "Đã hoàn tất phê duyệt",
      tone: pending || revisionRequested ? "warning" : "success",
    };
  }

  function isFounderGateRequired(payload) {
    return founderGateState(payload).wasTriggered;
  }

  function founderChecksFor(payload) {
    const approval = payload?.zone_decision_dashboard?.approval_panel || {};
    const decision = payload?.zone_decision_dashboard || {};
    const riskAgent = payload?.zone_agent_workflow?.agents?.find((agent) => Array.isArray(agent.risk_flags) && agent.risk_flags.length);
    return [...new Set([
      ...(Array.isArray(approval.approval_reason) ? approval.approval_reason : []),
      ...(Array.isArray(approval.approval_reason_codes) ? approval.approval_reason_codes : []),
      ...(Array.isArray(decision.recommended_actions) ? decision.recommended_actions : []),
      ...(riskAgent?.risk_flags || []),
    ].filter(Boolean).map((item) => safeText(item)))].slice(0, 3);
  }

  function renderLoading() {
    return `<section class="overview-room-root" aria-busy="true"><div class="overview-kpis" aria-label="Đang tải chỉ số">${[1, 2, 3, 4, 5].map(() => '<div class="overview-kpi overview-skeleton" aria-hidden="true"></div>').join("")}</div><div class="overview-panel overview-skeleton overview-case-skeleton" aria-hidden="true"></div></section>`;
  }

  function renderError(context) {
    return `<section class="overview-room-root" data-overview-root data-overview-state="error"><div class="overview-state-card overview-state-error"><span class="overview-state-icon">!</span><div><h2>Không thể tải danh mục hồ sơ</h2><p>${escapeHtml(context?.error, "Dữ liệu hồ sơ chưa sẵn sàng.")}</p><button class="overview-button overview-button-primary" type="button" data-overview-retry>Thử tải lại</button></div></div></section>`;
  }

  function canCreateCase(context) {
    return safeText(context?.currentUser?.role, "").toLowerCase() !== "judge_viewer";
  }

  function canDeleteCase(context) {
    return safeText(context?.currentUser?.role, "").toLowerCase() === "admin";
  }

  function hideCreateCaseActions(markup, context) {
    if (canCreateCase(context)) return markup;
    return markup.replace(/<button[^>]*data-overview-new-case[^>]*>[\s\S]*?<\/button>/g, "");
  }

  function renderEmpty(context) {
    return `<section class="overview-room-root" data-overview-root data-overview-state="empty"><div class="overview-state-card"><span class="overview-state-icon">+</span><div><h2>Chưa có hồ sơ</h2><p style="margin-bottom: 20px;">Tạo hồ sơ đầu tiên và tải toàn bộ tài liệu liên quan để OpenAI chuẩn hóa.</p><button class="overview-button overview-button-primary" type="button" data-overview-new-case>+ Tạo hồ sơ mới</button></div></div></section>`;
  }

  function renderKpis(records) {
    const statuses = records.map(({ record }) => statusKeyFor(record));
    const processed = statuses.filter((status) => ["approved", "decision_ready", "rejected"].includes(status)).length;
    const pending = statuses.filter((status) => status === "approval_pending").length;
    const running = statuses.filter((status) => ["running", "processing"].includes(status)).length;
    const moreData = statuses.filter((status) => ["need_more_data", "not_matched", "created", "security_review_required", "intake_review_required", "intake_confirmed"].includes(status)).length;
    const items = [
      ["Tổng hồ sơ", records.length, "Danh mục đã lưu", "neutral"],
      ["Đã xử lý", processed, "Có quyết định hoặc đã được xử lý", "good"],
      ["Chờ Founder phê duyệt", pending, "Đang ở Founder Gate", "warning"],
      ["Đang xử lý", running, "Workflow đang hoạt động", "neutral"],
      ["Cần bổ sung dữ liệu", moreData, "Đang thiếu bằng chứng", "danger"],
    ];
    return `<section class="overview-kpis" aria-label="Chỉ số hồ sơ">${items.map(([label, value, note, tone]) => `<div class="overview-kpi ${tone}" data-overview-kpi="${tone}"><span class="overview-kpi-label">${label}</span><strong>${value}</strong><small>${note}</small></div>`).join("")}</section>`;
  }

  function renderCaseRows(records, context) {
    return records.map(({ record, sourceIndex }) => {
      const payload = payloadFor(record);
      const statusKey = statusKeyFor(record);
      const status = statusLabelFor(record);
      const selected = selectedRecord(records, context)?.record === record;
      const caseId = caseIdFor(record, payload);
      const deletingBlocked = ["running", "processing"].includes(statusKey);
      const deleteAction = canDeleteCase(context)
        ? `<div class="overview-case-management" data-overview-navigation><button class="overview-case-delete-action" type="button" data-overview-delete-case data-case-id="${escapeHtml(caseId, "")}" data-case-title="${escapeHtml(titleFor(record), "")}"${deletingBlocked ? " disabled title=\"Không thể xóa khi workflow đang chạy.\"" : ""}>Xóa hồ sơ</button></div>`
        : "";
      return `<div class="overview-case-row${selected ? " is-selected" : ""}${canDeleteCase(context) ? " has-management" : ""}" data-overview-row data-case-id="${escapeHtml(caseId, "")}" data-run-id="${escapeHtml(record?.latest_run?.run_id, "")}" data-status="${escapeHtml(statusKey, "unknown")}" data-search="${escapeHtml(`${titleFor(record)} ${customerOrOpportunityFor(record)} ${caseId} ${recommendationFor(record)}`, "")}" role="button" tabindex="0" aria-current="${selected ? "true" : "false"}">
        <div class="overview-case-main"><strong>${escapeHtml(caseId || titleFor(record))}</strong><span>${escapeHtml(titleFor(record))}</span></div>
        <div class="overview-case-subject">${escapeHtml(customerOrOpportunityFor(record))}</div>
        <div class="overview-case-updated">${escapeHtml(formattedDate(updatedAtFor(record)))}</div>
        <div><span class="overview-status overview-status-${statusTone(statusKey)}">${escapeHtml(status)}</span></div>
        <div class="overview-case-recommendation">${escapeHtml(recommendationFor(record))}</div>
        <div class="overview-case-actions" data-overview-navigation>
          <button class="overview-inline-action" type="button" data-overview-room="input" data-case-id="${escapeHtml(caseId, "")}">${statusKey === "need_more_data" ? "Bổ sung dữ liệu" : "Xem dữ liệu"}</button>
          <button class="overview-inline-action" type="button" data-overview-room="agents" data-case-id="${escapeHtml(caseId, "")}" data-run-id="${escapeHtml(record?.latest_run?.run_id, "")}">Xem tiến trình</button>
        </div>
        ${deleteAction}
        <span class="overview-source-index" data-source-index="${sourceIndex}"></span>
      </div>`;
    }).join("");
  }

  function renderDeleteModal(context) {
    if (!canDeleteCase(context)) return "";
    return `<div class="overview-delete-modal" data-overview-delete-modal hidden><div class="overview-delete-dialog" role="dialog" aria-modal="true" aria-labelledby="overview-delete-title"><span class="overview-eyebrow">Dọn dữ liệu demo</span><h2 id="overview-delete-title">Xóa hồ sơ?</h2><p data-overview-delete-target></p><p class="overview-delete-warning">Tài liệu tải lên, bản trích xuất, Security Review, run, Decision Card và log của hồ sơ này sẽ không còn hiển thị trên Dashboard.</p><div class="overview-delete-actions"><button class="overview-button overview-button-secondary" type="button" data-overview-cancel-delete>Hủy</button><button class="overview-button overview-button-danger" type="button" data-overview-confirm-delete>Xóa hồ sơ</button></div></div></div>`;
  }

  function renderCaseList(records, context) {
    if (!records.length) {
      return `<section class="overview-panel overview-case-panel" aria-labelledby="overview-case-list-title">
        <div class="overview-panel-heading">
          <div>
            <span class="overview-eyebrow">Danh mục hồ sơ</span>
            <h2 id="overview-case-list-title">Hồ sơ gần đây</h2>
            <p>Danh sách hồ sơ đã lưu trong hệ thống.</p>
          </div>
          <div class="overview-panel-actions"><span class="overview-count" data-overview-count>0 hồ sơ</span><button class="overview-button overview-button-primary overview-new-case" type="button" data-overview-new-case>+ Tạo hồ sơ mới</button></div>
        </div>
        <div class="overview-case-table" role="table" aria-label="Danh sách hồ sơ" style="border: 1px dashed var(--border-color, #e2e8f0); border-radius: 8px; padding: 40px 20px; text-align: center;">
          <p style="color: var(--muted-color, #64748b); margin-bottom: 20px; font-size: 16px; font-weight: 500;">Chưa có hồ sơ nào được tiếp nhận</p>
          <button class="overview-button overview-button-primary" type="button" data-overview-new-case>+ Tạo hồ sơ mới</button>
        </div>
      </section>`;
    }
    const managementHeader = canDeleteCase(context) ? "<span>Quản lý</span>" : "";
    return `<section class="overview-panel overview-case-panel" aria-labelledby="overview-case-list-title"><div class="overview-panel-heading"><div><span class="overview-eyebrow">Danh mục hồ sơ</span><h2 id="overview-case-list-title">Hồ sơ gần đây</h2><p>Danh sách hồ sơ đã lưu trong hệ thống.</p></div><div class="overview-panel-actions"><span class="overview-count" data-overview-count>${records.length} hồ sơ</span><button class="overview-button overview-button-primary overview-new-case" type="button" data-overview-new-case>+ Tạo hồ sơ mới</button></div></div><div class="overview-toolbar"><label class="overview-search"><span>Tìm hồ sơ</span><input type="search" data-overview-search placeholder="Mã hồ sơ, khách hàng hoặc cơ hội" /></label><label class="overview-filter"><span>Trạng thái</span><select data-overview-filter><option value="all">Tất cả trạng thái</option><option value="running">Đang phân tích</option><option value="need_more_data">Cần bổ sung dữ liệu</option><option value="approval_pending">Chờ Founder phê duyệt</option><option value="decision_ready">Đã xử lý</option><option value="approved">Đã duyệt</option><option value="rejected">Đã từ chối</option><option value="failed">Lỗi xử lý</option></select></label></div><div class="overview-case-table" role="table" aria-label="Danh sách hồ sơ"><div class="overview-case-header${canDeleteCase(context) ? " has-management" : ""}" role="row"><span>Hồ sơ</span><span>Khách hàng / cơ hội</span><span>Cập nhật</span><span>Trạng thái</span><span>Khuyến nghị</span><span>Thao tác</span>${managementHeader}</div><div class="overview-case-list" data-overview-list>${renderCaseRows(records, context)}</div><p class="overview-filter-empty" data-overview-filter-empty hidden>Không có hồ sơ phù hợp với bộ lọc hiện tại.</p></div></section>`;
  }

  function renderDecisionBoard(selected, context) {
    const payload = selected ? payloadFor(selected.record) : null;
    if (!selected || !payload) return `<section class="overview-panel overview-decision-board overview-decision-empty" id="decision-board"><span class="overview-eyebrow">Decision Board</span><p>Chọn một hồ sơ để xem quyết định chi tiết.</p></section>`;

    const card = payload.zone_decision_dashboard?.decision_card || {};
    const decision = payload.zone_decision_dashboard || {};
    const agents = payload.zone_agent_workflow?.agents || [];
    const finance = agents.find((agent) => agent.funding_need !== null && agent.funding_need !== undefined);
    const risk = agents.find((agent) => agent.risk_level !== null && agent.risk_level !== undefined);
    const gate = payload.zone_input_data?.data_health?.evidence_gate_result || {};
    const statusKey = statusKeyFor(selected.record);
    const reasons = reasonsFor(payload);
    const partners = partnersFor(payload, Boolean(finance));
    const protection = protectionFor(payload);
    const approval = decision.approval_panel || {};
    const structuredReport = decision.decision_report;
    const confidenceBasis = firstValue(
      structuredReport?.confidence_basis,
      card.confidence_basis,
      "Chưa có cơ sở đánh giá mức chắc chắn."
    );
    const confidenceScore = Number.isFinite(Number(card.confidence_score))
      ? `${Math.round(Number(card.confidence_score))}%`
      : confidence(card.confidence);
    const founderChecks = structuredReport
      ? [...new Set([
        ...(Array.isArray(approval.approval_conditions) ? approval.approval_conditions : []),
        ...(Array.isArray(decision.recommended_actions) ? decision.recommended_actions : []),
      ].filter(Boolean).map((item) => businessText(item)))].slice(0, 3)
      : founderChecksFor(payload);
    const founderGate = founderGateState(payload);
    const gateRequired = founderGate.wasTriggered;
    const admin = context?.currentUser?.role === "admin";
    const headline = typeof window.payloadHeadline === "function" ? window.payloadHeadline(payload) : recommendationFor(selected.record);
    const workflowState = firstValue(
      payload?.status?.terminal_state,
      payload?.status?.dashboard_status,
      statusKey
    );
    const workflowLabel = typeof window.humanize === "function"
      ? window.humanize(workflowState)
      : statusLabelFor(selected.record);
    const explanation = typeof window.decisionExplanation === "function" ? window.decisionExplanation(payload) : "Khuyến nghị được tổng hợp từ dữ liệu và bằng chứng đã ghi nhận.";
    const reasonMarkup = reasons.length
      ? reasons.map((reason) => `<li>${escapeHtml(reason)}</li>`).join("")
      : `<li class="overview-list-empty">Chưa có căn cứ được backend ghi nhận.</li>`;
    const partnerMarkup = partners.length
      ? partners.map((partner) => `<li><strong>${escapeHtml(firstValue(partner.product_name, partner.product_type, "Phương án tài chính"))}</strong><span>${escapeHtml(firstValue(partner.bank, partner.partner_name, "Chưa có đối tác"))}${firstValue(partner.limit, partner.amount, partner.scale) ? ` · ${escapeHtml(money(firstValue(partner.limit, partner.amount, partner.scale)))}` : ""}</span></li>`).join("")
      : `<li>${finance ? "Chưa có phương án đối tác được ghi nhận." : "Chưa đủ dữ liệu để đề xuất hạn mức hoặc sản phẩm tài trợ cụ thể."}</li>`;
    const approvalMetadata = [
      ...(Array.isArray(approval.approval_reason_codes) && approval.approval_reason_codes.length
        ? [["Lý do Gate", approval.approval_reason_codes.join(" · ")]]
        : []),
      ...(approval.human_approval_id ? [["Mã phê duyệt", approval.human_approval_id]] : []),
    ];
    const approvalMetadataMarkup = !structuredReport && approvalMetadata.length
      ? `<dl class="overview-gate-metadata">${approvalMetadata.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join("")}</dl>`
      : "";
    const decisionDraft = payload?.zone_agent_workflow?.workbench?.artifacts?.decision_draft || {};
    const riskRules = [...new Set([
      ...(Array.isArray(risk?.risk_flags) ? risk.risk_flags : []),
      ...(Array.isArray(card.risk_notes) ? card.risk_notes : []),
      ...(Array.isArray(decisionDraft?.payload?.risk_notes) ? decisionDraft.payload.risk_notes : []),
    ].filter(Boolean).map((item) => safeText(item)))];
    const approvalBriefMarkup = structuredReport
      ? ""
      : `<div class="overview-approval-brief" aria-label="Founder decision brief"><div><span>Decision Draft</span><strong>${escapeHtml(firstValue(decisionDraft.artifact_id, decisionDraft.kind, card.recommended_decision, payload?.status?.recommended_decision, "Chưa có mã draft"))}</strong></div><div><span>Mandatory conditions</span><strong>${escapeHtml((approval.approval_conditions || card.required_actions || []).join(" · ") || "Không có điều kiện bắt buộc")}</strong></div><div><span>Risk rules</span><strong>${escapeHtml(riskRules.join(" · ") || "Không có rule hoặc cờ rủi ro được kích hoạt")}</strong></div><div><span>Founder actions</span><strong>${escapeHtml((approval.allowed_actions || []).join(" · ") || "Chưa có action được cấp quyền")}</strong></div></div>`;
    const approvalRunAttribute = `data-overview-approval-run-id="${escapeHtml(runIdFor(selected.record, context), "")}"`;
    const actionDraft = context?.approvalActionDraft;
    const revisionActionDraft = ["request_revision", "post_approval_revision"].includes(actionDraft?.action);
    const founderActionFlowMarkup = (founderGate.pending || founderGate.completed) && admin && actionDraft
      ? `<section class="overview-founder-action-flow" data-founder-action-flow="${escapeHtml(actionDraft.action)}"><h4>${
          actionDraft.action === "approve_with_conditions"
            ? "Xác nhận phê duyệt có điều kiện"
            : actionDraft.action === "reject"
              ? "Lý do từ chối"
              : actionDraft.action === "post_approval_revision"
                ? "Tạo phiên điều chỉnh từ quyết định đã duyệt"
                : "Yêu cầu Decision Agent làm rõ thay đổi"
        }</h4>${
          actionDraft.action === "reject"
            ? `<label><span>Lý do</span><textarea data-founder-action-note placeholder="Nêu lý do để lưu cùng quyết định">${escapeHtml(actionDraft.note || "")}</textarea></label>`
            : actionDraft.action === "approve_with_conditions"
              ? `<p>Các điều kiện bảo vệ đang hiển thị sẽ được lưu cùng quyết định.</p><label><span>Ghi chú thêm (không bắt buộc)</span><textarea data-founder-action-note placeholder="Thêm lưu ý cho quyết định nếu cần">${escapeHtml(actionDraft.note || "")}</textarea></label>`
              : revisionActionDraft
                ? `<p>Decision Agent sẽ hiểu yêu cầu, hỏi lại nếu cần và trình bản trước/sau để Founder xác nhận. Báo cáo đã duyệt vẫn được giữ nguyên.</p><label><span>Điều Founder muốn thay đổi</span><textarea data-founder-action-note placeholder="Ví dụ: kéo dài thanh toán thành Net 60 và mở rộng triển khai lên 20 tỉnh">${escapeHtml(actionDraft.note || "")}</textarea></label>`
                : ""
        }<div class="overview-gate-actions"><button class="overview-button overview-button-primary" type="button" data-founder-action-confirm ${approvalRunAttribute}>Tiếp tục</button><button class="overview-button overview-button-secondary" type="button" data-founder-action-cancel>Hủy</button></div></section>`
      : "";
    const approvalErrorMarkup = context?.approvalError
      ? `<p class="overview-approval-error" role="alert">${escapeHtml(context.approvalError)}</p>`
      : "";
    const gateSummary = founderGate.completed
      ? "Founder đã hoàn tất phê duyệt cho báo cáo này."
      : founderGate.revisionRequested
        ? "Yêu cầu điều chỉnh đã được ghi nhận; hệ thống đang tạo phiên đánh giá mới."
        : structuredReport
          ? "Founder xem khuyến nghị, căn cứ và điều kiện bảo vệ trước khi quyết định."
          : firstValue(approval.approval_reason?.[0], approval.approval_reason_codes?.[0], "Hồ sơ cần Founder xem xét trước khi tiếp tục.");
    let gateMarkup = gateRequired
      ? `<section class="overview-gate ${founderGate.completed ? "overview-gate-completed" : ""}" data-overview-founder-gate><div class="overview-section-heading"><div><span class="overview-eyebrow">Founder Gate</span><h3>Founder Approval Gate</h3></div><span class="overview-status overview-status-${founderGate.tone}">${escapeHtml(founderGate.label)}</span></div><p>${escapeHtml(gateSummary)}</p>${approvalMetadataMarkup}<ul class="overview-gate-checks">${founderChecks.map((item) => `<li>${escapeHtml(item)}</li>`).join("") || "<li>Chưa có checklist bổ sung được ghi nhận.</li>"}</ul>${founderActionFlowMarkup}${approvalErrorMarkup}${founderGate.pending ? (admin && !actionDraft ? `<div class="overview-gate-actions"><button class="overview-button overview-button-primary" type="button" data-overview-approval="approve_with_conditions" ${approvalRunAttribute}>Phê duyệt có điều kiện</button><button class="overview-button overview-button-danger" type="button" data-overview-approval="reject" ${approvalRunAttribute}>Từ chối</button><button class="overview-button overview-button-secondary" type="button" data-overview-approval="request_revision" ${approvalRunAttribute}>Yêu cầu điều chỉnh</button></div>` : !admin ? `<p class="overview-read-only">Judge Viewer chỉ có quyền xem; không thể ghi quyết định Founder.</p>` : "") : founderGate.completed && admin && !actionDraft ? `<div class="overview-gate-actions"><button class="overview-button overview-button-secondary" type="button" data-overview-post-approval-revision ${approvalRunAttribute}>Tạo phiên điều chỉnh</button></div>` : ""}<small class="overview-audit-note">Quyết định được ghi nhận và kiểm tra theo lịch sử phê duyệt của run.</small></section>`
      : `<div class="overview-gate-summary"><span>Founder Gate</span><strong>Không yêu cầu phê duyệt</strong></div>`;
    if (gateRequired) {
      gateMarkup = gateMarkup.replace('<ul class="overview-gate-checks">', `${approvalBriefMarkup}<ul class="overview-gate-checks">`);
    }

    const decisionHeader = founderGate.completed && workflowState === "decision_ready"
      ? "Founder đã phê duyệt quyết định. Decision Card đã được cập nhật."
      : firstValue(payload.zone_agent_workflow?.current_outcome_summary, decision.report_headlines?.decision_line, explanation);

    if (structuredReport && typeof window.OPCMISDecisionReport?.render === "function") {
      const reportItems = context?.decisionReportHistoryCaseId === caseIdFor(selected.record, payload)
        ? context.decisionReportHistory || []
        : [];
      const selectedVersion = context?.selectedDecisionReportVersion || structuredReport.decision_version;
      const selectedReportRecord = reportItems.find(
        (item) => Number(item.decision_version) === Number(selectedVersion)
      );
      const reportToRender = selectedReportRecord?.report_payload || structuredReport;
      const isLatestReport = !selectedReportRecord
        || Number(reportToRender.decision_version)
          === Number(structuredReport.decision_version);
      const reportRunId = selectedReportRecord?.run_id
        || runIdFor(selected.record, context);
      const actionsMarkup = isLatestReport
        ? `<section class="overview-decision-actions overview-decision-actions-report"><h3>Hành động tiếp theo</h3>${gateMarkup}<div class="overview-room-actions"><button class="overview-button overview-button-secondary" type="button" data-overview-room="input" data-case-id="${escapeHtml(caseIdFor(selected.record, payload), "")}">Xem Input Data</button><button class="overview-button overview-button-primary" type="button" data-overview-room="agents" data-case-id="${escapeHtml(caseIdFor(selected.record, payload), "")}" data-run-id="${escapeHtml(reportRunId, "")}">Xem Agent Workflow</button></div></section>`
        : `<section class="overview-decision-actions overview-decision-actions-report"><h3>Phiên bản lưu trữ</h3><p>V${escapeHtml(reportToRender.decision_version)} là báo cáo bất biến và chỉ đọc. Hành động mới chỉ áp dụng trên phiên bản mới nhất.</p><div class="overview-room-actions"><button class="overview-button overview-button-secondary" type="button" data-overview-room="agents" data-case-id="${escapeHtml(caseIdFor(selected.record, payload), "")}" data-run-id="${escapeHtml(reportRunId, "")}">Xem workflow của V${escapeHtml(reportToRender.decision_version)}</button></div></section>`;
      const reportMarkup = window.OPCMISDecisionReport.render(
        reportToRender,
        selectedReportRecord?.comparison
          || (isLatestReport ? decision.decision_comparison || null : null),
        {
          actionsMarkup,
          versions: reportItems.length
            ? reportItems
            : [{ decision_version: structuredReport.decision_version }],
          selectedVersion: reportToRender.decision_version,
          artifacts: isLatestReport
            ? (payload?.zone_agent_workflow?.workbench?.artifacts || {})
            : {},
          evidenceDocuments: isLatestReport ? (context?.documents || []) : [],
          attachedDocuments: isLatestReport
            ? (payload.zone_input_data?.intake_summary?.attached_documents || [])
            : [],
        }
      );
      return `<section class="overview-panel overview-decision-board overview-decision-board-report" id="decision-board" aria-labelledby="overview-decision-title">${reportMarkup}</section>`;
    }

    return `<section class="overview-panel overview-decision-board" id="decision-board" aria-labelledby="overview-decision-title"><div class="overview-decision-header"><div><span class="overview-eyebrow">Decision Board</span><h2 id="overview-decision-title">${escapeHtml(caseIdFor(selected.record, payload))}</h2><p>${escapeHtml(decisionHeader)}</p></div><span class="overview-status overview-status-${statusTone(statusKey)}">${escapeHtml(statusLabelFor(selected.record))}</span></div><div class="overview-decision-layout"><section class="overview-recommendation"><span class="overview-eyebrow">Khuyến nghị nghiệp vụ của Agent</span><h3>${escapeHtml(headline)}</h3><p>${escapeHtml(explanation)}</p><div class="overview-workflow-state"><span>Trạng thái workflow</span><strong>${escapeHtml(workflowLabel)}</strong><small>${escapeHtml(workflowState)}</small></div><h4>Ba căn cứ chính</h4><ol class="overview-reason-list">${reasonMarkup}</ol></section><section class="overview-decision-middle"><div class="overview-metrics" aria-label="Chỉ số quyết định"><div><span>Nhu cầu vốn</span><strong>${escapeHtml(money(finance?.funding_need))}</strong></div><div><span>Mức rủi ro</span><strong>${escapeHtml(valueOrMissing(risk?.risk_level, (item) => typeof window.humanize === "function" ? window.humanize(item) : item))}</strong></div><div class="overview-confidence-metric"><span>Mức chắc chắn</span><strong>${escapeHtml(confidenceScore)}</strong><small>${escapeHtml(confidenceBasis)}</small></div><div><span>Độ đầy đủ bằng chứng</span><strong>${escapeHtml(percent(gate.completeness_score))}</strong></div></div><div class="overview-decision-columns"><section><h4>Phương án tài chính và đối tác</h4><ul class="overview-partner-list">${partnerMarkup}</ul></section><section class="overview-protection"><h4>Điều kiện bảo vệ</h4><p>${escapeHtml(protection || "Chưa có điều kiện bảo vệ được ghi nhận.")}</p></section></div></section><section class="overview-decision-actions"><h3>Hành động tiếp theo</h3>${gateMarkup}<div class="overview-room-actions"><button class="overview-button overview-button-secondary" type="button" data-overview-room="input" data-case-id="${escapeHtml(caseIdFor(selected.record, payload), "")}">Xem Input Data</button><button class="overview-button overview-button-primary" type="button" data-overview-room="agents" data-case-id="${escapeHtml(caseIdFor(selected.record, payload), "")}" data-run-id="${escapeHtml(runIdFor(selected.record, context), "")}">Xem Agent Workflow</button></div></section></div></section>`;
  }

  function applyFilters(root) {
    const query = (root.querySelector("[data-overview-search]")?.value || "").trim().toLowerCase();
    const status = root.querySelector("[data-overview-filter]")?.value || "all";
    const rows = [...root.querySelectorAll("[data-overview-row]")];
    let visible = 0;
    rows.forEach((row) => {
      const matchesQuery = !query || (row.dataset.search || "").toLowerCase().includes(query);
      const matchesStatus = status === "all" || row.dataset.status === status;
      const show = matchesQuery && matchesStatus;
      row.hidden = !show;
      if (show) visible += 1;
    });
    const count = root.querySelector("[data-overview-count]");
    if (count) count.textContent = `${visible} hồ sơ`;
    const empty = root.querySelector("[data-overview-filter-empty]");
    if (empty) empty.hidden = visible !== 0;
  }

  function selectRecord(context, record) {
    const shellRecords = typeof window.overviewRecords === "function" ? window.overviewRecords() : [];
    const index = shellRecords.findIndex((candidate) => sameCase(candidate, record));
    if (index >= 0 && typeof context?.actions?.selectCase === "function") {
      context.actions.selectCase(index);
      return;
    }
    const caseId = caseIdFor(record);
    if (caseId && typeof context?.actions?.setRoom === "function") context.actions.setRoom("overview", caseId);
  }

  function bindInteractions(context) {
    if (typeof document === "undefined") return;
    const root = document.querySelector("[data-overview-root]");
    if (!root || root.dataset.bound === "true") return;
    root.dataset.bound = "true";
    const selected = selectedRecord(recordsFromContext(context), context);
    const selectedPayload = selected ? payloadFor(selected.record) : null;
    const selectedFinance = (selectedPayload?.zone_agent_workflow?.agents || []).find(
      (agent) => agent.funding_need !== null && agent.funding_need !== undefined
    );
    if (!selectedFinance) {
      const heading = root.querySelector(".overview-decision-columns > section:first-child h4");
      if (heading) heading.textContent = "Đối tác tài chính tham khảo";
    }
    root.querySelector("[data-overview-search]")?.addEventListener("input", () => applyFilters(root));
    root.querySelector("[data-overview-filter]")?.addEventListener("change", () => applyFilters(root));
    root.querySelector("[data-overview-back]")?.addEventListener("click", () => {
      context?.actions?.showOverviewPortfolio?.();
    });
    root.querySelector("[data-overview-retry]")?.addEventListener("click", () => {
      if (typeof window.loadDemoCases === "function") window.loadDemoCases();
    });
    root.querySelectorAll("[data-overview-new-case]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        if (canCreateCase(context) && typeof context?.actions?.startNewCase === "function") context.actions.startNewCase();
      });
    });
    const deleteModal = root.querySelector("[data-overview-delete-modal]");
    const closeDeleteModal = () => {
      if (deleteModal) deleteModal.hidden = true;
    };
    root.querySelectorAll("[data-overview-delete-case]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        if (button.disabled || !deleteModal) return;
        deleteModal.dataset.caseId = button.dataset.caseId || "";
        deleteModal.querySelector("[data-overview-delete-target]").textContent = `${button.dataset.caseTitle || "Hồ sơ"} · ${button.dataset.caseId || ""}`;
        deleteModal.hidden = false;
        deleteModal.querySelector("[data-overview-confirm-delete]")?.focus();
      });
    });
    root.querySelector("[data-overview-cancel-delete]")?.addEventListener("click", closeDeleteModal);
    root.querySelector("[data-overview-confirm-delete]")?.addEventListener("click", () => {
      const caseId = deleteModal?.dataset.caseId || "";
      closeDeleteModal();
      if (caseId && typeof context?.actions?.deleteCase === "function") context.actions.deleteCase(caseId);
    });
    root.querySelectorAll("[data-overview-row]").forEach((row) => {
      const recordIndex = Number(row.querySelector("[data-source-index]")?.dataset.sourceIndex);
      row.addEventListener("click", (event) => {
        if (event.target.closest("[data-overview-navigation]")) return;
        const records = recordsFromContext(context);
        const record = records.find(({ sourceIndex }) => sourceIndex === recordIndex)?.record;
        if (record) selectRecord(context, record);
      });
      row.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        row.click();
      });
    });
    root.querySelectorAll("[data-overview-room]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        const targetRoom = button.dataset.overviewRoom;
        const caseId = button.dataset.caseId || "";
        const runId = button.dataset.runId || "";
        if (targetRoom === "agents" && typeof context?.actions?.selectWorkflowCase === "function") {
          context.actions.selectWorkflowCase(caseId, runId);
          return;
        }
        if (typeof context?.actions?.setRoom === "function") context.actions.setRoom(targetRoom, caseId);
      });
    });
    root.querySelectorAll("[data-overview-approval]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        if (typeof context?.actions?.beginFounderApprovalAction === "function") {
          context.actions.beginFounderApprovalAction(button.dataset.overviewApproval);
        }
      });
    });
    root.querySelector("[data-overview-post-approval-revision]")?.addEventListener("click", (event) => {
      event.stopPropagation();
      context?.actions?.beginFounderApprovalAction?.("post_approval_revision");
    });
    root.querySelector("[data-founder-action-note]")?.addEventListener("input", (event) => {
      if (typeof context?.actions?.updateFounderApprovalActionNote === "function") {
        context.actions.updateFounderApprovalActionNote(event.target.value);
      }
    });
    root.querySelector("[data-founder-action-cancel]")?.addEventListener("click", () => {
      context?.actions?.cancelFounderApprovalAction?.();
    });
    root.querySelector("[data-founder-action-confirm]")?.addEventListener("click", (event) => {
      const runId = event.currentTarget.dataset.overviewApprovalRunId || "";
      context?.actions?.confirmFounderApprovalAction?.(runId);
    });
    const selectedCaseId = selected ? caseIdFor(selected.record) : "";
    if (
      selectedCaseId
      && selectedPayload?.zone_decision_dashboard?.decision_report
      && context?.decisionReportHistoryCaseId !== selectedCaseId
    ) {
      context?.actions?.ensureDecisionReportHistory?.(selectedCaseId);
    }
    if (typeof window.OPCMISDecisionReport?.bind === "function") {
      window.OPCMISDecisionReport.bind(root);
    }
    if (typeof context?.actions?.bindRevisionComposer === "function") {
      context.actions.bindRevisionComposer(document);
    }
    if (typeof context?.actions?.bindRevisionConversation === "function") {
      context.actions.bindRevisionConversation(document);
    }
  }

  function render(context) {
    if (!context || context.error) return renderError(context);
    if (context.loading) return renderLoading();
    const records = recordsFromContext(context);
    if (!records.length) {
      if (typeof queueMicrotask === "function") queueMicrotask(() => bindInteractions(context));
      return hideCreateCaseActions(renderEmpty(context), context);
    }
    const selected = selectedRecord(records, context);
    const notice = context?.overviewNotice ? `<p class="overview-notice" role="status">${escapeHtml(context.overviewNotice)}</p>` : "";
    const revisionComposer = context?.revisionComposer && typeof window.OPCMISRevisionComposer?.render === "function"
      ? window.OPCMISRevisionComposer.render(context.revisionComposer)
      : "";
    const revisionConversation = context?.revisionConversation
      && typeof window.OPCMISRevisionComposer?.renderConversation === "function"
      ? window.OPCMISRevisionComposer.renderConversation(context.revisionConversation)
      : "";
    const detailMode = context?.overviewMode === "detail" && selected;
    const detailHeader = detailMode
      ? `<header class="overview-detail-header"><button class="overview-button overview-button-secondary" type="button" data-overview-back>← Danh sách hồ sơ</button><div class="overview-detail-header__identity"><span class="overview-eyebrow">Decision Report</span><h2 id="overview-decision-title">${escapeHtml(caseIdFor(selected.record, payloadFor(selected.record)))}</h2><p>${escapeHtml(customerOrOpportunityFor(selected.record))}</p></div><span class="overview-status overview-status-${statusTone(statusKeyFor(selected.record))}">${escapeHtml(statusLabelFor(selected.record))}</span></header>`
      : "";
    const body = detailMode
      ? `${detailHeader}${renderDecisionBoard(selected, context)}`
      : `${renderKpis(records)}${renderCaseList(records, context)}`;
    const markup = `<section class="overview-room-root ${detailMode ? "is-detail" : "is-portfolio"}" data-overview-root>${notice}${body}${renderDeleteModal(context)}${revisionConversation}${revisionComposer}</section>`;
    if (typeof queueMicrotask === "function") queueMicrotask(() => bindInteractions(context));
    return hideCreateCaseActions(markup, context);
  }

  rooms.overview = { render, bindInteractions };
})();
