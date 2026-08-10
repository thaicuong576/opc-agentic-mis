(function registerAgentWorkflowConsole() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});

  const PIPELINE = [
    { key: "evidence_gate", label: "Evidence Gate", short: "EVIDENCE GATE" },
    { key: "finance", label: "Data & Finance Agent", short: "DATA & FINANCE" },
    { key: "risk", label: "Risk & Compliance Agent", short: "RISK & COMPLIANCE" },
    { key: "decision", label: "Decision & Partner Agent", short: "DECISION & PARTNER" },
    { key: "approval", label: "Founder Approval Gate", short: "FOUNDER GATE" },
  ];

  const AGENT_NAMES = {
    finance: "data_finance_agent",
    risk: "risk_compliance_agent",
    decision: "decision_partner_agent",
  };

  function value(input, fallback = "") {
    return input === null || input === undefined || input === "" ? fallback : String(input);
  }

  function escapeHTML(input, fallback = "") {
    return value(input, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function items(input) {
    if (Array.isArray(input)) return input.filter((item) => item !== null && item !== undefined && item !== "");
    return input === null || input === undefined || input === "" ? [] : [input];
  }

  function formatTime(input, includeDate = false) {
    if (!input) return "--:--:--";
    const date = new Date(input);
    if (Number.isNaN(date.getTime())) return "--:--:--";
    return new Intl.DateTimeFormat("vi-VN", {
      ...(includeDate ? { day: "2-digit", month: "2-digit" } : {}),
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).format(date);
  }

  function normalizeStatus(input) {
    const status = value(input, "waiting").toLowerCase().replaceAll("-", "_").replaceAll(" ", "_");
    if (["running", "in_progress", "started", "active"].includes(status)) return "running";
    if (["reused", "inherited", "retained"].includes(status)) return "reused";
    if (["completed", "complete", "done", "success", "finished", "succeeded"].includes(status)) return "completed";
    if (["need_more_data", "needs_more_data", "missing_data", "insufficient"].includes(status)) return "need_more_data";
    if (["blocked", "halted", "stopped", "not_matched"].includes(status)) return "blocked";
    if (["failed", "error", "errored", "schema_validation_failed"].includes(status)) return "failed";
    if (["not_required", "not_needed", "skipped", "skip"].includes(status)) return "not_required";
    if (["pending", "needs_founder", "pending_founder_approval"].includes(status)) return "pending";
    return "waiting";
  }

  function statusLabel(status) {
    return {
      waiting: "Đang chờ",
      running: "Đang xử lý",
      reused: "Kế thừa kết quả",
      completed: "Hoàn tất",
      need_more_data: "Cần thêm dữ liệu",
      blocked: "Bị chặn",
      failed: "Xử lý lỗi",
      not_required: "Không cần thực hiện",
      pending: "Chờ Founder",
    }[status] || "Đang chờ";
  }

  function statusIcon(status) {
    return {
      waiting: "○",
      running: "◌",
      reused: "↳",
      completed: "✓",
      need_more_data: "!",
      blocked: "×",
      failed: "×",
      not_required: "—",
      pending: "!",
    }[status] || "○";
  }

  function eventKey(event, index) {
    return value(event?.event_id || (event?.run_id && event?.sequence_no ? `${event.run_id}:${event.sequence_no}` : "") || event?.span_id, `event-${index}`);
  }

  function orderedEvents(events) {
    const unique = new Map();
    items(events).forEach((event, index) => {
      if (!event || typeof event !== "object") return;
      const key = eventKey(event, index);
      if (!unique.has(key)) unique.set(key, { event, index });
    });
    return [...unique.values()]
      .sort((left, right) => {
        const leftSequence = Number(left.event.sequence_no);
        const rightSequence = Number(right.event.sequence_no);
        if (Number.isFinite(leftSequence) && Number.isFinite(rightSequence)) return leftSequence - rightSequence;
        return Date.parse(left.event.timestamp || "") - Date.parse(right.event.timestamp || "") || left.index - right.index;
      })
      .map(({ event }) => event);
  }

  function nodeKeyForEvent(event) {
    const stage = value(event?.stage).toLowerCase().replaceAll("-", "_");
    const type = value(event?.event_type).toLowerCase();
    if (stage.includes("finance")) return "finance";
    if (stage.includes("risk")) return "risk";
    if (stage.includes("decision") && stage !== "decision_card") return "decision";
    if (stage === "approval" || stage === "decision_card" || type.includes("approval") || type.includes("decision_card")) return "approval";
    if (["intake", "match", "package", "evidence_gate"].includes(stage)) return "evidence_gate";
    if (["evidence", "entity", "readiness", "match", "package"].some((part) => type.includes(part))) return "evidence_gate";
    return "system";
  }

  function eventsForNode(events, key) {
    return events.filter((event) => nodeKeyForEvent(event) === key);
  }

  function isReusedEvent(event, stage = "") {
    const type = value(event?.event_type).toLowerCase();
    return value(event?.execution_mode).toLowerCase() === "reused"
      || type === `${stage || nodeKeyForEvent(event)}_revision_reused`;
  }

  function agentForNode(payload, key) {
    return items(payload?.zone_agent_workflow?.agents).find((agent) => agent?.agent_name === AGENT_NAMES[key]) || null;
  }

  function terminalState(context, events) {
    const payloadStatus = value(context?.dashboardPayload?.status?.dashboard_status || context?.dashboardPayload?.status?.terminal_state).toLowerCase();
    if (payloadStatus) return payloadStatus;
    const lastFailure = [...events].reverse().find((event) => ["failed", "error"].includes(normalizeStatus(event.status)) || value(event.event_type).includes("failed"));
    return lastFailure ? "failed" : context?.runtimeRunning ? "running" : "";
  }

  // A need-more-data outcome can still have a verified Decision Report. That
  // is a completed partial analysis, not a technical agent failure. Older
  // runs stored a decision_blocked event, so this guard also fixes their replay.
  function isCompletedPartialDecision(payload, terminal, nodeKey) {
    return nodeKey === "decision"
      && terminal === "need_more_data"
      && Boolean(payload?.zone_decision_dashboard?.decision_report);
  }

  function deriveNodeStatus(context, events, node) {
    const payload = context?.dashboardPayload;
    const nodeEvents = eventsForNode(events, node.key);
    const latest = nodeEvents.at(-1);
    const terminal = terminalState(context, events);
    const approval = payload?.zone_decision_dashboard?.approval_panel || {};
    const agent = agentForNode(payload, node.key);

    if (isCompletedPartialDecision(payload, terminal, node.key)) return "completed";

    if (node.key === "approval") {
      if (approval.approval_status === "pending_founder_approval" || terminal === "approval_pending") return "pending";
      if (approval.approval_status === "not_required") return "not_required";
    }
    if (latest) return isReusedEvent(latest, node.key) ? "reused" : normalizeStatus(latest.status);
    if (node.key === "evidence_gate") {
      if (terminal === "not_matched") return "blocked";
      if (terminal === "need_more_data") return "need_more_data";
      if (payload?.status?.readiness_status === "decision_ready") return "completed";
    }
    if (agent?.status) return normalizeStatus(agent.status);
    return "waiting";
  }

  function nodeStatusText(snapshot, node) {
    if (isCompletedPartialDecision(snapshot?.payload, snapshot?.terminal, node.key)) {
      return "Hoàn tất · Cần bổ sung dữ liệu";
    }
    return statusLabel(node.status);
  }

  function eventDuration(events, status) {
    if (!["completed", "failed", "blocked", "need_more_data", "not_required", "pending"].includes(status) || events.length < 2) return "";
    const start = Date.parse(events[0]?.timestamp || "");
    const end = Date.parse(events.at(-1)?.timestamp || "");
    if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "";
    const milliseconds = end - start;
    return milliseconds < 1000 ? `${milliseconds} ms` : `${(milliseconds / 1000).toFixed(milliseconds >= 10000 ? 0 : 1)} s`;
  }

  function observedHandoff(nodes, index) {
    const current = nodes[index];
    const next = nodes[index + 1];
    if (!current || !next || !["completed", "reused", "not_required", "pending"].includes(current.status)) return false;
    return next.events.some((event) => {
      const type = value(event.event_type).toLowerCase();
      return normalizeStatus(event.status) !== "waiting" && (type.includes("started") || Boolean(event.input_reference));
    });
  }

  function buildSnapshot(context) {
    const events = orderedEvents(context?.runtimeEvents || []);
    const nodes = PIPELINE.map((node) => {
      const nodeEvents = eventsForNode(events, node.key);
      const status = deriveNodeStatus(context, events, node);
      return {
        ...node,
        events: nodeEvents,
        status,
        duration: eventDuration(nodeEvents, status),
        latest: nodeEvents.at(-1) || null,
      };
    });
    return { events, nodes, terminal: terminalState(context, events) };
  }

  function selectedNodeKey(context, snapshot) {
    const requested = value(context?.selectedWorkflowNode, "all");
    if (PIPELINE.some((node) => node.key === requested)) return requested;

    // "all" used to expose the legacy technical event table in the right
    // panel. Agent Workflow is now a business-facing execution view: follow
    // the active node while running, the blocking node on failure, or the most
    // recent agent transcript for completed/replayed runs. Raw events remain
    // available only in Audit Log.
    if (context?.runtimeRunning) {
      const active = snapshot.nodes.find((node) => node.status === "running");
      if (active) return active.key;
    }
    if (["need_more_data", "failed", "blocked"].includes(snapshot.terminal)) {
      const blocked = snapshot.nodes.find((node) => ["need_more_data", "failed", "blocked"].includes(node.status));
      if (blocked) return blocked.key;
    }
    for (const key of ["decision", "risk", "finance"]) {
      if (eventsForNode(snapshot.events, key).length) return key;
    }
    return [...snapshot.nodes].reverse().find((node) => node.events.length)?.key || "evidence_gate";
  }

  function runOptions(context, events) {
    const runs = new Map();
    items(context?.workflowRuns).forEach((run) => {
      if (run?.run_id) runs.set(run.run_id, run);
    });
    const currentRunId = context?.selectedRunId || events.at(-1)?.run_id;
    if (currentRunId && !runs.has(currentRunId)) {
      runs.set(currentRunId, {
        run_id: currentRunId,
        run_status: context?.runtimeRunning ? "running" : terminalState(context, events),
        started_at: events[0]?.timestamp,
        finished_at: events.at(-1)?.timestamp,
      });
    }
    return [...runs.values()].sort((left, right) => Date.parse(right.started_at || right.finished_at || "") - Date.parse(left.started_at || left.finished_at || ""));
  }

  function caseOptions(context) {
    const seen = new Set();
    return items(context?.cases).flatMap((record) => {
      const id = value(record?.case_submission_id || record?.case_id || record?.latest_run?.case_id);
      if (!id || seen.has(id)) return [];
      seen.add(id);
      const label = value(record?.case_title || record?.customer_name || record?.label, id);
      const runId = value(record?.latest_run?.run_id);
      return [{ id, label, runId }];
    });
  }

  function renderHeader(context, snapshot) {
    // The active workflow selection is authoritative. Earlier intake and
    // dashboard data are kept for audit/replay, not for replacing a V2 case.
    const caseId = value(context?.selectedCaseId || context?.dashboardPayload?.meta?.case_id || context?.rawConfirmedIntake?.case_submission_id || context?.rawDraft?.case_submission_id, "Chưa chọn hồ sơ");
    const runId = value(context?.selectedRunId || snapshot.events.at(-1)?.run_id, "Chưa có run");
    const lastUpdate = snapshot.events.at(-1)?.timestamp;
    const runs = runOptions(context, snapshot.events);
    const cases = caseOptions(context);
    const status = snapshot.terminal === "running" ? "Đang xử lý" : statusLabel(snapshot.nodes.find((node) => node.status === "pending")?.status || (snapshot.terminal === "decision_ready" ? "completed" : snapshot.terminal));
    return `
      <header class="workflow-console__header">
        <label class="workflow-console__case-select">
          <span>Hồ sơ đang xem</span>
          <select data-action="select-workflow-case" aria-label="Chọn hồ sơ để xem tiến trình" ${cases.length ? "" : "disabled"}>
            ${cases.length ? cases.map((record) => `<option value="${escapeHTML(record.id)}" data-run-id="${escapeHTML(record.runId)}" ${record.id === caseId ? "selected" : ""}>${escapeHTML(record.label)} · ${escapeHTML(record.id)}</option>`).join("") : `<option>Chưa có hồ sơ</option>`}
          </select>
        </label>
        <dl class="workflow-console__run-meta">
          <div><dt>Run</dt><dd>${escapeHTML(runId)}</dd></div>
          <div><dt>Trạng thái</dt><dd>${escapeHTML(status)}</dd></div>
          <div><dt>Cập nhật cuối</dt><dd>${escapeHTML(lastUpdate ? formatTime(lastUpdate, true) : "Chưa có")}</dd></div>
        </dl>
        <label class="workflow-console__run-select">
          <span>Lịch sử run</span>
          <select data-action="select-run" aria-label="Chọn run lịch sử" ${runs.length ? "" : "disabled"}>
            ${runs.length ? runs.map((run) => `<option value="${escapeHTML(run.run_id)}" ${run.run_id === runId ? "selected" : ""}>${escapeHTML(run.run_id)} · ${escapeHTML(value(run.run_status, "đã lưu"))}</option>`).join("") : `<option>Chưa có run</option>`}
          </select>
        </label>
      </header>`;
  }

  function renderPipeline(snapshot, selectedKey) {
    return `
      <section class="workflow-console__pipeline-section" aria-labelledby="workflow-pipeline-title">
        <div class="workflow-console__section-heading">
          <div><span>LIVE PIPELINE</span><h3 id="workflow-pipeline-title">Năm giai đoạn xử lý</h3></div>
          <p>Connector chỉ sáng khi node kế tiếp đã nhận handoff trong runtime.</p>
        </div>
        <ol class="workflow-console__pipeline" aria-label="Pipeline năm node">
          ${snapshot.nodes.map((node, index) => {
            const nodeSummary = node.status === "reused"
              ? "Không chạy lại · dùng kết quả đã kiểm chứng"
              : node.latest
              ? `${node.events.length} runtime event đã ghi nhận`
              : "Giai đoạn này chưa bắt đầu";
            const handoffObserved = observedHandoff(snapshot.nodes, index);
            const connector = index < snapshot.nodes.length - 1
              ? `<span class="workflow-console__connector ${handoffObserved ? "is-complete" : ""}" aria-label="${handoffObserved ? "Đã bàn giao" : "Chưa bàn giao"}"></span>`
              : "";
            return `<li class="workflow-console__pipeline-item">
              <button type="button" class="workflow-console__node is-${node.status} ${selectedKey === node.key ? "is-selected" : ""}" data-action="select-node" data-node="${node.key}" aria-pressed="${selectedKey === node.key}" aria-label="${escapeHTML(node.label)}: ${escapeHTML(nodeStatusText(snapshot, node))}">
                <span class="workflow-console__node-index">0${index + 1}</span>
                <span class="workflow-console__node-state" aria-hidden="true">${statusIcon(node.status)}</span>
                <strong>${escapeHTML(node.label)}</strong>
                <em>${escapeHTML(nodeStatusText(snapshot, node))}${node.duration ? ` · ${escapeHTML(node.duration)}` : ""}</em>
                <small>${escapeHTML(nodeSummary)}</small>
              </button>${connector}
            </li>`;
          }).join("")}
        </ol>
      </section>`;
  }

  function semanticActivities(events, stage) {
    const activities = new Map();
    events.forEach((event) => {
      const activity = event?.semantic_activity;
      if (event?.event_type !== `${stage}_activity` || !activity?.activity_id) return;
      activities.set(activity.activity_id, activity);
    });
    return [...activities.values()];
  }

  function teamPackLabel(reference) {
    const [sheet, record = ""] = value(reference).split(":", 2);
    const labels = {
      "03_CUSTOMERS": "Khách hàng",
      "04_CONTRACTS": "Hợp đồng",
      "06_ORDERS": "Đơn hàng",
      "07_INVOICES": "Hóa đơn",
      "09_CASHFLOW": "Dòng tiền",
      "10_CREDIT_PROFILE": "Hồ sơ tín dụng",
      "11_BANK_PRODUCTS": "Sản phẩm tài chính",
      "13_RISK_RULES": "Quy tắc rủi ro",
      "14_ALERTS": "Cảnh báo",
    };
    const label = labels[sheet] || "Nguồn nghiệp vụ";
    if (!record) return `${label} trong Team Pack`;
    if (sheet === "09_CASHFLOW") return `${label} tháng ${record} trong Team Pack`;
    return `${label} ${record} trong Team Pack`;
  }

  function businessSourceLabels(activity) {
    if (activity.phase === "evidence") {
      return activity.title && !activity.title.startsWith("DOC-")
        ? [activity.title]
        : ["Tài liệu doanh nghiệp đã được cấp quyền"];
    }
    return items(activity.evidence_refs)
      .filter((reference) => !value(reference).startsWith("EVD-"))
      .map(teamPackLabel);
  }

  function formatBusinessValue(input) {
    if (typeof input === "number") return input.toLocaleString("en-US");
    if (Array.isArray(input)) return input.map(formatBusinessValue).join(", ");
    if (input && typeof input === "object") {
      return Object.entries(input)
        .map(([key, item]) => `${key.replaceAll("_", " ")}: ${formatBusinessValue(item)}`)
        .join(" · ");
    }
    return value(input, "—");
  }

  function artifactForStage(payload, stage) {
    const expectedKind = {
      finance: "finance_assessment",
      risk: "risk_assessment",
      decision: "decision_draft",
    }[stage];
    return Object.values(payload?.zone_agent_workflow?.workbench?.artifacts || {})
      .find((artifact) => artifact?.kind === expectedKind) || null;
  }

  function renderArtifactViewer(payload, stage) {
    const artifact = artifactForStage(payload, stage);
    if (!artifact) return "";
    const names = {
      finance_assessment: "Finance Assessment",
      risk_assessment: "Risk Assessment",
      decision_draft: "Decision Draft",
    };
    const name = names[artifact.kind] || "Kết quả đánh giá";
    const fields = [
      ["Tóm tắt", artifact.summary],
      ["Kết luận", artifact.recommendation],
      ["Tính toán", artifact.calculation],
      ["Quy tắc áp dụng", artifact.rule_codes],
      ["Chi tiết", artifact.payload],
    ].filter(([, item]) => item !== undefined && item !== null && formatBusinessValue(item) !== "");
    return `<details class="workflow-console__artifact"><summary>Xem ${escapeHTML(name)}</summary><section aria-label="${escapeHTML(name)}"><header><span>KẾT QUẢ BÀN GIAO</span><h5>${escapeHTML(name)}</h5></header><dl>${fields.map(([label, item]) => `<div><dt>${escapeHTML(label)}</dt><dd>${escapeHTML(formatBusinessValue(item))}</dd></div>`).join("")}</dl></section></details>`;
  }

  function renderAgentActivityFeed(events, stage, payload) {
    const activities = semanticActivities(events, stage);
    if (!activities.length) {
      const reusedEvent = [...events].reverse().find(
        (event) => nodeKeyForEvent(event) === stage && isReusedEvent(event, stage),
      );
      return reusedEvent ? renderReusedAgentActivity(reusedEvent, stage, payload, events) : "";
    }
    const active = activities.find((activity) => ["running", "started", "blocked"].includes(activity.status)) || activities.at(-1);
    const preflightBlocked = active.phase === "intake" && active.status === "blocked";
    const agentLabel = { finance: "FINANCE AGENT", risk: "RISK & COMPLIANCE AGENT", decision: "DECISION & PARTNER AGENT" }[stage] || "AGENT";
    const artifactViewer = renderArtifactViewer(payload, stage);
    return `<section class="workflow-console__activity-room" aria-label="Hoạt động trực tiếp của ${agentLabel}"><header class="workflow-console__activity-room-head"><div><span>EXECUTION TRANSCRIPT · ${agentLabel}</span><h4>${preflightBlocked ? "Pre-flight blocked" : "Mục tiêu hiện tại"}</h4><p>${escapeHTML(active.title)} · ${escapeHTML(active.summary)}</p></div><span class="workflow-console__activity-state is-${escapeHTML(normalizeStatus(active.status))}">${preflightBlocked ? "CHƯA CHẠY AGENT" : escapeHTML(statusLabel(normalizeStatus(active.status)))}</span></header><ol class="workflow-console__activity-timeline">${activities.map((activity) => {
      const result = activity.result || {};
      const sourceLabels = businessSourceLabels(activity);
      const metric = result.peak_funding_gap !== undefined
        ? `<small>Khoảng thiếu hụt vốn lớn nhất: ${escapeHTML(Number(result.peak_funding_gap).toLocaleString("en-US"))}${result.worst_month ? ` · ${escapeHTML(result.worst_month)}` : ""}</small>`
        : result.rule_codes?.length ? `<small>Rule hit: ${escapeHTML(result.rule_codes.join(", "))}${result.alert_count !== undefined ? ` · ${escapeHTML(String(result.alert_count))} alerts` : ""}</small>`
        : result.artifact_id ? `<small>Đã hoàn tất kết quả bàn giao.</small>` : "";
      const title = activity.phase === "team_pack" && sourceLabels.length ? sourceLabels[0] : activity.title;
      const source = sourceLabels.length && activity.phase !== "team_pack" ? `<small>Nguồn: ${escapeHTML(sourceLabels.join(" · "))}</small>` : "";
      return `<li class="workflow-console__activity-card is-${escapeHTML(normalizeStatus(activity.status))} ${activity.activity_id === active.activity_id ? "is-active" : ""}" data-activity-id="${escapeHTML(activity.activity_id)}"><span class="workflow-console__activity-marker">${escapeHTML(statusIcon(normalizeStatus(activity.status)))}</span><div><span class="workflow-console__activity-phase">${escapeHTML(activity.phase.replaceAll("_", " "))}</span><strong>${escapeHTML(title)}</strong><p>${escapeHTML(activity.summary)}</p>${source}${metric}</div></li>`;
    }).join("")}</ol>${artifactViewer}<footer class="workflow-console__activity-room-foot"><span>${activities.length} hoạt động nghiệp vụ đã ghi nhận</span><button type="button" data-action="completion-route" data-room="audit">TECHNICAL TRACE →</button></footer></section>`;
  }

  function stageBusinessLabel(stage) {
    return {
      finance: "Finance Agent",
      risk: "Risk Agent",
      decision: "Decision Agent",
    }[stage] || "bước tiếp theo";
  }

  function artifactBusinessLabel(stage) {
    return {
      finance: "Finance Assessment",
      risk: "Risk Assessment",
      decision: "Decision Draft",
    }[stage] || "kết quả đánh giá";
  }

  function revisionStartingStage(event, events) {
    const explicit = value(event?.rerun_starting_stage);
    if (explicit) return explicit;
    return ["finance", "risk", "decision"].find((candidate) =>
      events.some((item) => {
        const type = value(item?.event_type).toLowerCase();
        return nodeKeyForEvent(item) === candidate
          && !isReusedEvent(item, candidate)
          && (value(item?.execution_mode).toLowerCase() === "executed"
            || type === `${candidate}_revision_completed`);
      }),
    ) || "";
  }

  function renderReusedAgentActivity(event, stage, payload, events) {
    const agentLabel = {
      finance: "FINANCE AGENT",
      risk: "RISK & COMPLIANCE AGENT",
      decision: "DECISION & PARTNER AGENT",
    }[stage] || "AGENT";
    const artifactLabel = artifactBusinessLabel(stage);
    const startingStage = stageBusinessLabel(revisionStartingStage(event, events));
    const artifactViewer = renderArtifactViewer(payload, stage);
    return `<section class="workflow-console__activity-room is-reused" aria-label="Kết quả kế thừa của ${agentLabel}">
      <header class="workflow-console__activity-room-head">
        <div><span>EXECUTION TRANSCRIPT · ${agentLabel}</span><h4>Không cần chạy lại</h4><p>Thay đổi lần này bắt đầu từ ${escapeHTML(startingStage)}; kết quả đã kiểm chứng của bước này được giữ nguyên.</p></div>
        <span class="workflow-console__activity-state is-reused">KẾ THỪA</span>
      </header>
      <ol class="workflow-console__activity-timeline">
        <li class="workflow-console__activity-card is-reused is-active">
          <span class="workflow-console__activity-marker">↳</span>
          <div><span class="workflow-console__activity-phase">ARTIFACT</span><strong>Kế thừa ${escapeHTML(artifactLabel)}</strong><p>Hệ thống dùng lại kết quả đã được kiểm chứng ở phiên bản trước và chuyển tiếp cho bước bị ảnh hưởng.</p></div>
        </li>
      </ol>
      ${artifactViewer}
      <footer class="workflow-console__activity-room-foot"><span>Agent không được gọi lại trong phiên bản này</span><button type="button" data-action="completion-route" data-room="audit">TECHNICAL TRACE →</button></footer>
    </section>`;
  }

  function connectionBadge(context, snapshot) {
    if (context?.runtimeConnectionStatus === "reconnecting") return ["reconnecting", "ĐANG KẾT NỐI LẠI"];
    if (context?.runtimeRunning && context?.runtimeConnectionStatus === "live" && context?.runtimeHasLiveEvent && snapshot.events.length) return ["live", "LIVE"];
    return ["replay", "XEM LẠI"];
  }

  function renderConsole(context, snapshot, selectedKey) {
    const activityFeed = renderAgentActivityFeed(snapshot.events, selectedKey, context?.dashboardPayload);
    const [connectionTone, connectionLabel] = connectionBadge(context, snapshot);
    const selectedLabel = PIPELINE.find((node) => node.key === selectedKey)?.label || "Tiến trình thực thi";
    return `
      <section class="workflow-console__console" aria-labelledby="runtime-console-title">
        <div class="workflow-console__console-head">
          <div><span>HOẠT ĐỘNG AI VÀ HỆ THỐNG · REALTIME</span><h3 id="runtime-console-title">${escapeHTML(selectedLabel)}</h3></div>
          <div class="workflow-console__connection"><span class="is-${connectionTone}">${connectionLabel}</span><small>${snapshot.events.length} event đã ghi nhận</small></div>
        </div>
        <div class="workflow-console__activity-toolbar"><span>Luồng hoạt động đã được chuẩn hóa theo nghiệp vụ; dữ liệu kỹ thuật nằm trong Audit Log.</span><button type="button" data-action="completion-route" data-room="audit">MỞ TECHNICAL TRACE</button></div>
        <div class="workflow-console__viewport" data-console-viewport tabindex="0" aria-label="Runtime Activity Event theo thứ tự">
          ${activityFeed || `<div class="workflow-console__empty"><strong>Giai đoạn này chưa bắt đầu</strong><p>Execution transcript sẽ xuất hiện khi backend ghi nhận bước nghiệp vụ thật.</p></div>`}
        </div>
        <footer class="workflow-console__footer"><span>Execution transcript theo thứ tự thực thi</span><span>Chi tiết kỹ thuật và event đã mask nằm trong Audit Log.</span></footer>
      </section>`;
  }

  function gateStepCopy(selectedKey, event) {
    const status = normalizeStatus(event?.status);
    const type = value(event?.event_type).toLowerCase();
    if (selectedKey === "evidence_gate") {
      if (["blocked", "failed", "need_more_data"].includes(status)) {
        return {
          title: "Cần bổ sung hồ sơ",
          summary: value(event?.summary, "Hồ sơ chưa đủ điều kiện để chuyển sang bước phân tích."),
        };
      }
      if (type.includes("started")) {
        return {
          title: "Tiếp nhận và kiểm tra hồ sơ",
          summary: "Đang kiểm tra tính đầy đủ và phạm vi bằng chứng được phép sử dụng.",
        };
      }
      return {
        title: "Hoàn tất kiểm tra đầu vào",
        summary: "Hồ sơ đã được chuẩn hóa và sẵn sàng chuyển tới Finance Agent.",
      };
    }
    if (type.includes("decision_report_finalized") || type.includes("decision_card_finalized")) {
      return {
        title: "Báo cáo quyết định đã sẵn sàng",
        summary: "Decision Agent đã hoàn tất báo cáo có dẫn chứng và chuyển tới Founder xem xét.",
      };
    }
    if (type.includes("not_required")) {
      return {
        title: "Không cần Founder phê duyệt",
        summary: "Kết quả đã được ghi nhận mà không phát sinh một quyết định quản trị bắt buộc.",
      };
    }
    if (status === "completed") {
      return {
        title: "Đã ghi nhận quyết định",
        summary: "Quyết định của Founder đã được lưu vào lịch sử hồ sơ.",
      };
    }
    return {
      title: "Chờ Founder xem xét",
      summary: "Decision Report và các điều kiện bảo vệ đã sẵn sàng để Founder quyết định.",
    };
  }

  function recommendationLabel(payload) {
    const recommendation = value(
      payload?.zone_decision_dashboard?.decision_report?.recommendation
      || payload?.zone_decision_dashboard?.decision_card?.recommended_decision,
    ).toLowerCase();
    return {
      accept: "Chấp nhận",
      accept_with_conditions: "Chấp nhận có điều kiện",
      reject: "Từ chối",
      need_more_data: "Cần bổ sung dữ liệu",
    }[recommendation] || "Đang chờ kết luận";
  }

  function renderGateBusinessView(context, snapshot, selectedKey) {
    const node = snapshot.nodes.find((item) => item.key === selectedKey);
    const nodeEvents = eventsForNode(snapshot.events, selectedKey);
    const [connectionTone, connectionLabel] = connectionBadge(context, snapshot);
    const isEvidence = selectedKey === "evidence_gate";
    const payload = context?.dashboardPayload;
    const missingEvidence = items(payload?.zone_input_data?.data_health?.missing_evidence);
    const title = isEvidence ? "Kiểm tra hồ sơ đầu vào" : "Quyết định của Founder";
    const eyebrow = isEvidence ? "CỔNG DỮ LIỆU" : "CỔNG PHÊ DUYỆT";
    const currentSummary = isEvidence
      ? (missingEvidence.length
        ? `Còn ${missingEvidence.length} nhóm bằng chứng cần bổ sung.`
        : "Hồ sơ đã qua kiểm tra tính đầy đủ và phạm vi sử dụng.")
      : `${recommendationLabel(payload)} · ${statusLabel(node?.status || "waiting")}.`;
    const steps = nodeEvents.length
      ? nodeEvents.map((event) => {
          const copy = gateStepCopy(selectedKey, event);
          const eventStatus = normalizeStatus(event.status);
          return `<li class="workflow-console__gate-step is-${escapeHTML(eventStatus)}">
            <span aria-hidden="true">${escapeHTML(statusIcon(eventStatus))}</span>
            <div><strong>${escapeHTML(copy.title)}</strong><p>${escapeHTML(copy.summary)}</p><small>${escapeHTML(formatTime(event.timestamp))} · ${escapeHTML(statusLabel(eventStatus))}</small></div>
          </li>`;
        }).join("")
      : `<li class="workflow-console__gate-step is-waiting"><span aria-hidden="true">○</span><div><strong>Chưa bắt đầu</strong><p>Node này chưa nhận dữ liệu từ bước trước.</p></div></li>`;
    return `<section class="workflow-console__gate-view" aria-labelledby="gate-business-title">
      <header class="workflow-console__gate-head">
        <div><span>${eyebrow}</span><h3 id="gate-business-title">${title}</h3><p>${escapeHTML(currentSummary)}</p></div>
        <span class="workflow-console__connection"><span class="is-${connectionTone}">${connectionLabel}</span></span>
      </header>
      <ol class="workflow-console__gate-steps" data-console-viewport>${steps}</ol>
      <footer class="workflow-console__gate-footer"><span>${nodeEvents.length} bước nghiệp vụ đã ghi nhận</span><button type="button" data-action="completion-route" data-room="audit">Xem nhật ký kỹ thuật →</button></footer>
    </section>`;
  }

  function renderProgressPanel(context, snapshot, selectedKey) {
    return ["evidence_gate", "approval"].includes(selectedKey)
      ? renderGateBusinessView(context, snapshot, selectedKey)
      : renderConsole(context, snapshot, selectedKey);
  }

  function renderActivitySplit(context, snapshot, selectedKey) {
    const showsAgentTerminal = ["finance", "risk", "decision"].includes(selectedKey);
    if (!showsAgentTerminal) {
      return `<div class="workflow-console__activity-split is-gate">
        <div class="workflow-console__activity-panel is-progress" data-runtime-progress-panel>${renderProgressPanel(context, snapshot, selectedKey)}</div>
      </div>`;
    }
    const terminal = window.OPCMISAgentTerminal?.render(
      context,
      snapshot.events,
      selectedKey,
    ) || "";
    return `<div class="workflow-console__activity-split">
      <div class="workflow-console__activity-panel is-terminal" data-runtime-terminal-panel>${terminal}</div>
      <div class="workflow-console__activity-panel is-progress" data-runtime-progress-panel>${renderConsole(context, snapshot, selectedKey)}</div>
    </div>`;
  }

  function patchAgentProgress(panel, nextMarkup) {
    if (typeof document === "undefined" || typeof panel?.querySelector !== "function") return false;
    const template = document.createElement("template");
    template.innerHTML = nextMarkup.trim();
    const currentConsole = panel.querySelector(".workflow-console__console");
    const nextConsole = template.content.firstElementChild;
    const currentViewport = currentConsole?.querySelector("[data-console-viewport]");
    const nextViewport = nextConsole?.querySelector("[data-console-viewport]");
    const currentRoom = currentViewport?.querySelector(".workflow-console__activity-room");
    const nextRoom = nextViewport?.querySelector(".workflow-console__activity-room");
    if (!currentConsole || !nextConsole || !currentRoom || !nextRoom) return false;

    const currentHead = currentConsole.querySelector(".workflow-console__console-head");
    const nextHead = nextConsole.querySelector(".workflow-console__console-head");
    if (currentHead && nextHead && currentHead.innerHTML !== nextHead.innerHTML) {
      currentHead.innerHTML = nextHead.innerHTML;
    }
    const currentRoomHead = currentRoom.querySelector(".workflow-console__activity-room-head");
    const nextRoomHead = nextRoom.querySelector(".workflow-console__activity-room-head");
    if (currentRoomHead && nextRoomHead && currentRoomHead.innerHTML !== nextRoomHead.innerHTML) {
      currentRoomHead.innerHTML = nextRoomHead.innerHTML;
    }

    const currentTimeline = currentRoom.querySelector(".workflow-console__activity-timeline");
    const nextTimeline = nextRoom.querySelector(".workflow-console__activity-timeline");
    if (!currentTimeline || !nextTimeline) return false;
    const currentCards = new Map(
      [...currentTimeline.querySelectorAll("[data-activity-id]")]
        .map((card) => [card.dataset.activityId, card]),
    );
    [...nextTimeline.querySelectorAll("[data-activity-id]")].forEach((nextCard) => {
      const currentCard = currentCards.get(nextCard.dataset.activityId);
      if (!currentCard) {
        currentTimeline.append(nextCard.cloneNode(true));
        return;
      }
      if (currentCard.outerHTML !== nextCard.outerHTML) {
        currentCard.className = nextCard.className;
        currentCard.innerHTML = nextCard.innerHTML;
      }
      currentCards.delete(nextCard.dataset.activityId);
    });
    currentCards.forEach((card) => card.remove());

    const currentArtifact = currentRoom.querySelector(".workflow-console__artifact");
    const nextArtifact = nextRoom.querySelector(".workflow-console__artifact");
    if (!currentArtifact && nextArtifact) {
      currentRoom.querySelector(".workflow-console__activity-room-foot")?.before(nextArtifact.cloneNode(true));
    } else if (currentArtifact && !nextArtifact) {
      currentArtifact.remove();
    } else if (currentArtifact && nextArtifact && currentArtifact.innerHTML !== nextArtifact.innerHTML) {
      const wasOpen = currentArtifact.open;
      currentArtifact.innerHTML = nextArtifact.innerHTML;
      currentArtifact.open = wasOpen;
    }
    const currentFoot = currentRoom.querySelector(".workflow-console__activity-room-foot");
    const nextFoot = nextRoom.querySelector(".workflow-console__activity-room-foot");
    if (currentFoot && nextFoot && currentFoot.innerHTML !== nextFoot.innerHTML) {
      currentFoot.innerHTML = nextFoot.innerHTML;
    }
    return true;
  }

  function applyRuntimeBatch(root, context, detail = {}) {
    if (!root || !context) return;
    context.runtimeEvents = items(detail.events);
    context.selectedRunId = detail.selectedRunId || context.selectedRunId;
    context.runtimeConnectionStatus = detail.connectionStatus || context.runtimeConnectionStatus;
    context.runtimeHasLiveEvent = Boolean(detail.hasLiveEvent);
    context.runtimeRunning = Boolean(detail.running);
    const snapshot = buildSnapshot(context);
    const semanticEvents = snapshot.events.filter(
      (event) => value(event?.event_type).toLowerCase() !== "terminal_message_delta",
    );
    const semanticSnapshot = buildSnapshot({ ...context, runtimeEvents: semanticEvents });
    const selectedKey = selectedNodeKey(context, semanticSnapshot);
    const pipelinePanel = root.querySelector("[data-runtime-pipeline-panel]");
    const terminalPanel = root.querySelector("[data-runtime-terminal-panel]");
    const progressPanel = root.querySelector("[data-runtime-progress-panel]");

    if (pipelinePanel) {
      const nextPipelineMarkup = renderPipeline(semanticSnapshot, selectedKey);
      if (pipelinePanel.__opcRuntimeMarkup !== nextPipelineMarkup) {
        pipelinePanel.innerHTML = nextPipelineMarkup;
        pipelinePanel.__opcRuntimeMarkup = nextPipelineMarkup;
      }
    }

    if (terminalPanel && ["finance", "risk", "decision"].includes(selectedKey)) {
      const previousViewport = typeof terminalPanel.querySelector === "function"
        ? terminalPanel.querySelector("[data-agent-terminal-viewport]")
        : null;
      const previousScrollTop = previousViewport?.scrollTop || 0;
      const wasFollowing = context.terminalAutoFollow !== false
        && (!previousViewport || previousViewport.scrollHeight - previousViewport.scrollTop - previousViewport.clientHeight <= 32);
      const patched = window.OPCMISAgentTerminal?.patch?.(
        terminalPanel,
        context,
        snapshot.events,
        selectedKey,
      ) === true;
      if (!patched) {
        terminalPanel.innerHTML = window.OPCMISAgentTerminal?.render(
          context,
          snapshot.events,
          selectedKey,
        ) || "";
      }
      if (!patched && typeof terminalPanel.querySelector === "function") {
        window.OPCMISAgentTerminal?.bind(terminalPanel, context);
        const nextViewport = terminalPanel.querySelector("[data-agent-terminal-viewport]");
        if (nextViewport) {
          nextViewport.scrollTop = wasFollowing ? nextViewport.scrollHeight : previousScrollTop;
        }
      }
    }
    if (progressPanel) {
      const previousViewport = typeof progressPanel.querySelector === "function"
        ? progressPanel.querySelector("[data-console-viewport]")
        : null;
      const previousScrollTop = previousViewport?.scrollTop || 0;
      const nextMarkup = renderProgressPanel(context, semanticSnapshot, selectedKey);
      const progressChanged = progressPanel.__opcRuntimeMarkup !== nextMarkup;
      if (progressChanged) {
        const patched = patchAgentProgress(progressPanel, nextMarkup);
        if (!patched) progressPanel.innerHTML = nextMarkup;
        progressPanel.__opcRuntimeMarkup = nextMarkup;
      }
      if (progressChanged && typeof progressPanel.querySelector === "function") {
        const nextViewport = progressPanel.querySelector("[data-console-viewport]");
        if (nextViewport) {
          nextViewport.scrollTop = context.runtimeAutoScroll
            ? nextViewport.scrollHeight
            : previousScrollTop;
        }
      }
    }
  }

  function completionConfig(context, snapshot) {
    const state = snapshot.terminal;
    const missing = [
      ...items(context?.dashboardPayload?.zone_input_data?.data_health?.missing_evidence),
      ...items(context?.dashboardPayload?.zone_agent_workflow?.agents).flatMap((agent) => items(agent?.missing_evidence)),
    ].filter((item, index, array) => array.indexOf(item) === index).slice(0, 3);
    if (state === "decision_ready") return { tone: "success", eyebrow: "RUN HOÀN TẤT", title: "Phân tích đã hoàn tất", copy: "Kết quả và hành động đề xuất đã sẵn sàng.", action: "XEM KẾT QUẢ PHÂN TÍCH", room: "overview", focus: "decision-board" };
    if (state === "approval_pending") return { tone: "attention", eyebrow: "FOUNDER GATE", title: "Khuyến nghị đã sẵn sàng · cần Founder xem xét", copy: "Workflow đang chờ quyết định quản trị tại Tổng quan hồ sơ.", action: "XEM VÀ PHÊ DUYỆT", room: "overview", focus: "founder-gate" };
    if (state === "need_more_data") {
      const guidance = safeStopGuidance(missing);
      return { tone: "warning", eyebrow: "SAFE STOP", title: guidance.title, copy: guidance.copy, action: guidance.action, room: "input", focus: "blocker" };
    }
    if (state === "not_matched") return { tone: "warning", eyebrow: "ENTITY REVIEW", title: "Chưa xác định được đối tượng phù hợp trong dữ liệu OPC", copy: "Kiểm tra lại thông tin nhận diện khách hàng và phạm vi hồ sơ.", action: "KIỂM TRA THÔNG TIN HỒ SƠ", room: "input", focus: "matching" };
    if (state === "failed") return { tone: "critical", eyebrow: "RUNTIME FAILED", title: "Workflow gặp lỗi kỹ thuật", copy: "Dữ liệu và runtime event đã nhận vẫn được giữ lại.", action: "THỬ LẠI", room: "agents", focus: "" };
    return null;
  }

  function safeStopGuidance(missing) {
    const first = String(missing[0] || "").trim();
    const guidance = {
      "RR-005": {
        title: "Chưa thể chốt nhu cầu phê duyệt tài chính",
        copy: "Cần bổ sung số tiền cần Founder quyết định, hồ sơ tín dụng liên quan hoặc lịch thu-chi đủ rõ. Nếu thiếu dữ liệu này, hệ thống không thể xác định ngưỡng phê duyệt tài chính.",
        action: "BỔ SUNG DỮ LIỆU TÀI CHÍNH",
      },
      order_revenue_schedule: {
        title: "Chưa có lịch thu theo hợp đồng",
        copy: "Cần bổ sung lịch thanh toán hoặc đơn hàng có mốc thu tiền. Nếu chưa có lịch thu, Finance Agent không thể đánh giá dòng tiền theo thời điểm.",
        action: "BỔ SUNG LỊCH THANH TOÁN",
      },
      cashflow: {
        title: "Chưa đủ dữ liệu dòng tiền",
        copy: "Cần bổ sung dữ liệu thu, chi hoặc số dư tiền mặt liên quan. Nếu thiếu, hệ thống không thể đánh giá áp lực vốn và dự trữ tiền mặt.",
        action: "BỔ SUNG DỮ LIỆU DÒNG TIỀN",
      },
    };
    return guidance[first] || {
      title: "Chưa thể hoàn tất đánh giá",
      copy: "Hồ sơ còn thiếu bằng chứng bắt buộc. Mở Input Data để xem và bổ sung đúng tài liệu hoặc trường dữ liệu đang thiếu.",
      action: "MỞ INPUT DATA",
    };
  }

  function renderCompletionBanner(context, snapshot) {
    const config = completionConfig(context, snapshot);
    if (!config || context?.runtimeRunning) return "";
    const caseId = value(context?.selectedCaseId || context?.dashboardPayload?.meta?.case_id);
    const runId = value(context?.selectedRunId || snapshot.events.at(-1)?.run_id);
    const finishedAt = snapshot.events.at(-1)?.timestamp;
    const retryAllowed = config.tone === "critical" && context?.currentUser?.role === "admin" && caseId;
    return `<section class="workflow-console__completion is-${config.tone}" tabindex="-1" data-completion-state="${snapshot.terminal}" ${config.tone === "critical" ? 'role="alert"' : 'role="status"'}>
      <div class="workflow-console__completion-mark" aria-hidden="true">${config.tone === "success" ? "✓" : config.tone === "critical" ? "×" : "!"}</div>
      <div><span>${config.eyebrow}</span><h3>${escapeHTML(config.title)}</h3><p>${escapeHTML(config.copy)}</p>${finishedAt ? `<small>Hoàn tất lúc ${escapeHTML(formatTime(finishedAt, true))}</small>` : ""}</div>
      <div class="workflow-console__completion-actions">
        ${retryAllowed ? `<button type="button" class="workflow-console__button is-primary" data-action="retry-run" data-case-id="${escapeHTML(caseId)}">${config.action}</button>` : config.tone !== "critical" ? `<button type="button" class="workflow-console__button is-primary" data-action="completion-route" data-room="${config.room}" data-case-id="${escapeHTML(caseId)}" data-run-id="${escapeHTML(runId)}" data-focus="${config.focus}">${config.action}</button>` : ""}
        ${config.tone === "critical" ? `<button type="button" class="workflow-console__button" data-action="export-log" data-format="txt">XUẤT LOG LỖI</button>` : `<button type="button" class="workflow-console__button" data-action="resume-log">Tiếp tục xem log</button>`}
      </div>
    </section>`;
  }

  function renderEmpty(context) {
    return `<div class="workflow-console--empty"><div><h2>Chưa có phiên phân tích để theo dõi</h2><p>Mở Input Data, xác nhận hồ sơ và chạy workflow để nhận lifecycle event thật.</p><button type="button" class="workflow-console__button is-primary" data-action="completion-route" data-room="input" data-case-id="${escapeHTML(context?.selectedCaseId)}">MỞ INPUT DATA</button></div></div>`;
  }

  function bindInteractions(context) {
    if (typeof document === "undefined") return;
    const root = document.querySelector("[data-workflow-console-root]");
    if (!root || root.dataset.bound === "true") return;
    root.dataset.bound = "true";
    const viewport = root.querySelector("[data-console-viewport]");
    window.OPCMISAgentTerminal?.bind(root, context);
    if (window.OPCMISRuntimeBatchHandler) {
      window.removeEventListener("opc:runtime-batch", window.OPCMISRuntimeBatchHandler);
    }
    window.OPCMISRuntimeBatchHandler = (event) => {
      if (root.isConnected === false) return;
      applyRuntimeBatch(root, context, event?.detail || {});
    };
    window.addEventListener("opc:runtime-batch", window.OPCMISRuntimeBatchHandler);

    root.addEventListener("click", (event) => {
      const control = event.target.closest("[data-action]");
      if (!control) return;
      const action = control.dataset.action;
      if (action === "select-node") context?.actions?.selectWorkflowNode(control.dataset.node);
      if (action === "export-log") context?.actions?.exportRuntimeLog(control.dataset.format || "txt");
      if (action === "completion-route") context?.actions?.navigateWorkflowCompletion(control.dataset.room, control.dataset.caseId, control.dataset.runId, control.dataset.focus);
      if (action === "retry-run") context?.actions?.retryWorkflowCase(control.dataset.caseId);
      if (action === "resume-log") viewport?.scrollIntoView({ behavior: "smooth", block: "center" });
    });

    root.addEventListener("change", (event) => {
      if (event.target.matches("[data-action='select-run']")) context?.actions?.selectWorkflowRun(event.target.value);
      if (event.target.matches("[data-action='select-workflow-case']")) {
        const option = event.target.selectedOptions?.[0];
        context?.actions?.selectWorkflowCase(event.target.value, option?.dataset?.runId || "");
      }
    });

    if (context?.runtimeAutoScroll && viewport) viewport.scrollTop = viewport.scrollHeight;
  }

  function renderRoom(context = {}) {
    const snapshot = buildSnapshot(context);
    if (!context.dashboardPayload && !snapshot.events.length && !context.runtimeRunning) {
      const markup = `<section class="workflow-console" data-workflow-console-root aria-label="Agent Workflow">
        ${renderHeader(context, snapshot)}
        ${renderEmpty(context)}
      </section>`;
      if (typeof queueMicrotask === "function") queueMicrotask(() => bindInteractions(context));
      return markup;
    }
    const selectedKey = selectedNodeKey(context, snapshot);
    const markup = `<section class="workflow-console" data-workflow-console-root aria-label="Agent Workflow">
      ${renderHeader(context, snapshot)}
      <div data-runtime-pipeline-panel>${renderPipeline(snapshot, selectedKey)}</div>
      ${renderActivitySplit(context, snapshot, selectedKey)}
      ${renderCompletionBanner(context, snapshot)}
    </section>`;
    if (typeof queueMicrotask === "function") queueMicrotask(() => bindInteractions(context));
    return markup;
  }

  rooms.agents = { render: renderRoom, bindInteractions, applyRuntimeBatch };
})();
