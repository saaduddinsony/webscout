// Data table: sticky header, sortable columns, search, column toggles, pagination, downloads.
import { html, raw, ico, esc, $, on, fmtNum, isUrl, shortUrl, dismissOnOutside } from "./lib.js";

export function inferColumns(rows) {
  const seen = new Map();
  rows.forEach((r) => Object.keys(r || {}).forEach((k) => { if (!seen.has(k)) seen.set(k, true); }));
  return [...seen.keys()];
}
const isNum = (v) => typeof v === "number" && Number.isFinite(v);

function cell(v) {
  if (v === null || v === undefined || v === "") return html`<span class="muted">—</span>`;
  if (typeof v === "boolean") return html`<span class="badge ${v ? "success" : ""} plain">${String(v)}</span>`;
  if (isUrl(v)) return html`<a class="cell-link" href="${v}" target="_blank" rel="noopener noreferrer" title="${v}">${shortUrl(v)}</a>`;
  if (typeof v === "object") return html`<span class="mono" title="${JSON.stringify(v)}">${JSON.stringify(v)}</span>`;
  const s = String(v);
  return html`<span title="${s.length > 36 ? s : ""}">${s}</span>`;
}

export function dataTable(host, { rows, title = "", filename = "data", onDownload, pageSize = 25, tall = true }) {
  const all = rows || [];
  const columns = inferColumns(all);
  const numeric = new Set(columns.filter((c) => all.some((r) => r[c] !== null && r[c] !== undefined) && all.every((r) => r[c] === null || r[c] === undefined || isNum(r[c]))));
  const state = { q: "", sort: null, page: 0, size: pageSize, hidden: new Set(columns.filter((c) => c.startsWith("_"))) };
  let popClose = null;

  host.innerHTML = "";
  host.insertAdjacentHTML("beforeend", html`
    <div class="t-toolbar">
      <div class="input-icon">${ico("search", 16)}<input class="input" type="search" placeholder="Filter ${fmtNum(all.length)} rows…" aria-label="Filter rows" data-q></div>
      <span class="grow"></span>
      <div class="pop-anchor"><button class="btn sm" data-cols aria-haspopup="true" aria-expanded="false">${ico("columns-3", 14)} Columns</button></div>
      ${onDownload ? html`<div class="btn-group" role="group" aria-label="Download"><button class="btn sm" data-dl="csv">${ico("download", 14)} CSV</button><button class="btn sm" data-dl="json">${ico("download", 14)} JSON</button></div>` : ""}
    </div>
    <div class="table-wrap ${tall ? "tall" : ""}" data-body></div>
    <div class="t-footer" data-foot></div>`.s);

  const body = $("[data-body]", host), foot = $("[data-foot]", host), qInput = $("[data-q]", host);

  function filtered() {
    let out = all;
    if (state.q) {
      const q = state.q.toLowerCase();
      out = out.filter((r) => columns.some((c) => !state.hidden.has(c) && String(r[c] ?? "").toLowerCase().includes(q)));
    }
    if (state.sort) {
      const { col, dir } = state.sort;
      out = [...out].sort((a, b) => {
        const x = a[col], y = b[col];
        if (x == null && y == null) return 0;
        if (x == null) return 1;
        if (y == null) return -1;
        const r = isNum(x) && isNum(y) ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
        return dir === "asc" ? r : -r;
      });
    }
    return out;
  }

  function render() {
    const vis = columns.filter((c) => !state.hidden.has(c));
    const list = filtered();
    const pages = Math.max(1, Math.ceil(list.length / state.size));
    state.page = Math.min(state.page, pages - 1);
    const start = state.page * state.size;
    const slice = list.slice(start, start + state.size);
    if (!all.length) {
      body.innerHTML = html`<div class="empty" style="padding:48px 24px"><h3>No rows</h3><p>This run finished without extracting any rows.</p></div>`.s;
      foot.innerHTML = ""; return;
    }
    body.innerHTML = html`<table class="t" aria-label="${title || "Results"}"><thead><tr>${vis.map((c) => {
      const s = state.sort?.col === c ? state.sort.dir : null;
      return html`<th scope="col" class="${numeric.has(c) ? "right" : ""}" ${s ? raw(`aria-sort="${s === "asc" ? "ascending" : "descending"}"`) : ""}>
        <button class="sort" data-sort="${c}">${c}${ico(s === "desc" ? "arrow-down" : "arrow-up", 12)}</button></th>`;
    })}</tr></thead><tbody>${slice.map((r) => html`<tr>${vis.map((c) => html`<td class="${numeric.has(c) ? "right num" : ""}">${cell(r[c])}</td>`)}</tr>`)}
      ${slice.length ? "" : html`<tr><td colspan="${vis.length}" style="text-align:center;height:96px" class="muted">No rows match “${state.q}”.</td></tr>`}</tbody></table>`.s;
    const from = list.length ? start + 1 : 0, to = Math.min(start + state.size, list.length);
    foot.innerHTML = html`<span class="num">Showing ${fmtNum(from)}–${fmtNum(to)} of ${fmtNum(list.length)}${list.length !== all.length ? html` (filtered from ${fmtNum(all.length)})` : ""} rows</span>
      <div class="pager"><label class="row" style="gap:8px">Rows per page <select class="select sm" data-size aria-label="Rows per page">${[10, 25, 50, 100].map((n) => html`<option value="${n}" ${raw(n === state.size ? "selected" : "")}>${n}</option>`)}</select></label>
      <button class="btn sm icon-only ghost" data-page="-1" aria-label="Previous page" ${raw(state.page === 0 ? "disabled" : "")}>${ico("chevron-left", 16)}</button>
      <span class="num" aria-live="polite">Page ${state.page + 1} of ${pages}</span>
      <button class="btn sm icon-only ghost" data-page="1" aria-label="Next page" ${raw(state.page >= pages - 1 ? "disabled" : "")}>${ico("chevron-right", 16)}</button></div>`.s;
  }

  qInput.addEventListener("input", () => { state.q = qInput.value.trim(); state.page = 0; render(); });
  on(host, "click", "[data-sort]", (e, el) => {
    const col = el.dataset.sort;
    state.sort = state.sort?.col === col ? (state.sort.dir === "asc" ? { col, dir: "desc" } : null) : { col, dir: "asc" };
    render(); $(`[data-sort="${CSS.escape(col)}"]`, host)?.focus();
  });
  on(host, "click", "[data-page]", (e, el) => { state.page += Number(el.dataset.page); render(); });
  on(host, "change", "[data-size]", (e, el) => { state.size = Number(el.value); state.page = 0; render(); $("[data-size]", host)?.focus(); });
  on(host, "click", "[data-dl]", (e, el) => onDownload?.(el.dataset.dl));
  on(host, "click", "[data-cols]", (e, btn) => {
    if (popClose) { popClose(); return; }
    const anchor = btn.parentElement;
    const pop = document.createElement("div");
    pop.className = "popover"; pop.setAttribute("role", "group"); pop.setAttribute("aria-label", "Toggle columns");
    const draw = () => {
      pop.innerHTML = html`<div class="pop-title"><span>Showing ${columns.length - state.hidden.size} of ${columns.length} columns</span><button class="btn ghost sm" data-reset>Reset</button></div>${
        columns.map((c) => html`<label class="opt"><input type="checkbox" data-col="${c}" ${raw(state.hidden.has(c) ? "" : "checked")}> ${c}</label>`)}`.s;
    };
    draw(); anchor.appendChild(pop); btn.setAttribute("aria-expanded", "true");
    const stop = dismissOnOutside(pop, btn, () => { pop.remove(); popClose = null; btn.setAttribute("aria-expanded", "false"); });
    popClose = () => { pop.remove(); popClose = null; stop(); btn.setAttribute("aria-expanded", "false"); };
    pop.addEventListener("change", (e) => {
      const c = e.target.dataset.col; if (!c) return;
      if (e.target.checked) state.hidden.delete(c); else if (state.hidden.size < columns.length - 1) state.hidden.add(c); else e.target.checked = true;
      const pos = pop.scrollTop; draw(); pop.scrollTop = pos; render();
      pop.querySelector(`[data-col="${CSS.escape(c)}"]`)?.focus();
    });
    pop.addEventListener("click", (e) => {
      if (e.target.closest("[data-reset]")) { state.hidden = new Set(columns.filter((c) => c.startsWith("_"))); draw(); render(); }
    });
    pop.querySelector("input")?.focus();
  });
  render();
  return { render, state };
}
