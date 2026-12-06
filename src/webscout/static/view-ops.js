// Runs, Bulk runs, Workflows, Settings.
import { html, raw, mount, ico, $, $$, on, get, post, del, download, toast, store, confirmDialog, openDialog, statusBadge, timeEl, duration, fmtNum, copyText, sleep,
  emptyState, errorState, skeletonRows, fullTime } from "./lib.js";
import { dataTable } from "./datatable.js";

/* ───────── runs ───────── */
export async function renderRuns({ el, crumbs, go, alive }) {
  crumbs([{ label: "Runs" }]);
  mount(el, html`<div class="page-head"><div><h1>Runs</h1></div></div><div class="card">${skeletonRows(8, 6)}</div>`);
  const runs = await get("/runs?limit=200");
  if (!alive()) return;
  const ui = { q: "", f: "all" };
  const draw = () => {
    const list = runs.filter((r) => (ui.f === "all" || (ui.f === "failed" ? ["failed", "blocked"].includes(r.status) : r.status === ui.f)) && (!ui.q || `${r.robot_name} ${r.robot_id} ${r.run_id}`.toLowerCase().includes(ui.q.toLowerCase())));
    mount($("#runs-body"), !runs.length ? html`<div class="card">${emptyState({ art: "runs", title: "No runs yet", text: "Run a robot and every run is recorded here with its status, rows and timing.", actions: html`<a class="btn primary" href="#/robots">Go to robots</a>` })}</div>`
      : !list.length ? html`<div class="card">${emptyState({ art: "search", title: "No runs match", text: "Try another filter.", actions: html`<button class="btn" data-clear>Clear filters</button>` })}</div>`
      : html`<div class="card"><div class="table-wrap tall"><table class="t" aria-label="Runs"><thead><tr><th scope="col">Robot</th><th scope="col">Status</th><th scope="col" class="right">Rows</th><th scope="col" class="right">Pages</th><th scope="col" class="right">Duration</th><th scope="col">Started</th></tr></thead><tbody>${
        list.map((r) => html`<tr class="link" tabindex="0" data-run="${r.robot_id}|${r.run_id}"><td><div class="primary-cell"><b>${r.robot_name}</b><small>${r.run_id}</small></div></td><td>${statusBadge(r.status)}${r.error ? html`<div class="muted" style="font-size:12px;max-width:340px;overflow:hidden;text-overflow:ellipsis" title="${r.error}">${r.error}</div>` : ""}</td>
          <td class="right num">${fmtNum(r.rows)}</td><td class="right num">${r.pages_visited}</td><td class="right num">${duration(r.duration_ms)}</td><td title="${fullTime(r.started_at)}">${timeEl(r.started_at)}</td></tr>`)}</tbody></table></div>
        <div class="t-footer"><span class="num">${fmtNum(list.length)} of ${fmtNum(runs.length)} recent runs</span></div></div>`);
    $$("[data-f]", el).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.f === ui.f)));
  };
  mount(el, html`<div class="page-head"><div><h1>Runs</h1><p class="sub">Every robot run, newest first.</p></div></div>
    <div class="toolbar"><div class="input-icon">${ico("search", 16)}<input class="input" type="search" placeholder="Filter by robot or run ID…" aria-label="Filter runs" id="rq"></div>
      <div class="seg" role="group" aria-label="Status">${[["all", "All"], ["succeeded", "Succeeded"], ["failed", "Failed"], ["running", "Running"]].map(([k, l]) => html`<button data-f="${k}" aria-pressed="false">${l}</button>`)}</div></div><div id="runs-body"></div>`);
  draw();
  $("#rq").addEventListener("input", (e) => { ui.q = e.target.value.trim(); draw(); });
  on(el, "click", "[data-f]", (e, b) => { ui.f = b.dataset.f; draw(); });
  on(el, "click", "[data-clear]", () => { ui.q = ""; ui.f = "all"; $("#rq").value = ""; draw(); });
  const open = (t) => { const [rid, run] = t.dataset.run.split("|"); go(`/robots/${encodeURIComponent(rid)}?run=${run}`); };
  on(el, "click", "[data-run]", (e, t) => open(t)); on(el, "keydown", "[data-run]", (e, t) => { if (e.key === "Enter") open(t); });
}

