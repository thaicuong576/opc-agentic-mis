(function registerGovernanceRulesRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});
  const esc = (value = "") => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const shortHash = (value) => value ? `${String(value).slice(0, 12)}…` : "—";
  const operand = (rule) => rule.right_operand_type === "field" ? rule.right_operand : JSON.stringify(rule.right_operand);

  function table(context, rules, editing) {
    return `<div class="config-table-wrap"><table class="config-table"><thead><tr><th>Rule</th><th>Điều kiện có cấu trúc</th><th>Mức độ</th><th>Hành động bắt buộc</th><th>Owner</th><th>Trạng thái</th></tr></thead><tbody>${rules.map((rule, index) => `
      <tr data-rule-index="${index}"><td><strong>${esc(rule.rule_id)}</strong><span>${esc(rule.risk_type)}</span></td>
      <td>${editing ? `<div class="rule-expression">
        <select data-rule-field="left_operand">${(context.governanceRules?.field_registry || []).map((field) => `<option ${field === rule.left_operand ? "selected" : ""}>${esc(field)}</option>`).join("")}</select>
        <select data-rule-field="operator">${[">", ">=", "<", "<=", "=", "!="].map((op) => `<option ${op === rule.operator ? "selected" : ""}>${esc(op)}</option>`).join("")}</select>
        <select data-rule-field="right_operand_type"><option value="literal" ${rule.right_operand_type === "literal" ? "selected" : ""}>Giá trị</option><option value="field" ${rule.right_operand_type === "field" ? "selected" : ""}>Field</option></select>
        <input data-rule-field="right_operand" value="${esc(rule.right_operand)}" aria-label="Vế phải ${esc(rule.rule_id)}" /></div>` : `<code>${esc(rule.left_operand)} ${esc(rule.operator)} ${esc(operand(rule))}</code>`}</td>
      <td>${editing ? `<select data-rule-field="severity">${["Low", "Medium", "High", "Critical"].map((level) => `<option ${level === rule.severity ? "selected" : ""}>${level}</option>`).join("")}</select>` : esc(rule.severity)}</td>
      <td>${editing ? `<input data-rule-field="required_action" value="${esc(rule.required_action)}" />` : esc(rule.required_action)}</td>
      <td>${editing ? `<select data-rule-field="owner_agent">${(context.governanceRules?.owner_registry || []).map((owner) => `<option ${owner === rule.owner_agent ? "selected" : ""}>${esc(owner)}</option>`).join("")}</select>` : esc(rule.owner_agent)}</td>
      <td>${editing ? `<label class="config-toggle"><input type="checkbox" data-rule-field="enabled" ${rule.enabled ? "checked" : ""}/> Bật</label>` : `<span class="status-chip ${rule.enabled ? "is-active" : ""}">${rule.enabled ? "Đang bật" : "Tắt"}</span>`}</td></tr>`).join("")}</tbody></table></div>`;
  }

  rooms.governance = {
    render(context) {
      const config = context.governanceRules;
      if (context.governanceBusy && !config) return `<div class="config-room-state">Đang tải Governance Rules…</div>`;
      if (!config) return `<div class="config-room-state is-error"><strong>Không tải được Governance Rules</strong><p>${esc(context.governanceError)}</p><button data-action="reload">Thử lại</button></div>`;
      const editing = Array.isArray(context.governanceDraft);
      const rules = editing ? context.governanceDraft : (config.rules_payload || []);
      const validation = context.governanceValidation;
      return `<section class="config-room governance-room">
        <header class="config-room-header"><div><span class="config-eyebrow">Nguồn cấu hình runtime</span><h2>Governance Rules</h2><p>Mỗi lần publish tạo một version bất biến; run đã bắt đầu giữ nguyên snapshot cũ.</p></div><div class="config-actions"><span class="read-only-badge">${config.permissions?.read_only ? "READ-ONLY" : "ADMIN"}</span>${!editing && config.permissions?.can_edit ? `<button class="primary" data-action="edit">Tạo phiên bản mới</button>` : ""}</div></header>
        <div class="config-kpis"><article><span>Version active</span><strong>v${esc(config.version)}</strong></article><article><span>Rules đang bật</span><strong>${rules.filter((r) => r.enabled).length}/${rules.length}</strong></article></div>
        ${context.governanceError ? `<div class="config-alert is-error">${esc(context.governanceError)}</div>` : ""}
        <div class="config-panel"><div class="config-panel-heading"><div><h3>${editing ? "Bản nháp có cấu trúc" : "Rules đang áp dụng"}</h3><p>${esc(config.source_workbook)} · công bố ${esc(config.published_at || config.created_at)}</p></div>${editing ? `<div class="config-actions"><button data-action="cancel">Hủy</button><button data-action="validate">Kiểm tra cấu hình</button></div>` : ""}</div>${table(context, rules, editing)}</div>
        ${editing ? `<div class="publish-panel"><div><h3>Validation & diff</h3>${validation ? `<p class="${validation.valid ? "is-valid" : "is-invalid"}">${validation.valid ? `Hợp lệ · hash mới ${shortHash(validation.rules_sha256)}` : `${validation.errors?.length || 0} lỗi cấu hình`}</p>${(validation.errors || []).map((e) => `<small>${esc(e.rule_id)}: ${esc(e.message)}</small>`).join("")}` : `<p>Kiểm tra trước khi publish. Rule đang bật không hợp lệ sẽ bị chặn.</p>`}</div><label>Ghi chú thay đổi<input id="governance-change-note" placeholder="Lý do thay đổi cấu hình" /></label><button class="primary" data-action="publish" ${validation?.valid ? "" : "disabled"}>Xác nhận publish version mới</button></div>` : ""}
        <div class="config-panel"><div class="config-panel-heading"><div><h3>Lịch sử phiên bản</h3><p>Metadata bất biến; không áp dụng hồi tố.</p></div></div><div class="version-list">${(context.governanceVersions || []).map((item) => `<article><strong>v${esc(item.version)} · ${esc(item.status)}</strong><span>${esc(item.change_note || "Seed từ Team Pack")}</span><code>${shortHash(item.rules_sha256)}</code><time>${esc(item.published_at || item.created_at)}</time></article>`).join("")}</div></div>
      </section>`;
    },
    bindInteractions(context) {
      const root = document.querySelector(".governance-room");
      root?.addEventListener("click", (event) => {
        const action = event.target.closest("[data-action]")?.dataset.action;
        if (action === "reload") context.actions.loadGovernanceRules();
        if (action === "edit") context.actions.beginGovernanceEdit();
        if (action === "cancel") context.actions.cancelGovernanceEdit();
        if (action === "validate") context.actions.validateGovernanceDraft();
        if (action === "publish") {
          const note = root.querySelector("#governance-change-note")?.value.trim();
          if (note && window.confirm("Publish một version bất biến mới cho các run tiếp theo?")) context.actions.publishGovernanceDraft(note);
        }
      });
      root?.addEventListener("change", (event) => {
        const control = event.target.closest("[data-rule-field]");
        if (!control) return;
        const index = Number(control.closest("[data-rule-index]")?.dataset.ruleIndex);
        context.actions.updateGovernanceRule(index, control.dataset.ruleField, control.type === "checkbox" ? control.checked : control.value);
      });
    },
  };
})();
