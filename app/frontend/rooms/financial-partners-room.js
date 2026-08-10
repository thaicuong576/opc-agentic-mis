(function registerFinancialPartnersRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});
  const esc = (value = "") => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const shortHash = (value) => value ? `${String(value).slice(0, 12)}…` : "—";
  let filters = { search: "", bank: "", segment: "" };
  rooms.partners = {
    render(context) {
      const catalog = context.financialPartners;
      if (context.partnersBusy && !catalog) return `<div class="config-room-state">Đang tải Financial Partners…</div>`;
      if (!catalog) return `<div class="config-room-state is-error"><strong>Không tải được danh mục</strong><p>${esc(context.partnersError)}</p><button data-action="reload">Thử lại</button></div>`;
      const items = catalog.items || catalog.products || [];
      const banks = [...new Set(items.map((item) => item.bank).filter(Boolean))];
      const segments = [...new Set(items.map((item) => item.target_segment).filter(Boolean))];
      const filtered = items.filter((item) => (!filters.search || JSON.stringify(item).toLowerCase().includes(filters.search.toLowerCase())) && (!filters.bank || item.bank === filters.bank) && (!filters.segment || item.target_segment === filters.segment));
      return `<section class="config-room partners-room"><header class="config-room-header"><div><span class="config-eyebrow">Danh mục nguồn</span><h2>Financial Partners</h2><p>Đọc trực tiếp từ Team Pack; room này không cho phép sửa dữ liệu.</p></div><span class="read-only-badge">READ-ONLY</span></header>
        <div class="config-kpis"><article><span>Sản phẩm</span><strong>${items.length}</strong></article><article><span>Đối tác</span><strong>${banks.length}</strong></article></div>
        ${context.partnersError ? `<div class="config-alert is-error">${esc(context.partnersError)}</div>` : ""}
        <div class="config-toolbar"><label>Tìm kiếm<input data-filter="search" value="${esc(filters.search)}" placeholder="Ngân hàng, sản phẩm, tài sản bảo đảm…" /></label><label>Đối tác<select data-filter="bank"><option value="">Tất cả</option>${banks.map((x) => `<option ${x === filters.bank ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></label><label>Phân khúc<select data-filter="segment"><option value="">Tất cả</option>${segments.map((x) => `<option ${x === filters.segment ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></label><span class="result-count">${filtered.length}/${items.length} sản phẩm</span></div>
        <div class="config-table-wrap"><table class="config-table"><thead><tr><th>Đối tác / sản phẩm</th><th>Phân khúc & mô tả</th><th>Phí / lãi suất</th><th>Số tiền tối thiểu</th><th>Tỷ lệ bảo đảm</th><th>Automation / fit</th></tr></thead><tbody>${filtered.map((item) => `<tr><td><strong>${esc(item.bank)}</strong><span>${esc(item.product_name)}</span><code>${esc(item.bank_product_id)}</code></td><td><strong>${esc(item.target_segment)}</strong><span>${esc(item.description)}</span></td><td>${esc(item.annual_rate_or_fee)}<span>Phí xử lý: ${esc(item.processing_fee_rate)}</span></td><td>${esc(item.minimum_amount)}</td><td>${esc(item.collateral_ratio)}</td><td><strong>${esc(item.automation_level)}</strong><span>${esc(item.fit_note)}</span></td></tr>`).join("")}</tbody></table></div>
        <footer class="config-source">Nguồn: ${esc(catalog.source_sheet)} · ${esc(catalog.source_workbook)}</footer></section>`;
    },
    bindInteractions(context) {
      const root = document.querySelector(".partners-room");
      root?.addEventListener("click", (event) => { if (event.target.closest("[data-action='reload']")) context.actions.loadFinancialPartners(); });
      root?.addEventListener("change", (event) => {
        const control = event.target.closest("[data-filter]"); if (!control) return;
        filters[control.dataset.filter] = control.value; window.renderRoom();
      });
      root?.querySelector("[data-filter='search']")?.addEventListener("input", (event) => { filters.search = event.target.value; window.renderRoom(); });
    },
  };
})();