/* ───────── batch results (shared by bulk + workflows) ───────── */
async function pollBatch(id, onTick) {
  for (;;) { await sleep(900); const b = await get(`/batches/${encodeURIComponent(id)}`); onTick(b); if (b.status !== "running") return b; }
}
function batchResult(host, b, name) {
  const sets = Object.keys(b.results?.datasets || {});
  const failed = (b.results?.runs || []).filter((r) => r && r.status !== "succeeded");
  mount(host, html`<div class="row" style="gap:16px;flex-wrap:wrap;margin:24px 0 12px">${statusBadge(b.status)}<span class="muted"><b class="num" style="color:var(--text)">${b.done}</b> succeeded${b.failed ? html` · <b class="num bad-text">${b.failed}</b> failed` : ""} of ${b.total}</span></div>
    ${failed.length ? html`<div class="alert warning" style="margin-bottom:12px">${ico("triangle-alert", 18)}<div><b>${failed.length} row${failed.length > 1 ? "s" : ""} did not finish.</b>${failed.slice(0, 3).map((r) => html`<div class="muted" style="font-size:13px">${r.inputs?.start_url || "row " + (r.index + 1)} — ${r.error || r.status}</div>`)}</div></div>` : ""}
    ${sets.length ? html`<div class="card" id="bt"></div>` : html`<div class="card">${emptyState({ art: "data", title: "No rows collected", text: "None of the runs produced data." })}</div>`}`);
  if (sets.length) {
    const rows = b.results.datasets[sets[0]];
    dataTable($("#bt", host), { rows, title: sets[0], onDownload: (fmt) => download(`/batches/${encodeURIComponent(b.batch_id || b.id)}/export?format=${fmt}`, `${name}.${fmt}`) });
  }
}
const progressView = (b) => html`<div class="run-banner" role="status" style="margin-top:24px"><span class="spinner" style="width:20px;height:20px"></span><div class="grow"><b>${b.done + b.failed} of ${b.total} done</b>${b.failed ? html` <span class="bad-text">· ${b.failed} failed</span>` : ""}
  <div class="progress" aria-hidden="true"><i style="width:${b.total ? Math.round(((b.done + b.failed) / b.total) * 100) : 0}%"></i></div></div></div>`;

/* ───────── bulk ───────── */
export async function renderBulk({ el, crumbs, loadRobots, alive }) {
  crumbs([{ label: "Bulk runs" }]);
  const robots = await loadRobots();
  if (!alive()) return;
  if (!robots.length) { mount(el, html`<div class="page-head"><div><h1>Bulk runs</h1></div></div><div class="card">${emptyState({ art: "bulk", title: "Create a robot first", text: "A bulk run executes one robot once for every row of a CSV.", actions: html`<a class="btn primary" href="#/new">New robot</a>` })}</div>`); return; }
  mount(el, html`<div class="page-head"><div><h1>Bulk runs</h1><p class="sub">Run one robot for every row of a CSV. A <code>url</code> column fills the robot's <code>start_url</code>; any other column becomes an input of the same name.</p></div></div>
    <div class="card"><div class="card-body stack">
      <div class="field" style="max-width:360px"><label for="b-robot">Robot</label><select class="select" id="b-robot">${robots.map((r) => html`<option value="${r.id}">${r.name}</option>`)}</select></div>
      <div class="field"><div class="row" style="justify-content:space-between"><label for="b-csv">CSV</label>
        <div class="row"><button class="btn ghost sm" data-sample>Insert example</button><label class="btn ghost sm" style="cursor:pointer">${ico("download", 14, "")} Upload .csv<input type="file" accept=".csv,text/csv" id="b-file" class="sr-only"></label></div></div>
        <textarea class="textarea" id="b-csv" style="min-height:150px" placeholder="url&#10;https://books.toscrape.com/catalogue/page-1.html&#10;https://books.toscrape.com/catalogue/page-2.html" spellcheck="false"></textarea><span class="hint">The first line is the header. Up to the server's WEBSCOUT_MAX_BULK_ROWS rows; the per-host rate limit applies to every row.</span></div>
      <div><button class="btn primary" data-start>${ico("play", 16)} Start bulk run</button></div></div></div><div id="b-out" aria-live="polite"></div>`);
  on(el, "click", "[data-sample]", () => { $("#b-csv").value = "url\nhttps://books.toscrape.com/catalogue/page-1.html\nhttps://books.toscrape.com/catalogue/page-2.html\n"; });
  on(el, "change", "#b-file", async (e, i) => { const f = i.files[0]; if (f) $("#b-csv").value = await f.text(); });
  on(el, "click", "[data-start]", async (e, btn) => {
    const csv = $("#b-csv").value; if (!csv.trim()) { toast({ type: "error", title: "Add some CSV rows first" }); $("#b-csv").focus(); return; }
    btn.disabled = true; const out = $("#b-out");
    try {
      let b = await post(`/robots/${encodeURIComponent($("#b-robot").value)}/bulk`, { csv, wait: false });
      const total = b.total; const id = b.batch_id; mount(out, progressView({ done: 0, failed: 0, total }));
      b = await pollBatch(id, (x) => { if (alive()) mount(out, progressView(x)); });
      if (!alive()) return;
      batchResult(out, { ...b, batch_id: id }, id);
      toast(b.status === "succeeded" ? { type: "success", title: "Bulk run finished", message: `${b.done} of ${b.total} rows succeeded` } : { type: "error", title: "Bulk run " + b.status, message: `${b.failed} of ${b.total} failed` });
    } catch (err) { toast({ type: "error", title: "Bulk run failed", message: err.message }); mount(out, html``); }
    btn.disabled = false;
  });
}

