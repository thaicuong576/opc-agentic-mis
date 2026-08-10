(function registerRevisionComposer() {
  const safe = (value, fallback = "") =>
    value === null || value === undefined ? fallback : String(value);

  const escapeHtml = (value, fallback = "") =>
    safe(value, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  const changeLabels = {
    deadline_change: "Thay đổi tiến độ",
    cost_change: "Thay đổi chi phí",
    payment_change: "Thay đổi thanh toán",
    finance_condition_change: "Thay đổi điều kiện tài chính",
    scope_change: "Thay đổi phạm vi",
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
    payment_delay_days: "Số ngày chậm thanh toán",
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

  const stageLabels = {
    finance: "Data & Finance Agent",
    risk: "Risk & Compliance Agent",
    decision: "Decision & Partner Agent",
  };

  function options(items, selected, labels) {
    return items
      .map(
        (item) =>
          `<option value="${escapeHtml(item)}" ${
            item === selected ? "selected" : ""
          }>${escapeHtml(labels[item] || item)}</option>`
      )
      .join("");
  }

  function renderChange(change, index, state) {
    const definition =
      (state.supported_changes || []).find(
        (item) => item.change_type === change.change_type
      ) || {};
    const selectedByOthers = new Set(
      (state.changes || [])
        .filter((_item, changeIndex) => changeIndex !== index)
        .map((item) => item.field)
    );
    const fields = (definition.fields || []).filter(
      (field) => field === change.field || !selectedByOthers.has(field)
    );
    return `
      <article class="revision-composer__change" data-revision-change="${index}">
        <div class="revision-composer__change-head">
          <strong>Dữ kiện ${index + 1}</strong>
          <button type="button" data-revision-remove="${index}">Bỏ dữ kiện</button>
        </div>
        <div class="revision-composer__fields">
          <label>
            <span>Loại thay đổi</span>
            <select data-revision-change-type="${index}">
              ${options(
                (state.supported_changes || []).map((item) => item.change_type),
                change.change_type,
                changeLabels
              )}
            </select>
          </label>
          <label>
            <span>Dữ kiện nghiệp vụ</span>
            <select data-revision-field="${index}">
              ${options(fields, change.field, fieldLabels)}
            </select>
          </label>
        </div>
        <dl class="revision-composer__before-after">
          <div>
            <dt>Trước</dt>
            <dd>${escapeHtml(change.before, "Chưa có dữ liệu gốc")}</dd>
          </div>
          <div>
            <dt>Sau</dt>
            <dd>
              <input
                data-revision-after="${index}"
                value="${escapeHtml(change.after)}"
                aria-label="Giá trị sau thay đổi"
                placeholder="Nhập giá trị Founder xác nhận"
              />
            </dd>
          </div>
        </dl>
      </article>
    `;
  }

  function renderImpact(plan) {
    if (!plan) {
      return `<p class="revision-composer__hint">Xem trước ảnh hưởng để hệ thống xác định agent cần chạy lại.</p>`;
    }
    return `
      <section class="revision-composer__impact">
        <span>Agent bị ảnh hưởng</span>
        <ol>
          ${(plan.stages_to_run || [])
            .map((stage) => `<li>${escapeHtml(stageLabels[stage] || stage)}</li>`)
            .join("")}
        </ol>
      </section>
    `;
  }

  function renderUploadDiff(state) {
    if (state.status !== "upload_candidate_ready" || !state.document_diff) {
      return "";
    }
    const groups = [
      ["Tài liệu mới", state.document_diff.added || []],
      ["Tài liệu được thay thế", state.document_diff.removed || []],
      ["Tài liệu giữ nguyên", state.document_diff.retained || []],
    ].filter(([_label, items]) => items.length);
    return `
      <section class="revision-composer__upload-diff" aria-label="Thay đổi hồ sơ tải lên">
        <div>
          <span>Hồ sơ mới so với phiên bản đang dùng</span>
          <p>${escapeHtml(state.impact_explanation || "Kiểm tra thay đổi trước khi tạo phiên bản đánh giá mới.")}</p>
        </div>
        <dl>
          ${groups
            .map(
              ([label, items]) => `
                <div>
                  <dt>${escapeHtml(label)}</dt>
                  <dd>${items.map((item) => `<span>${escapeHtml(item)}</span>`).join("")}</dd>
                </div>
              `
            )
            .join("")}
        </dl>
      </section>
    `;
  }

  function render(state) {
    if (!state) return "";
    const changes = state.changes || [];
    const visibleChanges = changes.filter(
      (change) => change.change_type !== "evidence_change"
    );
    const usedFields = new Set(changes.map((change) => change.field));
    const hasAvailableField = (state.supported_changes || []).some((definition) =>
      (definition.fields || []).some((field) => !usedFields.has(field))
    ) && state.status !== "upload_candidate_ready";
    return `
      <section class="revision-composer" data-revision-composer role="dialog" aria-modal="true" aria-labelledby="revision-composer-title">
        <div class="revision-composer__panel">
          <header>
            <div>
              <span>Đánh giá lại hồ sơ</span>
              <h2 id="revision-composer-title">Xác nhận dữ kiện thay đổi</h2>
              <p>Bản quyết định hiện tại được giữ nguyên cho tới khi lần đánh giá mới hoàn tất.</p>
            </div>
            <button type="button" data-revision-close aria-label="Đóng">Đóng</button>
          </header>
          <div class="revision-composer__body">
            ${renderUploadDiff(state)}
            ${visibleChanges
              .map((change, index) => renderChange(change, index, state))
              .join("")}
            ${
              hasAvailableField
                ? `<button class="revision-composer__add" type="button" data-revision-add>Thêm dữ kiện</button>`
                : ""
            }
            ${renderImpact(state.impact_plan)}
            ${
              state.error
                ? `<p class="revision-composer__error" role="alert">${escapeHtml(
                    state.error
                  )}</p>`
                : ""
            }
          </div>
          <footer>
            <button type="button" data-revision-preview ${
              !changes.length || state.busy ? "disabled" : ""
            }>Xem ảnh hưởng</button>
            <button type="button" data-revision-confirm ${
              !state.valid || state.busy ? "disabled" : ""
            }>${state.busy ? "Đang xử lý" : "Xác nhận và đánh giá lại"}</button>
          </footer>
        </div>
      </section>
    `;
  }

  function renderConversation(state) {
    if (!state) return "";
    const interpretation = state.interpretation || {};
    const messages = state.messages || [];
    const ready = state.status === "ready" && (interpretation.changes || []).length;
    return `
      <section class="revision-composer revision-conversation" data-revision-conversation role="dialog" aria-modal="true" aria-labelledby="revision-conversation-title">
        <div class="revision-composer__panel revision-conversation__panel">
          <header>
            <div>
              <span>Decision &amp; Partner Agent</span>
              <h2 id="revision-conversation-title">Làm rõ yêu cầu điều chỉnh</h2>
              <p>Agent chỉ chuyển thành dữ kiện khi Founder đã nêu rõ giá trị mới.</p>
            </div>
            <button type="button" data-revision-conversation-close aria-label="Đóng">Đóng</button>
          </header>
          <div class="revision-composer__body revision-conversation__body">
            <ol class="revision-conversation__messages" aria-label="Trao đổi với Decision Agent">
              ${messages
                .map(
                  (message) => `
                    <li class="is-${escapeHtml(message.role)}">
                      <span>${message.role === "founder" ? "Founder" : "Decision Agent"}</span>
                      <p>${escapeHtml(message.content)}</p>
                    </li>
                  `
                )
                .join("")}
            </ol>
            ${
              ready
                ? `
                  <section class="revision-conversation__understanding">
                    <span>Agent hiểu yêu cầu như sau</span>
                    ${interpretation.summary ? `<p>${escapeHtml(interpretation.summary)}</p>` : ""}
                    <div class="revision-conversation__changes">
                      ${(interpretation.changes || [])
                        .map(
                          (change) => `
                            <article>
                              <strong>${escapeHtml(fieldLabels[change.field] || change.field)}</strong>
                              <dl>
                                <div><dt>Trước</dt><dd>${escapeHtml(change.before, "Chưa có dữ liệu gốc")}</dd></div>
                                <div><dt>Sau</dt><dd>${escapeHtml(change.after)}</dd></div>
                              </dl>
                            </article>
                          `
                        )
                        .join("")}
                    </div>
                    ${renderImpact(interpretation.impact_plan)}
                  </section>
                `
                : ""
            }
            ${
              state.status !== "confirmed"
                ? `
                  <label class="revision-conversation__reply">
                    <span>${ready ? "Bổ sung hoặc sửa lại yêu cầu" : "Trả lời Decision Agent"}</span>
                    <textarea data-revision-conversation-draft placeholder="Nhập một lần bằng ngôn ngữ tự nhiên">${escapeHtml(state.draft_message || "")}</textarea>
                  </label>
                `
                : ""
            }
            ${state.error ? `<p class="revision-composer__error" role="alert">${escapeHtml(state.error)}</p>` : ""}
          </div>
          <footer>
            <button type="button" data-revision-conversation-manual>Chỉnh thủ công</button>
            ${
              ready
                ? `<button type="button" data-revision-conversation-confirm ${state.busy ? "disabled" : ""}>Xác nhận và đánh giá lại</button>`
                : `<button type="button" data-revision-conversation-send ${state.busy ? "disabled" : ""}>${state.busy ? "Decision Agent đang xử lý" : "Gửi trả lời"}</button>`
            }
          </footer>
        </div>
      </section>
    `;
  }

  window.OPCMISRevisionComposer = { render, renderConversation };
})();
