(function registerProductDocsRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});
  const DOCUMENTS = [
    { id: "harness", number: "01", eyebrow: "Architecture", title: "Ba Agent & Harness", summary: "Context, tool loop, deterministic controls và A2A handoff.", file: "01-agent-harness.md" },
    { id: "masking", number: "02", eyebrow: "Data Protection", title: "Data Masking & Safe Normalization", summary: "Ranh giới dữ liệu, Qwen detector, token mapping và OpenAI structured output.", file: "02-data-masking-safe-normalization.md" },
    { id: "memory", number: "03", eyebrow: "Persistence", title: "Case Memory & Team Pack Retrieval", summary: "Case ID, revision, artefact lineage, database schema và truy xuất Team Pack read-only.", file: "03-case-memory-and-retrieval.md" },
    { id: "decision", number: "04", eyebrow: "Decision Policy", title: "Decision Model & Ownership", summary: "Bảy RR, trọng số, hard gate, confidence và trách nhiệm của từng agent.", file: "04-decision-model-and-ownership.md" },
    { id: "revision", number: "05", eyebrow: "Governance", title: "Crisis, Revision & Founder Gate", summary: "Cách hệ thống nhận thay đổi, rerun có chọn lọc và giữ before/after.", file: "05-crisis-revision-and-governance.md" },
    { id: "map", number: "06", eyebrow: "Reference", title: "Implementation Map", summary: "Đường dẫn từ claim sản phẩm đến module, artefact và test liên quan.", file: "07-implementation-map.md" },
  ];
  const state = { activeId: window.sessionStorage?.getItem("opc_docs_active") || "harness", status: "idle", content: {}, error: "" };
  const esc = (value = "") => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

  function safeHref(value) {
    return /^(https?:\/\/|\/static\/)/i.test(value) ? value : "#";
  }

  function inline(value) {
    return esc(value)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_match, label, href) => `<a href="${safeHref(href)}" target="_blank" rel="noreferrer">${label}</a>`);
  }

  function mermaidFlow(source) {
    const nodes = new Map();
    const order = [];
    const edges = [];
    for (const line of source.split("\n")) {
      for (const match of line.matchAll(/([A-Za-z0-9_]+)\s*\["?(.+?)"?\]/g)) {
        if (!nodes.has(match[1])) order.push(match[1]);
        nodes.set(match[1], match[2]);
      }
      const edge = line.match(/^\s*([A-Za-z0-9_]+)(?:\s*\[[^\]]+\])?\s*-->\s*([A-Za-z0-9_]+)(?:\s*\[[^\]]+\])?/);
      if (edge) edges.push([edge[1], edge[2]]);
    }
    if (!order.length) return `<pre class="docs-code"><code>${esc(source)}</code></pre>`;

    // Mermaid itself is intentionally not loaded in the product bundle.  This
    // compact renderer keeps the source diagram readable as business stages,
    // including fan-in/fan-out, without evaluating arbitrary diagram code.
    const positions = new Map(order.map((id, index) => [id, index]));
    const level = new Map(order.map((id) => [id, 0]));
    const forwardEdges = edges.filter(([from, to]) => positions.has(from) && positions.has(to) && positions.get(to) > positions.get(from));
    for (let pass = 0; pass < order.length; pass += 1) {
      for (const [from, to] of forwardEdges) level.set(to, Math.max(level.get(to) || 0, (level.get(from) || 0) + 1));
    }
    const stages = Array.from({ length: Math.max(...level.values()) + 1 }, () => []);
    order.forEach((id) => stages[level.get(id) || 0].push(id));
    const feedback = edges.filter(([from, to]) => positions.has(from) && positions.has(to) && positions.get(to) <= positions.get(from));
    const stageHtml = stages.map((stage, index) => `<div class="docs-flow-stage" aria-label="Giai đoạn ${index + 1}"><span class="docs-flow-stage-index">${String(index + 1).padStart(2, "0")}</span>${stage.map((id) => `<span class="docs-flow-node">${inline(nodes.get(id) || id)}</span>`).join("")}</div>`);
    // A long left-to-right Mermaid flow becomes unreadable in the documentation
    // pane. Stages retain their original order, but wrap into a numbered grid.
    const flow = stageHtml.join("");
    const feedbackNote = feedback.length
      ? `<p class="docs-flow-feedback"><strong>Vòng phản hồi:</strong> ${feedback.map(([from, to]) => `${inline(nodes.get(from) || from)} → ${inline(nodes.get(to) || to)}`).join("; ")}</p>`
      : "";
    return `<figure class="docs-flowchart" role="img" aria-label="Sơ đồ luồng tài liệu"><figcaption>Luồng thực thi · đọc theo thứ tự từ trái sang phải, sau đó xuống dòng.</figcaption><div class="docs-flow-track">${flow}</div>${feedbackNote}</figure>`;
  }

  function table(lines) {
    const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
    const header = cells(lines[0]);
    const rows = lines.slice(2).filter((line) => line.includes("|")).map(cells);
    return `<div class="docs-table-wrap"><table class="docs-markdown-table"><thead><tr>${header.map((cell) => `<th>${inline(cell)}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${header.map((_, index) => `<td>${inline(row[index] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function markdownToHtml(markdown) {
    const lines = String(markdown || "").replace(/\r/g, "").split("\n");
    const out = [];
    let index = 0;
    while (index < lines.length) {
      const line = lines[index];
      if (!line.trim()) { index += 1; continue; }
      if (line.startsWith("```")) {
        const language = line.slice(3).trim(); let code = []; index += 1;
        while (index < lines.length && !lines[index].startsWith("```")) { code.push(lines[index]); index += 1; }
        index += 1;
        out.push(language === "mermaid" ? mermaidFlow(code.join("\n")) : `<pre class="docs-code"><code class="language-${esc(language)}">${esc(code.join("\n"))}</code></pre>`);
        continue;
      }
      if (/^\|.+\|$/.test(line) && /^\|?\s*:?-{3,}/.test(lines[index + 1] || "")) {
        const tableLines = [line, lines[index + 1]]; index += 2;
        while (index < lines.length && /^\|.+\|$/.test(lines[index])) { tableLines.push(lines[index]); index += 1; }
        out.push(table(tableLines)); continue;
      }
      const heading = line.match(/^(#{1,4})\s+(.+)$/);
      if (heading) { const level = heading[1].length; const slug = heading[2].toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, ""); out.push(`<h${level} id="${esc(slug)}">${inline(heading[2])}</h${level}>`); index += 1; continue; }
      if (/^---+$/.test(line.trim())) { out.push('<hr class="docs-rule" />'); index += 1; continue; }
      if (line.startsWith("> ")) { out.push(`<blockquote>${inline(line.slice(2))}</blockquote>`); index += 1; continue; }
      const listMatch = line.match(/^([-*]|\d+\.)\s+(.+)$/);
      if (listMatch) {
        const ordered = /\d+\./.test(listMatch[1]); const items = [];
        while (index < lines.length) { const item = lines[index].match(/^([-*]|\d+\.)\s+(.+)$/); if (!item || /\d+\./.test(item[1]) !== ordered) break; items.push(`<li>${inline(item[2])}</li>`); index += 1; }
        out.push(`<${ordered ? "ol" : "ul"}>${items.join("")}</${ordered ? "ol" : "ul"}>`); continue;
      }
      const paragraph = [line]; index += 1;
      while (index < lines.length && lines[index].trim() && !/^(#{1,4})\s|^```|^\|.+\|$|^[-*]\s+|^\d+\.\s+|^>\s|^---+$/.test(lines[index])) { paragraph.push(lines[index]); index += 1; }
      out.push(`<p>${inline(paragraph.join(" "))}</p>`);
    }
    return out.join("\n");
  }

  function docNav() {
    return `<aside class="docs-library-nav" aria-label="Danh sách tài liệu">${DOCUMENTS.map((doc) => `<button type="button" class="docs-library-button ${doc.id === state.activeId ? "is-active" : ""}" data-doc-id="${doc.id}" aria-pressed="${doc.id === state.activeId}"><span>${doc.number}</span><div><small>${doc.eyebrow}</small><strong>${doc.title}</strong><em>${doc.summary}</em></div><i aria-hidden="true">→</i></button>`).join("")}</aside>`;
  }

  function viewer() {
    const doc = DOCUMENTS.find((item) => item.id === state.activeId) || DOCUMENTS[0];
    if (state.status === "loading") return `<article class="docs-viewer is-loading"><span class="docs-viewer-eyebrow">Đang mở tài liệu</span><div class="docs-skeleton docs-skeleton-title"></div><div class="docs-skeleton"></div><div class="docs-skeleton"></div><div class="docs-skeleton is-short"></div></article>`;
    if (state.error) return `<article class="docs-viewer docs-viewer-error"><span class="docs-viewer-eyebrow">Không thể tải tài liệu</span><h2>${esc(doc.title)}</h2><p>${esc(state.error)}</p><button type="button" data-doc-id="${doc.id}">Thử lại</button></article>`;
    const content = state.content[doc.id];
    // Each Markdown file owns its own H1. Rendering metadata above it repeated
    // the document title and pushed the actual content down unnecessarily.
    return `<article class="docs-viewer"><div class="docs-markdown">${markdownToHtml(content || "")}</div></article>`;
  }

  function render() {
    return `<section class="product-docs-room" aria-label="Tài liệu sản phẩm và các đặc tả kỹ thuật"><header class="docs-library-hero"><h2>Tài liệu sản phẩm và các đặc tả kỹ thuật</h2></header><div class="docs-library-layout">${docNav()}${viewer()}</div></section>`;
  }

  async function openDocument(id) {
    const doc = DOCUMENTS.find((item) => item.id === id);
    if (!doc) return;
    state.activeId = id; state.error = ""; window.sessionStorage?.setItem("opc_docs_active", id);
    if (state.content[id]) { state.status = "ready"; window.renderRoom?.(); return; }
    state.status = "loading"; window.renderRoom?.();
    try {
      const response = await fetch(`/static/whitepapers/${doc.file}?v=2`, { credentials: "same-origin" });
      if (!response.ok) throw new Error(`Tài liệu trả về HTTP ${response.status}.`);
      state.content[id] = await response.text(); state.status = "ready";
    } catch (error) { state.status = "error"; state.error = error?.message || "Không thể kết nối kho tài liệu."; }
    window.renderRoom?.();
  }

  rooms.docs = {
    render,
    bindInteractions() {
      document.querySelector(".product-docs-room")?.addEventListener("click", (event) => {
        const id = event.target.closest("[data-doc-id]")?.dataset.docId;
        if (id) void openDocument(id);
      });
      if (!state.content[state.activeId] && state.status === "idle") void openDocument(state.activeId);
    },
  };
})();