/* ───────── workflows ───────── */
export async function renderWorkflows({ el, crumbs, loadRobots, loadWorkflows, invalidate, alive }) {
  crumbs([{ label: "Workflows" }]);
  const [robots, wfs] = await Promise.all([loadRobots(), loadWorkflows(true)]);
  if (!alive()) return;
  let list = wfs; const running = new Set();
  const nameOf = (id) => robots.find((r) => r.id === id)?.name || id;
  function draw() {
    mount($("#wf-body"), !list.length ? html`<div class="card">${emptyState({ art: "workflows", title: "No workflows yet", text: "A workflow feeds a list robot into a detail robot: scrape a catalogue page, then open every item and merge the details into one dataset.",
      actions: robots.length > 1 ? html`<button class="btn primary" data-new>${ico("plus", 16)} New workflow</button>` : html`<span class="muted">You need at least two robots (a list robot and a detail robot).</span>` })}</div>`
      : html`<div class="cards">${list.map((w) => { const d = w.definition || w; return html`<article class="card rcard" style="cursor:default"><div><h3>${w.name || w.id}</h3><div class="mono muted" style="font-size:12px">${w.id}</div></div>
        <div class="row" style="gap:10px;flex-wrap:wrap"><span class="chip">${ico("bot", 12)} ${nameOf(d.source_robot)}</span><span class="muted" aria-label="feeds">${ico("arrow-right", 14)}</span><span class="chip">${ico("file-text", 12)} ${nameOf(d.detail_robot)}</span></div>
        <div class="meta"><span>first <b>${d.limit}</b> items</span><span class="spacer"></span><button class="btn ghost icon-only sm danger" data-del="${w.id}" aria-label="Delete workflow ${w.id}">${ico("trash-2", 14)}</button>
          <button class="btn sm primary" data-run="${w.id}" ${raw(running.has(w.id) ? "disabled" : "")}>${running.has(w.id) ? raw('<span class="spinner"></span>') : ico("play", 13)} Run</button></div></article>`; })}</div>`);
  }
  mount(el, html`<div class="page-head"><div><h1>Workflows</h1><p class="sub">Deep-scrape: a list robot feeds a detail robot, and the results merge into one dataset.</p></div><div class="actions"><button class="btn primary" data-new ${raw(robots.length > 1 ? "" : "disabled")}>${ico("plus", 16)} New workflow</button></div></div><div id="wf-body"></div><div id="wf-out" aria-live="polite"></div>`);
  draw();
  on(el, "click", "[data-new]", () => {
    const opts = robots.map((r) => html`<option value="${r.id}">${r.name}</option>`);
    openDialog({ title: "New workflow", subtitle: "Each URL found by the list robot is opened by the detail robot.", wide: true,
      body: html`<div class="form-grid"><div class="field"><label for="w-id">ID</label><input class="input" id="w-id" placeholder="books-with-details"></div><div class="field"><label for="w-name">Name</label><input class="input" id="w-name" placeholder="Books with details"></div>
        <div class="field"><label for="w-src">List robot</label><select class="select" id="w-src">${opts}</select></div><div class="field"><label for="w-det">Detail robot</label><select class="select" id="w-det">${robots.map((r, i) => html`<option value="${r.id}" ${raw(i === 1 ? "selected" : "")}>${r.name}</option>`)}</select></div>
        <div class="field"><label for="w-ds">List dataset name</label><input class="input" id="w-ds" placeholder="books" aria-describedby="w-ds-h"><span class="hint" id="w-ds-h">The extract_list name in the list robot.</span></div><div class="field"><label for="w-url">URL field</label><input class="input" id="w-url" value="url"></div>
        <div class="field"><label for="w-in">Detail input</label><input class="input" id="w-in" value="start_url"></div><div class="field"><label for="w-lim">Max items</label><input class="input" id="w-lim" type="number" min="1" max="1000" value="10"></div></div>`,
      actions: [{ label: "Cancel" }, { label: "Create workflow", kind: "primary", submit: true, onClick: async (d) => {
        const v = (s) => $(s, d).value.trim(); const w = { id: v("#w-id"), name: v("#w-name") || v("#w-id"), source_robot: v("#w-src"), source_dataset: v("#w-ds") || undefined, url_field: v("#w-url"), detail_robot: v("#w-det"), detail_input: v("#w-in"), limit: Number(v("#w-lim")) };
        if (!w.id) throw new Error("Give the workflow an ID."); await post("/workflows", w); invalidate(); list = await loadWorkflows(true); draw(); toast({ type: "success", title: "Workflow created" }); } }] });
  });
  on(el, "click", "[data-del]", async (e, b) => {
    if (!await confirmDialog({ title: `Delete workflow “${b.dataset.del}”?`, message: "The robots it uses are kept.", confirm: "Delete", danger: true })) return;
    try { await del(`/workflows/${encodeURIComponent(b.dataset.del)}`); invalidate(); list = await loadWorkflows(true); draw(); toast({ type: "success", title: "Workflow deleted" }); } catch (err) { toast({ type: "error", title: "Could not delete", message: err.message }); }
  });
  on(el, "click", "[data-run]", async (e, b) => {
    const id = b.dataset.run; running.add(id); draw(); const out = $("#wf-out");
    try {
      let r = await post(`/workflows/${encodeURIComponent(id)}/runs`, { wait: false }); const bid = r.batch_id;
      mount(out, progressView({ done: 0, failed: 0, total: r.total || "?" }));
      r = await pollBatch(bid, (x) => { if (alive()) mount(out, progressView(x)); });
      if (alive()) batchResult(out, { ...r, batch_id: bid }, id);
      toast(r.status === "succeeded" ? { type: "success", title: "Workflow finished", message: `${r.done} detail pages collected` } : { type: "error", title: "Workflow " + r.status, message: r.error || `${r.failed} failed` });
    } catch (err) { toast({ type: "error", title: "Workflow failed", message: err.message }); mount(out, html``); }
    running.delete(id); if (alive()) draw();
  });
}

