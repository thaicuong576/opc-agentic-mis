(function registerAgentWorkflowRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});

  const PIPELINE = [
    { key: "evidence_gate", label: "Evidence Gate", stages: ["intake", "match", "package", "evidence_gate"] },
    { key: "finance", label: "Data & Finance Agent", stages: ["finance", "data_finance_agent"] },
    { key: "risk", label: "Risk & Compliance Agent", stages: ["risk", "risk_compliance_agent"] },
    { key: "decision", label: "Decision & Partner Agent", stages: ["decision", "decision_partner_agent"] },
    { key: "approval", label: "Founder Approval Gate", stages: ["approval", "decision_card"] },
  ];

  const AGENT_NAMES = {
    finance: "data_finance_agent",
    risk: "risk_compliance_agent",
    decision: "decision_partner_agent",
  };

  function text(value, fallback = "Chưa có dữ liệu") {
    if (value === null || value === undefined || value === "") return fallback;
    return String(value);
  }

  function escapeHTML(value, fallback = "Chưa có dữ liệu") {
    return text(value, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function escapeAttribute(value, fallback = "") {
    return escapeHTML(value, fallback).replaceAll("`", "&#096;");
  }

  function list(value) {
    if (Array.isArray(value)) return value.filter((item) => item !== null && item !== undefined && item !== "");
    if (value === null || value === undefined || value === "") return [];
    return [value];
  }

  function firstSentence(value, fallback = "Chưa có tóm tắt hoạt động.") {
    const sentence = text(value, fallback).trim();
    return sentence.length > 150 ? `${sentence.slice(0, 147)}...` : sentence;
  }

  function formatTime(value) {
    if (!value) return "--:--";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "--:--";
    return new Intl.DateTimeFormat("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).format(date);
  }

  function formatNumber(value) {
    if (value === null || value === undefined || value === "") return "Chưa có";
    const number = Number(value);
    return Number.isFinite(number) ? new Intl.NumberFormat("vi-VN").format(number) : text(value);
  }

  function humanize(value) {
    return text(value, "workflow")
      .replaceAll("_", " ")
      .replaceAll("-", " ")
      .replace(/\b\w/g, (letter) => letter.toUpperCase());
  }

  function normalizeStatus(value) {
    const status = text(value, "waiting").toLowerCase().replaceAll("-", "_").replaceAll(" ", "_");
    if (["running", "in_progress", "started", "active"].includes(status)) return "running";
    if (["completed", "complete", "done", "success", "finished", "succeeded"].includes(status)) return "completed";
    if (["need_more_data", "needs_more_data", "missing_data", "insufficient"].includes(status)) return "need_more_data";
    if (["blocked", "halted", "stopped", "not_matched"].includes(status)) return "blocked";
    if (["failed", "error", "errored", "schema_validation_failed"].includes(status)) return "failed";
    if (["skipped", "skip"].includes(status)) return "skipped";
    if (["not_required", "not_needed"].includes(status)) return "not_required";
    if (["pending", "needs_founder", "pending_founder_approval"].includes(status)) return "pending";
    return "waiting";
  }

  function eventKey(event, index) {
    return String(event?.sequence_no ?? event?.id ?? event?.event_id ?? event?.span_id ?? `event-${index}`);
  }

  function eventOrder(event, index) {
    const sequence = Number(event?.sequence_no);
    if (Number.isFinite(sequence)) return sequence;
    const timestamp = Date.parse(event?.timestamp || "");
    return Number.isFinite(timestamp) ? timestamp : index;
  }

  function dedupeEvents(events) {
    const seen = new Set();
    return list(events)
      .filter((event) => event && typeof event === "object")
      .map((event, index) => ({ event, index }))
      .filter(({ event, index }) => {
        const key = eventKey(event, index);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .sort((left, right) => eventOrder(left.event, left.index) - eventOrder(right.event, right.index))
      .map(({ event }) => event);
  }

  function pipelineNode(key) {
    return PIPELINE.find((node) => node.key === key) || PIPELINE[0];
  }

  function nodeForEvent(event) {
    const stage = text(event?.stage, "").toLowerCase().replaceAll("-", "_");
    const eventType = text(event?.event_type, "").toLowerCase();
    if (stage === "finance" || stage.includes("finance")) return "finance";
    if (stage === "risk" || stage.includes("risk")) return "risk";
    if (stage === "decision" || stage.includes("decision")) return "decision";
    if (stage === "approval" || stage === "decision_card" || eventType.includes("approval")) return "approval";
    if (["intake", "match", "package", "evidence_gate"].includes(stage)) return "evidence_gate";
    if (eventType.includes("evidence") || eventType.includes("readiness") || eventType.includes("match") || eventType.includes("package")) return "evidence_gate";
    return "";
  }

  function eventsForNode(events, node) {
    return events.filter((event) => nodeForEvent(event) === node.key);
  }

  function agentForNode(payload, nodeKey) {
    const agentName = AGENT_NAMES[nodeKey];
    return list(payload?.zone_agent_workflow?.agents).find((agent) => agent?.agent_name === agentName) || null;
  }

  function approvalPanel(payload) {
    return payload?.zone_decision_dashboard?.approval_panel || {};
  }

  function evidenceGate(payload) {
    return payload?.zone_input_data?.data_health?.evidence_gate_result || {};
  }

  function lastEvent(events) {
    return events.length ? events[events.length - 1] : null;
  }

  function nodeHasData(payload, events, node) {
    if (eventsForNode(events, node).length) return true;
    if (node.key === "evidence_gate") return Boolean(payload?.zone_input_data);
    if (node.key === "approval") return Boolean(payload?.zone_decision_dashboard?.approval_panel);
    return Boolean(agentForNode(payload, node.key));
  }

  function deriveNodeStatus(payload, events, node) {
    const nodeEvents = eventsForNode(events, node);
    const latest = lastEvent(nodeEvents);
    const terminalState = text(payload?.status?.dashboard_status || payload?.status?.terminal_state, "").toLowerCase();
    const agent = agentForNode(payload, node.key);
    const approval = approvalPanel(payload);
    const gate = evidenceGate(payload);

    if (node.key === "evidence_gate" && terminalState === "need_more_data") return "need_more_data";

    if (latest) {
      const eventStatus = normalizeStatus(latest.status);
      if (eventStatus !== "waiting" || latest.status) {
        if (latest.event_type === "approval_triggered" || eventStatus === "pending") return "pending";
        if (latest.event_type === "approval_not_required") return "not_required";
        return eventStatus;
      }
    }

    if (node.key === "approval") {
      const approvalStatus = text(approval.approval_status, "").toLowerCase();
      if (approvalStatus === "pending_founder_approval") return "pending";
      if (approvalStatus === "not_required") return "not_required";
      if (["approved_with_conditions", "rejected_by_founder", "revision_requested"].includes(approvalStatus)) return "completed";
    }

    if (node.key === "evidence_gate") {
      if (terminalState === "not_matched") return "blocked";
      if (terminalState === "need_more_data") return "need_more_data";
      if (gate.status) return normalizeStatus(gate.status);
      if (payload?.status?.readiness_status === "decision_ready") return "completed";
    }

    if (agent?.status) return normalizeStatus(agent.status);
    if (terminalState === "need_more_data" && node.key !== "evidence_gate" && !agent) return "waiting";
    if (terminalState === "decision_ready" && node.key !== "approval" && agent) return "completed";
    return "waiting";
  }

  function stateLabel(status) {
    switch (status) {
      case "running": return "Đang xử lý";
      case "completed": return "Hoàn tất";
      case "need_more_data": return "Cần thêm dữ liệu";
      case "blocked": return "Bị chặn";
      case "failed": return "Xử lý lỗi";
      case "skipped": return "Đã bỏ qua";
      case "not_required": return "Không cần thực hiện";
      case "pending": return "Chờ Founder";
      default: return "Đang chờ";
    }
  }

  function stateTone(status) {
    if (["completed", "not_required"].includes(status)) return "positive";
    if (["running", "pending"].includes(status)) return "attention";
    if (["need_more_data", "blocked", "failed"].includes(status)) return "critical";
    return "neutral";
  }

  function nodeSnapshot(context) {
    const payload = context?.dashboardPayload || null;
    const events = dedupeEvents(context?.runtimeEvents || []);
    const nodes = PIPELINE.map((node) => {
      const status = deriveNodeStatus(payload, events, node);
      return {
        ...node,
        status,
        events: eventsForNode(events, node),
        hasData: nodeHasData(payload, events, node),
      };
    });
    return { payload, events, nodes };
  }

  function chooseNode(context, nodes) {
    const requested = text(context?.selectedWorkflowNode, "");
    if (PIPELINE.some((node) => node.key === requested)) return requested;
    const active = nodes.find((node) => ["running", "need_more_data", "blocked", "failed", "pending"].includes(node.status));
    if (active) return active.key;
    const completed = [...nodes].reverse().find((node) => node.status === "completed" && node.hasData);
    return completed?.key || nodes.find((node) => node.hasData)?.key || PIPELINE[0].key;
  }

  function caseIdFor(item) {
    return item?.case_id || item?.case_submission_id || item?.latest_run?.case_id || "";
  }

  function caseLabel(item) {
    const id = caseIdFor(item);
    const subject = item?.customer_name || item?.opportunity_id || item?.contract_id || item?.case_title;
    return subject ? `${id} · ${subject}` : id;
  }

  function caseOptions(context) {
    const seen = new Set();
    return list(context?.cases)
      .map((item, index) => ({ item, index, id: caseIdFor(item) }))
      .filter(({ id }) => {
        if (!id || seen.has(id)) return false;
        seen.add(id);
        return true;
      });
  }

  function runStatus(context, nodes) {
    const payloadStatus = text(context?.dashboardPayload?.status?.dashboard_status || context?.dashboardPayload?.status?.terminal_state, "").toLowerCase();
    if (context?.loading && !payloadStatus) return "Đang kết nối runtime";
    if (payloadStatus === "decision_ready") return "Đã sẵn sàng ra quyết định";
    if (payloadStatus === "approval_pending") return "Chờ Founder";
    if (payloadStatus === "need_more_data") return "Cần thêm dữ liệu";
    if (payloadStatus === "not_matched") return "Không khớp dữ liệu";
    const active = nodes.find((node) => node.status === "running");
    return active ? `Đang xử lý · ${active.label}` : "Chưa có run đang chọn";
  }

  function renderHeader(context, nodes) {
    const caseId = text(context?.selectedCaseId || caseIdFor(context?.dashboardPayload?.meta), "Chưa chọn hồ sơ");
    const runId = context?.selectedRunId || lastEvent(dedupeEvents(context?.runtimeEvents || []))?.run_id;
    return `
      <header class="agents-room-header">
        <div>
          <span class="agents-room-eyebrow">Agent Workflow</span>
          <h2>Agent Workflow</h2>
          <p>Theo dõi tiến trình phân tích, bằng chứng được sử dụng và kết quả bàn giao giữa các Agent.</p>
        </div>
        <div class="agents-room-run-status">
          <span class="agents-room-case-chip">${escapeHTML(caseId)}</span>
          <span class="agents-room-status-pill ${stateTone(nodes.find((node) => node.status === "running")?.status || "neutral")}" data-status="run">${escapeHTML(runStatus(context, nodes))}</span>
          ${runId ? `<small>Run ${escapeHTML(runId)}</small>` : ""}
        </div>
      </header>
    `;
  }

  function renderSelector(context) {
    const options = caseOptions(context);
    const selected = text(context?.selectedCaseId, "");
    const caseSelect = options.length
      ? `<label class="agents-room-field"><span>Hồ sơ</span><select aria-label="Chọn hồ sơ" onchange="window.OPCMISRoomContext().actions.selectCase(Number(this.value))">${options.map(({ item, index, id }) => `<option value="${index}" ${id === selected ? "selected" : ""}>${escapeHTML(caseLabel(item))}</option>`).join("")}</select></label>`
      : `<div class="agents-room-selector-empty">Chưa có danh sách hồ sơ từ context.</div>`;
    const runId = context?.selectedRunId;
    return `
      <section class="agents-room-selector" aria-label="Bộ chọn hồ sơ và run">
        <div><strong>Hồ sơ đang theo dõi</strong><span>Chọn hồ sơ để xem pipeline và lịch sử runtime đã lưu.</span></div>
        ${caseSelect}
        ${runId ? `<div class="agents-room-run-field"><span>Run hiện tại</span><strong>${escapeHTML(runId)}</strong><small>Lịch sử run được giữ theo dữ liệu backend.</small></div>` : ""}
      </section>
    `;
  }

  function renderPipeline(context, snapshot, selectedNode) {
    return `
      <section class="agents-room-pipeline-section">
        <div class="agents-room-section-heading"><div><span class="agents-room-section-kicker">Tiến trình xử lý</span><h3>Pipeline Agent</h3></div><span class="agents-room-muted">${snapshot.events.length} event đã ghi nhận</span></div>
        <div class="agents-room-pipeline" aria-label="Pipeline Agent Workflow">
          ${snapshot.nodes.map((node, index) => {
            const clickable = node.hasData || !["waiting", "skipped", "not_required"].includes(node.status);
            const connector = index < snapshot.nodes.length - 1
              ? `<span class="agents-room-connector ${node.status === "completed" ? "complete" : node.status === "running" || node.status === "pending" ? "active" : ""}" aria-hidden="true"></span>`
              : "";
            return `<div class="agents-room-pipeline-item"><button class="agents-room-node ${stateTone(node.status)} ${node.key === selectedNode ? "selected" : ""}" type="button" ${clickable ? `onclick="window.OPCMISRoomContext().actions.selectWorkflowNode('${node.key}')"` : "disabled"} aria-pressed="${node.key === selectedNode}"><span class="agents-room-node-index">0${index + 1}</span><span class="agents-room-node-copy"><strong>${escapeHTML(node.label)}</strong><em>${escapeHTML(stateLabel(node.status))}</em><small>${escapeHTML(node.hasData ? firstSentence(lastEvent(node.events)?.summary || agentForNode(snapshot.payload, node.key)?.summary || "Đã có dữ liệu runtime.") : "Chưa nhận handoff từ node trước.")}</small></span></button>${connector}</div>`;
          }).join("")}
        </div>
      </section>
    `;
  }

  function renderRows(rows) {
    return rows.filter((row) => row[1] !== null && row[1] !== undefined && row[1] !== "").map(([label, value]) => `<div class="agents-room-data-row"><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}</strong></div>`).join("");
  }

  function renderInputSection(payload, node) {
    const input = payload?.zone_input_data || {};
    const health = input.data_health || {};
    const gate = evidenceGate(payload);
    const agent = agentForNode(payload, node.key);
    const approval = approvalPanel(payload);
    let rows = [];
    if (node.key === "evidence_gate") {
      rows = [
        ["Intake", input.intake_summary ? "Đã ghi nhận" : "Chưa có"],
        ["Khách hàng", input.matched_entities?.customer?.customer_id || "Chưa đối soát"],
        ["Hợp đồng / cơ hội", input.matched_entities?.contract?.contract_id || input.matched_entities?.opportunity?.opportunity_id || "Chưa đối soát"],
        ["Bằng chứng thiếu", list(health.missing_evidence).length],
        ["Chất lượng bằng chứng", gate.evidence_quality || (health.missing_evidence?.length ? "Cần kiểm tra" : "Đã kiểm tra")],
      ];
    } else if (node.key === "approval") {
      rows = [
        ["Decision output", payload?.zone_decision_dashboard?.decision_card ? "Đã ghi nhận" : "Chưa có"],
        ["Trạng thái approval", approval.approval_status || "Chưa đánh giá"],
        ["Lý do kích hoạt gate", list(approval.approval_reason_codes || approval.approval_reason).length || "Không có"],
        ["Bằng chứng trọng yếu", list(payload?.zone_decision_dashboard?.decision_card?.evidence_used).length || "Theo output Decision"],
      ];
    } else {
      rows = [
        ["Input artifact", agent?.input_artifact || "CasePackage"],
        ["Evidence đã nhận", list(agent?.evidence_used).length],
        ["Rule / alert liên quan", list(agent?.rule_hits || agent?.risk_flags || payload?.zone_agent_workflow?.gate_events).length],
        ["Handoff từ node trước", agent ? "Đã ghi nhận" : "Chưa có"],
      ];
    }
    return `<section class="agents-room-detail-card"><div class="agents-room-card-heading"><div><span class="agents-room-section-kicker">01</span><h3>Thông tin node đã nhận</h3></div><span class="agents-room-card-tag">${escapeHTML(node.label)}</span></div><div class="agents-room-data-list">${renderRows(rows)}</div><p class="agents-room-helper">Chỉ hiển thị artifact và chỉ số nghiệp vụ đã được backend ghi nhận.</p></section>`;
  }

  function renderActivities(nodeEvents, status) {
    if (!nodeEvents.length) {
      const message = status === "waiting" || status === "skipped" || status === "not_required"
        ? "Node chưa nhận dữ liệu để hiển thị hoạt động."
        : "Runtime chưa trả event chi tiết cho node này.";
      return `<div class="agents-room-empty-inline"><span>i</span><p>${message}</p></div>`;
    }
    return `<div class="agents-room-activity-list">${nodeEvents.map((event) => `<article class="agents-room-activity"><time>${escapeHTML(formatTime(event.timestamp))}</time><div><strong>${escapeHTML(event.label || humanize(event.event_type))}</strong><span class="agents-room-event-status ${stateTone(normalizeStatus(event.status))}">${escapeHTML(stateLabel(normalizeStatus(event.status)))}</span><p>${escapeHTML(firstSentence(event.summary, "Event đã được ghi nhận."))}</p>${event.evidence_refs?.length ? `<small>Bằng chứng: ${escapeHTML(event.evidence_refs.slice(0, 3).join(", "))}</small>` : ""}</div></article>`).join("")}</div>`;
  }

  function renderActivitySection(node, status) {
    return `<section class="agents-room-detail-card"><div class="agents-room-card-heading"><div><span class="agents-room-section-kicker">02</span><h3>Hoạt động có thể kiểm chứng</h3></div><span class="agents-room-card-tag ${stateTone(status)}">${escapeHTML(stateLabel(status))}</span></div>${renderActivities(node.events, status)}<p class="agents-room-disclosure">Không hiển thị suy luận nội bộ; chỉ hiển thị hoạt động, bằng chứng và đầu ra có thể kiểm chứng.</p></section>`;
  }

  function outputRows(payload, node, status) {
    const agent = agentForNode(payload, node.key);
    const approval = approvalPanel(payload);
    const card = payload?.zone_decision_dashboard?.decision_card || {};
    if (node.key === "evidence_gate") {
      const health = payload?.zone_input_data?.data_health || {};
      return [
        ["Kết quả gate", status === "completed" ? "Đủ điều kiện chuyển sang Agent" : stateLabel(status)],
        ["Mức độ đầy đủ", health.evidence_coverage || health.completeness_score ? `${formatNumber(Number(health.evidence_coverage || health.completeness_score) * 100)}%` : "Chưa có"],
        ["Bằng chứng thiếu", list(health.missing_evidence).join(", ") || "Không có"],
      ];
    }
    if (node.key === "approval") {
      return [
        ["Approval status", approval.approval_status || "Chưa có output"],
        ["Founder Gate", approval.requires_human_approval ? "Cần Founder xem xét" : "Không cần Founder"],
        ["Lý do", list(approval.approval_reason_codes || approval.approval_reason).join(", ") || "Không có"],
        ["Điều kiện", list(approval.approval_conditions).join(", ") || "Không có"],
      ];
    }
    return [
      ["Output artifact", agent?.output_artifact || humanize(agent?.agent_name || "Agent output")],
      ["Tóm tắt", firstSentence(agent?.summary, "Chưa có output hoàn tất.")],
      ["Độ tin cậy", agent?.confidence || "Chưa có"],
      ["Evidence đã dùng", list(agent?.evidence_used).length],
      ...(node.key === "finance" ? [["Nhu cầu vốn", agent?.funding_need !== null && agent?.funding_need !== undefined ? `${formatNumber(agent.funding_need)} VND` : "Chưa đủ dữ liệu để ước tính"]] : []),
      ...(node.key === "risk" ? [["Mức rủi ro", agent?.risk_level || "Chưa có"], ["Cảnh báo", list(agent?.risk_flags).join(", ") || "Không có"]] : []),
      ...(node.key === "decision" ? [["Khuyến nghị", agent?.recommended_decision || card.recommended_decision || "Chưa có"], ["Đối tác", agent?.partner_recommendation || card.partner_recommendation || "Chưa có"]] : []),
    ];
  }

  function renderHandoff(payload, node, status) {
    const agent = agentForNode(payload, node.key);
    const nextRoute = agent?.next_recommended_route;
    if (status !== "completed" && status !== "pending" && status !== "not_required") {
      return `<div class="agents-room-handoff-empty">Handoff chỉ hiển thị sau khi output của node được backend ghi nhận hoàn tất.</div>`;
    }
    if (node.key === "approval") return `<div class="agents-room-handoff"><strong>Founder Gate</strong><span>${approvalPanel(payload).approval_status === "pending_founder_approval" ? "Đang chờ quyết định tại Tổng quan hồ sơ." : "Trạng thái gate đã được ghi nhận."}</span></div>`;
    return nextRoute
      ? `<div class="agents-room-handoff"><strong>Handoff tiếp theo</strong><span>${escapeHTML(humanize(nextRoute))}</span><small>Output đã được ghi nhận trước khi bàn giao.</small></div>`
      : `<div class="agents-room-handoff-empty">Backend chưa cung cấp route bàn giao cho node này.</div>`;
  }

  function renderOutputSection(payload, node, status) {
    return `<section class="agents-room-detail-card"><div class="agents-room-card-heading"><div><span class="agents-room-section-kicker">03</span><h3>Kết quả có cấu trúc và handoff</h3></div><span class="agents-room-card-tag ${stateTone(status)}">${escapeHTML(status === "running" ? "Đang tạo" : stateLabel(status))}</span></div>${status === "running" && !nodeHasData(payload, node.events, node) ? `<div class="agents-room-output-pending"><strong>Đang tạo output theo schema</strong><span>Chưa có tiến độ phần trăm từ backend; hệ thống chỉ hiển thị trạng thái runtime.</span></div>` : `<div class="agents-room-data-list">${renderRows(outputRows(payload, node, status))}</div>`}${renderHandoff(payload, node, status)}</section>`;
  }

  function renderSafeFailure(context, payload, node, status) {
    if (!["need_more_data", "blocked", "failed"].includes(status)) return "";
    const missing = list(payload?.zone_input_data?.data_health?.missing_evidence).concat(list(agentForNode(payload, node.key)?.missing_evidence));
    const uniqueMissing = [...new Set(missing.map((item) => text(item)))];
    const isAdmin = context?.currentUser?.role === "admin";
    if (status === "need_more_data") {
      return `<section class="agents-room-safe-failure critical"><div><strong>Workflow dừng an toàn tại ${escapeHTML(node.label)}</strong><p>Thiếu dữ liệu để tiếp tục phân tích. Hồ sơ được giữ nguyên và chưa tạo Decision Card hoàn tất.</p>${uniqueMissing.length ? `<small>Cần bổ sung: ${escapeHTML(uniqueMissing.slice(0, 4).join(", "))}</small>` : ""}</div><button class="agents-room-action primary" type="button" onclick="window.OPCMISRoomContext().actions.setRoom('input', '${escapeAttribute(context?.selectedCaseId || "")}')">Bổ sung dữ liệu</button></section>`;
    }
    return `<section class="agents-room-safe-failure critical"><div><strong>${status === "failed" ? "Xử lý lỗi" : "Workflow bị chặn"} tại ${escapeHTML(node.label)}</strong><p>Dữ liệu đã nhận và event runtime vẫn được giữ lại. Không tự động chạy lại và không hiển thị quyết định như đã hoàn tất.</p></div>${isAdmin ? `<button class="agents-room-action secondary" type="button" onclick="window.OPCMISRoomContext().actions.runCase()">Chạy lại hồ sơ</button>` : `<span class="agents-room-readonly-note">Judge Viewer chỉ có quyền xem trace đã mask.</span>`}</section>`;
  }

  function eventCategory(event) {
    const type = text(event?.event_type, "").toLowerCase();
    const stage = text(event?.stage, "").toLowerCase();
    if (["failed", "blocked", "error", "need_more_data"].includes(normalizeStatus(event?.status)) || type.includes("failed") || type.includes("error")) return "error";
    if (event?.openai_used || type.startsWith("openai_")) return "openai";
    if ((event?.tool_calls || []).length || type.includes("tool") || type.includes("api")) return "tool";
    if (stage.includes("gate") || ["approval", "match", "package", "readiness"].includes(stage) || type.includes("gate") || type.includes("approval")) return "gate";
    return "agent";
  }

  function filterEvents(events, filter) {
    if (filter === "all") return events;
    if (filter === "important") return events.filter((event) => ["error", "gate"].includes(eventCategory(event)) || ["started", "completed", "failed", "blocked"].some((word) => text(event.event_type).includes(word)));
    return events.filter((event) => eventCategory(event) === filter);
  }

  function renderEventStream(context, events) {
    const activeFilter = context?.runtimeEventFilter || "important";
    const visibleEvents = filterEvents(events, activeFilter).slice(-12);
    const filters = [["important", "Đáng chú ý"], ["all", "Tất cả"], ["agent", "Agent"], ["openai", "OpenAI"], ["tool", "Tool/API"], ["gate", "Gate"], ["error", "Lỗi"]];
    return `<section class="agents-room-side-card"><div class="agents-room-card-heading"><div><span class="agents-room-section-kicker">Runtime</span><h3>Dòng sự kiện</h3></div><span class="agents-room-live-dot">EVENTS</span></div><div class="agents-room-filters" role="group" aria-label="Lọc sự kiện">${filters.map(([key, label]) => `<button type="button" class="${activeFilter === key ? "active" : ""}" aria-pressed="${activeFilter === key}" onclick="window.OPCMISRoomContext().actions.filterRuntimeEvents('${key}')">${label}</button>`).join("")}</div>${visibleEvents.length ? `<div class="agents-room-event-list">${visibleEvents.map((event) => `<article class="agents-room-event"><time>${escapeHTML(formatTime(event.timestamp))}</time><div><strong>${escapeHTML(event.node_name || humanize(event.stage))}</strong><span>${escapeHTML(event.label || humanize(event.event_type))}</span><p>${escapeHTML(firstSentence(event.summary, "Event đã được ghi nhận."))}</p><small class="agents-room-event-status ${stateTone(normalizeStatus(event.status))}">${escapeHTML(stateLabel(normalizeStatus(event.status)))}</small></div></article>`).join("")}</div>` : `<div class="agents-room-empty-inline"><span>i</span><p>${events.length ? "Không có event phù hợp bộ lọc hiện tại." : "Dòng sự kiện sẽ xuất hiện từ runtime backend."}</p></div>`}<div class="agents-room-export"><button class="agents-room-action secondary" type="button" onclick="window.OPCMISRoomContext().actions.exportRuntimeLog('txt')">Xuất log TXT</button><button class="agents-room-action secondary" type="button" onclick="window.OPCMISRoomContext().actions.exportRuntimeLog('json')">Xuất log JSON</button></div></section>`;
  }

  function renderRules(payload, node) {
    const gateEvents = list(payload?.zone_agent_workflow?.gate_events);
    const agent = agentForNode(payload, node.key);
    const rules = gateEvents.concat(list(agent?.rule_hits)).slice(0, 3);
    return `<section class="agents-room-side-card"><div class="agents-room-card-heading"><div><span class="agents-room-section-kicker">Governance</span><h3>Quy tắc liên quan</h3></div><span class="agents-room-muted">Tối đa 3</span></div>${rules.length ? `<div class="agents-room-rule-list">${rules.map((rule) => { const code = rule?.gate_code || rule?.rule_code || "RULE"; const name = rule?.message || rule?.rule_name || text(rule); const severity = rule?.severity || "Đang đánh giá"; return `<article class="agents-room-rule"><strong>${escapeHTML(code)}</strong><p>${escapeHTML(name)}</p><span>${escapeHTML(humanize(severity))}</span></article>`; }).join("")}</div>` : `<div class="agents-room-empty-inline"><span>i</span><p>Chưa có rule hoặc gate liên quan được backend trả về cho node này.</p></div>`}</section>`;
  }

  function renderEmpty(context) {
    const action = context?.selectedCaseId ? "" : `<button class="agents-room-action primary" type="button" onclick="window.OPCMISRoomContext().actions.setRoom('input')">Mở Input Data</button>`;
    return `<section class="agents-room-state"><strong>Chưa có run để theo dõi</strong><p>Chọn một hồ sơ đã lưu hoặc bắt đầu từ Input Data để xem pipeline Agent.</p>${action}</section>`;
  }

  function renderError(context) {
    return `<section class="agents-room-state error"><strong>Không thể tải Agent Workflow</strong><p>${escapeHTML(context?.error, "Backend chưa trả được dữ liệu runtime.")}</p><small>Giữ nguyên hồ sơ hiện tại và thử lại từ nguồn dữ liệu đang chọn.</small></section>`;
  }

  function renderRoom(context) {
    const snapshot = nodeSnapshot(context || {});
    if (context?.error && !snapshot.payload && !snapshot.events.length) return `<section class="agents-room">${renderError(context)}</section>`;
    if (context?.loading && !snapshot.payload && !snapshot.events.length) return `<section class="agents-room"><section class="agents-room-state loading"><strong>Đang kết nối runtime</strong><p>Đang chờ snapshot hoặc event đầu tiên từ backend.</p></section></section>`;
    if (!snapshot.payload && !snapshot.events.length) return `<section class="agents-room">${renderEmpty(context || {})}</section>`;

    const selectedNode = chooseNode(context || {}, snapshot.nodes);
    const selected = snapshot.nodes.find((node) => node.key === selectedNode) || snapshot.nodes[0];
    return `
      <section class="agents-room" data-room="agent-workflow">
        ${renderHeader(context, snapshot.nodes)}
        ${renderSelector(context)}
        ${renderPipeline(context, snapshot, selected.key)}
        <div class="agents-room-detail-grid">
          <main class="agents-room-main">
            <div class="agents-room-current-heading"><div><span class="agents-room-section-kicker">Node đang chọn</span><h3>${escapeHTML(selected.label)}</h3></div><span class="agents-room-status-pill ${stateTone(selected.status)}">${escapeHTML(stateLabel(selected.status))}</span></div>
            ${renderInputSection(snapshot.payload, selected)}
            ${renderActivitySection(selected, selected.status)}
            ${renderOutputSection(snapshot.payload, selected, selected.status)}
            ${renderSafeFailure(context, snapshot.payload, selected, selected.status)}
          </main>
          <aside class="agents-room-side">
            ${renderEventStream(context, snapshot.events)}
            ${renderRules(snapshot.payload, selected)}
          </aside>
        </div>
      </section>
    `;
  }

  rooms.agents = { render: renderRoom };
})();
