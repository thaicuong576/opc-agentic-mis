(function registerAuditLogRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});
  const esc = (value = "") => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const pretty = (value) => esc(JSON.stringify(value || {}, null, 2));
  rooms.audit = {
    render(context) {
      const pages = Math.max(1, Math.ceil(context.auditTotal / context.auditPageSize));
      const filters = context.auditFilters || {};
      return `<section class="config-room audit-room"><header class="config-room-header"><div><span class="config-eyebrow">Append-only governance trail</span><h2>Audit Log</h2><p>Truy vết business action xuyên case, run và configuration; chi tiết runtime vẫn nằm ở Agent Workflow.</p></div><div class="config-actions"><span class="read-only-badge">READ / EXPORT</span><button data-export="json">Xuất JSON</button><button data-export="txt">Xuất TXT</button></div></header>
        ${context.auditError ? `<div class="config-alert is-error">${esc(context.auditError)}</div>` : ""}
        <form class="config-toolbar audit-filters"><label>Actor<input name="actor" value="${esc(filters.actor)}" /></label><label>Action<input name="action" value="${esc(filters.action)}" /></label><label>Resource<select name="resource_type"><option value="">Tất cả</option>${["case", "document", "normalization", "run", "approval", "governance_rule_set", "audit_log"].map((x) => `<option ${x === filters.resource_type ? "selected" : ""}>${x}</option>`).join("")}</select></label><label>Case ID<input name="case_id" value="${esc(filters.case_id)}" /></label><label>Run ID<input name="run_id" value="${esc(filters.run_id)}" /></label><button type="submit" class="primary">Lọc</button></form>
        <div class="audit-summary"><strong>${context.auditTotal} event</strong><span>Trang ${context.auditPage}/${pages}</span></div>
        <div class="config-table-wrap"><table class="config-table"><thead><tr><th>Thời gian</th><th>Actor</th><th>Action</th><th>Resource</th><th>Context</th><th></th></tr></thead><tbody>${(context.auditEvents || []).map((item) => `<tr><td><time>${esc(item.occurred_at)}</time></td><td><strong>${esc(item.actor_id)}</strong><span>${esc(item.actor_role)}</span></td><td><strong>${esc(item.action)}</strong><span>${esc(item.summary)}</span></td><td>${esc(item.resource_type)}<span>${esc(item.resource_id)}</span></td><td>${item.case_id ? `<code>${esc(item.case_id)}</code>` : ""}${item.run_id ? `<code>${esc(item.run_id)}</code>` : ""}${item.trace_id ? `<code>${esc(item.trace_id)}</code>` : ""}</td><td><button data-detail="${esc(item.audit_event_id)}">Chi tiết</button>${item.case_id || item.run_id ? `<button data-context="${esc(item.audit_event_id)}">Mở context</button>` : ""}</td></tr>`).join("")}</tbody></table></div>
        <div class="audit-pagination"><button data-page="${context.auditPage - 1}" ${context.auditPage <= 1 ? "disabled" : ""}>Trang trước</button><button data-page="${context.auditPage + 1}" ${context.auditPage >= pages ? "disabled" : ""}>Trang sau</button></div>
        ${context.selectedAuditEvent ? `<aside class="audit-detail" aria-label="Chi tiết audit event"><div class="config-panel-heading"><div><span class="config-eyebrow">Masked metadata</span><h3>${esc(context.selectedAuditEvent.action)}</h3></div><button data-action="close">Đóng</button></div><dl><dt>Event ID</dt><dd>${esc(context.selectedAuditEvent.audit_event_id)}</dd><dt>Resource</dt><dd>${esc(context.selectedAuditEvent.resource_type)} · ${esc(context.selectedAuditEvent.resource_id)}</dd></dl><pre>${pretty(context.selectedAuditEvent.metadata)}</pre></aside>` : ""}</section>`;
    },
    bindInteractions(context) {
      const root = document.querySelector(".audit-room");
      root?.querySelector("form")?.addEventListener("submit", (event) => { event.preventDefault(); context.actions.loadAuditEvents(Object.fromEntries(new FormData(event.currentTarget)), 1); });
      root?.addEventListener("click", (event) => {
        const exportFormat = event.target.closest("[data-export]")?.dataset.export;
        const detail = event.target.closest("[data-detail]")?.dataset.detail;
        const contextId = event.target.closest("[data-context]")?.dataset.context;
        const page = event.target.closest("[data-page]")?.dataset.page;
        if (exportFormat) context.actions.exportAuditEvents(exportFormat);
        if (detail) context.actions.selectAuditEvent(detail);
        if (contextId) context.actions.openAuditContext(context.auditEvents.find((item) => item.audit_event_id === contextId));
        if (page) context.actions.loadAuditEvents(context.auditFilters, Number(page));
        if (event.target.closest("[data-action='close']")) context.actions.closeAuditEvent();
      });
    },
  };
})();