/* ───────── settings ───────── */
export async function renderSettings({ el, crumbs, loadStatus, applyTheme, themePref, refreshShell, cache, alive }) {
  crumbs([{ label: "Settings" }]);
  const s = await loadStatus(true);
  if (!alive()) return;
  const origin = location.origin;
  const mcp = JSON.stringify({ mcpServers: { webscout: { command: "/path/to/webscout/.venv/bin/webscout", args: ["mcp"], env: { WEBSCOUT_HOME: "/path/to/webscout-data", WEBSCOUT_ALLOWED_DOMAINS: (s.global_allowed_domains || []).join(",") || "books.toscrape.com" } } } }, null, 2);
  const cap = (title, desc, on_) => html`<div class="cap-row"><div><b style="font-weight:550">${title}</b><small>${desc}</small></div><span class="badge ${on_ ? "success" : ""}">${on_ ? "On" : "Off"}</span></div>`;
  mount(el, html`<div class="page-head"><div><h1>Settings</h1><p class="sub">Connection, appearance, and what this server has enabled.</p></div></div>
    <div class="stack" style="max-width:820px">
      <section class="card" aria-labelledby="s-conn"><div class="card-head"><div><h2 id="s-conn">Connection</h2><div class="sub">Talking to <code>${origin}</code> · Webscout v${s.version}</div></div></div>
        <div class="card-body"><form id="tok-form" class="row" style="align-items:flex-end;gap:12px;flex-wrap:wrap"><div class="field" style="flex:1;min-width:240px"><label for="s-token">API token</label><input class="input" id="s-token" type="password" autocomplete="current-password" placeholder="${store.get("token") ? "Saved in this browser" : "Only needed if WEBSCOUT_API_TOKEN is set"}"><span class="hint">Stored in this browser's local storage and sent as a Bearer token. It never leaves your machine.</span></div>
          <div class="row"><button class="btn primary" type="submit">Save token</button><button class="btn" type="button" data-clear-token>Remove</button></div></form></div></section>
      <section class="card" aria-labelledby="s-look"><div class="card-head"><h2 id="s-look">Appearance</h2></div><div class="card-body"><div class="seg" role="group" aria-label="Theme">${[["system", "System", "settings"], ["light", "Light", "sun"], ["dark", "Dark", "moon"]].map(([k, l, ic]) => html`<button data-theme="${k}" aria-pressed="${themePref() === k}">${ico(ic, 14)} ${l}</button>`)}</div></div></section>
      <section class="card" aria-labelledby="s-cap"><div class="card-head"><div><h2 id="s-cap">Capabilities</h2><div class="sub">Set with environment variables on the server. See the README.</div></div></div><div class="card-body" style="padding-top:8px;padding-bottom:8px">
        ${cap("Monitor scheduler", "Runs monitors on their schedule inside `webscout serve`.", s.scheduler)}${cap("Email alerts", "Needs WEBSCOUT_EMAIL_ALERTS=true and WEBSCOUT_SMTP_*.", s.email_alerts)}
        ${cap("LLM helpers", s.llm ? `Field naming and selector repair via ${s.llm_model}.` : "Optional. Set WEBSCOUT_LLM_ENABLED, _BASE_URL and _MODEL (local model or your own key).", s.llm)}
        ${cap("Google Sheets export", "Needs WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON and the sheets extra.", s.sheets)}${cap("Respect robots.txt", "Always on in normal use. Pages a site disallows are never fetched.", s.robots_txt)}
        <div class="cap-row"><div><b style="font-weight:550">Politeness</b><small>Minimum delay between page loads to the same host.</small></div><span class="badge plain">${fmtNum(s.min_delay_ms)} ms</span></div>
        <div class="cap-row"><div><b style="font-weight:550">Global allow-list</b><small>Robots can only visit their own allowed domains, intersected with this list when set.</small></div><div class="chips">${(s.global_allowed_domains || []).length ? s.global_allowed_domains.map((d) => html`<span class="chip mono">${d}</span>`) : html`<span class="muted">Not set</span>`}</div></div></div></section>
      <section class="card" aria-labelledby="s-mcp"><div class="card-head"><div><h2 id="s-mcp">Connect an AI agent (MCP)</h2><div class="sub">Add this to your MCP client's configuration. Paths are examples.</div></div><button class="btn sm" data-copy>${ico("copy", 14)} Copy</button></div>
        <div class="card-body"><pre class="code" tabindex="0">${mcp}</pre></div></section></div>`);
  on(el, "submit", "#tok-form", async (e) => {
    e.preventDefault(); const v = $("#s-token").value.trim(); if (!v) { toast({ type: "error", title: "Paste a token first" }); return; }
    store.set("token", v); try { await get("/robots"); toast({ type: "success", title: "Token saved" }); refreshShell(); } catch (err) { toast({ type: "error", title: err.status === 401 ? "That token was not accepted" : "Could not connect", message: err.message }); }
  });
  on(el, "click", "[data-clear-token]", () => { store.del("token"); toast({ type: "info", title: "Token removed" }); });
  on(el, "click", "[data-theme]", (e, b) => { applyTheme(b.dataset.theme); $$("[data-theme]", el).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); });
  on(el, "click", "[data-copy]", () => copyText(mcp));
}
