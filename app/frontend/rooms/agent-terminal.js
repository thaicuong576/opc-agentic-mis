(function registerAgentTerminal() {
  const CATEGORY_LABELS = {
    system: "SYSTEM",
    reasoning: "REASONING",
    observation: "OBSERVATION",
    hypothesis: "HYPOTHESIS",
    tool: "TOOL",
    result: "RESULT",
    agent: "AGENT",
    artifact: "ARTIFACT",
    handoff: "HANDOFF",
    caution: "CAUTION",
    error: "ERROR",
  };

  const TOOL_FIELD_LABELS = {
    sheet: "sheet",
    sheet_name: "sheet",
    document_label: "hồ sơ",
    record_count: "số bản ghi",
    rule_codes: "quy tắc",
    alert_count: "cảnh báo",
    risk_level: "mức rủi ro",
    artifact_type: "đầu ra",
    peak_funding_gap: "khoảng thiếu hụt vốn",
    peak_funding_month: "thời điểm",
  };

  function value(input, fallback = "") {
    return input === null || input === undefined || input === ""
      ? fallback
      : String(input);
  }

  function items(input) {
    if (Array.isArray(input)) return input.filter(Boolean);
    return input === null || input === undefined || input === "" ? [] : [input];
  }

  function escapeHTML(input, fallback = "") {
    return value(input, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function eventKey(event, index) {
    return value(
      event?.event_id
        || (event?.run_id && event?.sequence_no
          ? `${event.run_id}:${event.sequence_no}`
          : "")
        || event?.span_id,
      `terminal-event-${index}`,
    );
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
        if (Number.isFinite(leftSequence) && Number.isFinite(rightSequence)) {
          return leftSequence - rightSequence;
        }
        return Date.parse(left.event.timestamp || "")
          - Date.parse(right.event.timestamp || "")
          || left.index - right.index;
      })
      .map(({ event }) => event);
  }

  function nodeKeyForEvent(event) {
    const stage = value(event?.stage).toLowerCase().replaceAll("-", "_");
    const type = value(event?.event_type).toLowerCase();
    if (stage.includes("finance")) return "finance";
    if (stage.includes("risk")) return "risk";
    if (stage.includes("decision") && stage !== "decision_card") return "decision";
    if (
      stage === "approval"
      || stage === "decision_card"
      || type.includes("approval")
      || type.includes("decision_card")
    ) return "approval";
    if (["intake", "match", "package", "evidence_gate"].includes(stage)) {
      return "evidence_gate";
    }
    return "system";
  }

  function categoryForEvent(event) {
    const explicit = value(event?.terminal_category).toLowerCase();
    if (CATEGORY_LABELS[explicit]) return explicit;
    // Historical runtime records did not have a public terminal contract.
    // Never infer operator-visible reasoning from technical status or summary.
    return "";
  }

  function safeToolFields(toolCalls) {
    const allowed = new Set(Object.keys(TOOL_FIELD_LABELS));
    return items(toolCalls).flatMap((call) => {
      if (!call || typeof call !== "object") return [];
      const fields = Object.entries(call).filter(
        ([key, fieldValue]) => allowed.has(key)
          && fieldValue !== null
          && fieldValue !== undefined
          && fieldValue !== "",
      ).map(([key, fieldValue]) => [TOOL_FIELD_LABELS[key], fieldValue]);
      if (!fields.length) return [];
      return [{
        name: value(call.tool_name || call.name, "tool"),
        fields,
      }];
    });
  }

  function terminalRows(events, selectedKey = "all") {
    const rows = [];
    const messageRows = new Map();

    orderedEvents(events).forEach((event, index) => {
      if (selectedKey !== "all" && nodeKeyForEvent(event) !== selectedKey) return;
      const category = categoryForEvent(event);
      if (!category) return;

      const type = value(event.event_type);
      const messageId = value(event.message_id);
      const isMessage = type === "terminal_message_delta"
        || type === "terminal_message_completed"
        || type === "terminal_message_started";

      if (isMessage && messageId) {
        let row = messageRows.get(messageId);
        if (!row) {
          row = {
            key: `message:${messageId}`,
            messageId,
            category,
            kind: value(event.terminal_kind),
            text: "",
            status: "running",
            timestamp: event.timestamp,
            evidenceRefs: items(event.evidence_refs),
            whyItMatters: value(event.why_it_matters),
            nextAction: value(event.next_action),
            confidence: value(event.confidence),
            toolDetails: [],
            sequence: Number(event.sequence_no) || index,
          };
          messageRows.set(messageId, row);
          rows.push(row);
        }
        row.category = category || row.category;
        row.kind = value(event.terminal_kind, row.kind);
        row.evidenceRefs = items(event.evidence_refs).length
          ? items(event.evidence_refs)
          : row.evidenceRefs;
        row.whyItMatters = value(event.why_it_matters, row.whyItMatters);
        row.nextAction = value(event.next_action, row.nextAction);
        row.confidence = value(event.confidence, row.confidence);
        if (type === "terminal_message_delta") {
          row.text += value(event.terminal_delta || event.summary);
        }
        if (type === "terminal_message_completed") {
          // Persisted completed text is authoritative during live merge and replay.
          row.text = value(event.terminal_text || event.summary, row.text);
          row.status = "completed";
        }
        return;
      }

      rows.push({
        key: eventKey(event, index),
        messageId: messageId || eventKey(event, index),
        category,
        kind: value(event.terminal_kind),
        text: value(event.terminal_text || event.summary || event.label),
        status: value(event.status, "running"),
        timestamp: event.timestamp,
        evidenceRefs: items(event.evidence_refs),
        whyItMatters: value(event.why_it_matters),
        nextAction: value(event.next_action),
        confidence: value(event.confidence),
        toolDetails: safeToolFields(event.tool_calls),
        sequence: Number(event.sequence_no) || index,
      });
    });

    return rows.sort((left, right) => left.sequence - right.sequence);
  }

  function formatTime(input) {
    if (!input) return "--:--:--";
    const date = new Date(input);
    if (Number.isNaN(date.getTime())) return "--:--:--";
    return new Intl.DateTimeFormat("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).format(date);
  }

  function connectionState(context) {
    if (
      context?.runtimeRunning
      && context?.runtimeConnectionStatus === "live"
      && context?.runtimeHasLiveEvent
    ) return ["live", "LIVE"];
    if (context?.runtimeConnectionStatus === "reconnecting") {
      return ["reconnecting", "ĐANG KẾT NỐI LẠI"];
    }
    if (context?.runtimeRunning) return ["connecting", "ĐANG KẾT NỐI"];
    return ["replay", "XEM LẠI"];
  }

  function reusedState(events, selectedKey) {
    if (!["finance", "risk", "decision"].includes(selectedKey)) return null;
    return [...orderedEvents(events)].reverse().find((event) => {
      if (nodeKeyForEvent(event) !== selectedKey) return false;
      return value(event?.execution_mode).toLowerCase() === "reused"
        || value(event?.event_type).toLowerCase() === `${selectedKey}_revision_reused`;
    }) || null;
  }

  function stageLabel(stage) {
    return {
      finance: "Finance Agent",
      risk: "Risk Agent",
      decision: "Decision Agent",
    }[stage] || "bước tiếp theo";
  }

  function artifactLabel(stage) {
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
        const reused = value(item?.execution_mode).toLowerCase() === "reused"
          || type === `${candidate}_revision_reused`;
        return nodeKeyForEvent(item) === candidate
          && !reused
          && (value(item?.execution_mode).toLowerCase() === "executed"
            || type === `${candidate}_revision_completed`);
      }),
    ) || "";
  }

  function renderToolDetails(details) {
    if (!details.length) return "";
    return `<div class="agent-terminal__tool-details">${details.map((tool) => `
      <div><strong>$ ${escapeHTML(tool.name)}</strong>${tool.fields.map(([key, fieldValue]) => {
        const displayValue = Array.isArray(fieldValue)
          ? fieldValue.join(", ")
          : typeof fieldValue === "object"
            ? JSON.stringify(fieldValue)
            : fieldValue;
        return `<span><i>${escapeHTML(key)}</i>${escapeHTML(displayValue)}</span>`;
      }).join("")}</div>`).join("")}</div>`;
  }

  function evidenceSummary(evidenceRefs) {
    const count = items(evidenceRefs).length;
    return count ? `${count} nguồn bằng chứng đã đối chiếu` : "";
  }

  function renderRow(row, showCursor = false) {
    const label = CATEGORY_LABELS[row.category] || "AGENT";
    const isStreaming = showCursor && row.status === "running" && row.text;
    return `<article class="agent-terminal__entry is-${escapeHTML(row.category)}" data-message-id="${escapeHTML(row.messageId)}">
      <div class="agent-terminal__entry-meta">
        <time>${escapeHTML(formatTime(row.timestamp))}</time>
        <span>${escapeHTML(label)}</span>
        ${row.kind ? `<em>${escapeHTML(row.kind)}</em>` : ""}
      </div>
      <div class="agent-terminal__entry-body">
        <p>${escapeHTML(row.text)}${isStreaming ? '<span class="agent-terminal__cursor" aria-hidden="true"></span>' : ""}</p>
        ${row.whyItMatters ? `<small><b>Vì sao:</b> ${escapeHTML(row.whyItMatters)}</small>` : ""}
        ${row.nextAction ? `<small><b>Tiếp theo:</b> ${escapeHTML(row.nextAction)}</small>` : ""}
        ${row.evidenceRefs.length ? `<small><b>Nguồn:</b> ${escapeHTML(evidenceSummary(row.evidenceRefs))}</small>` : ""}
        ${renderToolDetails(row.toolDetails)}
      </div>
    </article>`;
  }

  function render(context = {}, events = [], selectedKey = "all") {
    const rows = terminalRows(events, selectedKey);
    const reused = reusedState(events, selectedKey);
    const [connectionTone, connectionLabel] = connectionState(context);
    const runId = value(context?.selectedRunId || orderedEvents(events).at(-1)?.run_id, "Chưa có run");
    const title = reused ? "Không chạy lại trong phiên bản này" : "Quan sát agent đang làm việc";
    const statusTone = reused ? "reused" : connectionTone;
    const statusLabel = reused ? "KẾ THỪA" : connectionLabel;
    const reusedStartingStage = stageLabel(revisionStartingStage(reused, events));
    return `<section class="agent-terminal" aria-labelledby="agent-terminal-title">
      <header class="agent-terminal__header">
        <div>
          <span>AGENT LIVE TERMINAL</span>
          <h3 id="agent-terminal-title">${title}</h3>
        </div>
        <div class="agent-terminal__status">
          <span class="is-${statusTone}">${statusLabel}</span>
          <small>${escapeHTML(runId)}</small>
        </div>
      </header>
      <div class="agent-terminal__viewport" data-agent-terminal-viewport role="log" aria-live="polite" aria-relevant="additions text" tabindex="0">
        ${rows.length
          ? rows.map((row, index) => renderRow(row, index === rows.length - 1)).join("")
          : reused
          ? `<div class="agent-terminal__reused"><span>↳</span><strong>${escapeHTML(artifactLabel(selectedKey))} được kế thừa</strong><p>Thay đổi lần này bắt đầu từ ${escapeHTML(reusedStartingStage)}, nên ${escapeHTML(stageLabel(selectedKey))} không chạy lại. Hệ thống dùng kết quả đã được kiểm chứng ở phiên bản trước.</p></div>`
          : '<div class="agent-terminal__empty"><span>$</span><p>Chưa có hoạt động terminal cho node này.</p></div>'}
      </div>
      <footer class="agent-terminal__footer">
        <span>${reused ? "Không phát sinh narration hoặc tool call vì agent không được thực thi" : "Lời dẫn giải công khai · tool/result thật · không hiển thị private chain-of-thought"}</span>
        ${reused ? "" : `<button type="button" data-terminal-action="follow">${context?.terminalAutoFollow === false ? "THEO DÕI TIẾP" : "AUTO-FOLLOW"}</button>`}
      </footer>
    </section>`;
  }

  function patch(root, context = {}, events = [], selectedKey = "all") {
    if (!root || typeof root.querySelector !== "function") return false;
    const terminal = root.querySelector(".agent-terminal");
    const viewport = terminal?.querySelector("[data-agent-terminal-viewport]");
    if (!terminal || !viewport || typeof viewport.querySelectorAll !== "function") return false;

    const rows = terminalRows(events, selectedKey);
    const existing = new Map(
      [...viewport.querySelectorAll("[data-message-id]")]
        .map((entry) => [entry.dataset.messageId, entry]),
    );
    const wasFollowing = context.terminalAutoFollow !== false;
    const previousScrollTop = viewport.scrollTop;

    viewport.querySelector(".agent-terminal__empty, .agent-terminal__reused")?.remove();
    rows.forEach((row, index) => {
      const current = existing.get(row.messageId);
      const markup = renderRow(row, index === rows.length - 1);
      if (!current) {
        viewport.insertAdjacentHTML("beforeend", markup);
        const inserted = [...viewport.querySelectorAll("[data-message-id]")]
          .find((entry) => entry.dataset.messageId === row.messageId);
        if (inserted) inserted.dataset.renderSignature = markup;
        return;
      }
      if (current.dataset.renderSignature !== markup) {
        current.outerHTML = markup;
        const replacement = [...viewport.querySelectorAll("[data-message-id]")]
          .find((entry) => entry.dataset.messageId === row.messageId);
        if (replacement) replacement.dataset.renderSignature = markup;
      }
      existing.delete(row.messageId);
    });
    existing.forEach((entry) => entry.remove());

    const [connectionTone, connectionLabel] = connectionState(context);
    const status = terminal.querySelector(".agent-terminal__status > span");
    if (status) {
      status.className = `is-${connectionTone}`;
      status.textContent = connectionLabel;
    }

    if (wasFollowing) viewport.scrollTop = viewport.scrollHeight;
    else viewport.scrollTop = previousScrollTop;
    return true;
  }

  function bind(root, context = {}) {
    if (typeof document === "undefined" || !root) return;
    const terminal = root.querySelector(".agent-terminal");
    const viewport = terminal?.querySelector("[data-agent-terminal-viewport]");
    if (!terminal || !viewport || terminal.dataset.bound === "true") return;
    terminal.dataset.bound = "true";

    const followButton = terminal.querySelector("[data-terminal-action='follow']");
    const setFollow = (enabled) => {
      context.terminalAutoFollow = enabled;
      if (followButton) {
        followButton.textContent = enabled ? "AUTO-FOLLOW" : "THEO DÕI TIẾP";
        followButton.classList.toggle("is-paused", !enabled);
      }
    };
    followButton?.addEventListener("click", () => {
      setFollow(true);
      viewport.scrollTop = viewport.scrollHeight;
    });
    viewport.addEventListener("wheel", (event) => {
      if (event.deltaY < 0) setFollow(false);
    }, { passive: true });
    viewport.addEventListener("touchstart", () => setFollow(false), { passive: true });
    viewport.addEventListener("pointerdown", (event) => {
      const bounds = viewport.getBoundingClientRect?.();
      if (bounds && bounds.right - event.clientX <= 18) setFollow(false);
    });
    viewport.addEventListener("keydown", (event) => {
      if (["ArrowUp", "PageUp", "Home"].includes(event.key)) setFollow(false);
    });
    if (context.terminalAutoFollow !== false) {
      setFollow(true);
      viewport.scrollTop = viewport.scrollHeight;
    } else {
      setFollow(false);
    }
  }

  window.OPCMISAgentTerminal = {
    bind,
    patch,
    reduce: terminalRows,
    render,
  };
})();
