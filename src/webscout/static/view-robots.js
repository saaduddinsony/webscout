// Robots: list (table / cards) and robot detail (data, steps, runs, definition).
import { html, raw, mount, ico, esc, $, $$, on, get, post, del, download, runRobot, toast, confirmDialog, openDialog, statusBadge, timeEl, duration,
  fmtNum, emptyState, errorState, skeletonRows, copyText, store, localTime, fullTime } from "./lib.js";
import { dataTable } from "./datatable.js";

/* ───────── list ───────── */
export async function renderRobots({ el, crumbs, go, invalidate, loadRobots, alive }) {
  crumbs([{ label: "Robots" }]);
  mount(el, html`<div class="page-head"><div><h1>Robots</h1><p class="sub">A robot is a saved recipe: open a page, extract a list, follow pagination.</p></div></div><div class="card">${skeletonRows(5, 5)}</div>`);
  const [robots, ov] = await Promise.all([loadRobots(true), get("/overview")]);
  if (!alive()) return;
  const last = ov.last_run_by_robot;
  const ui = { q: "", filter: "all", view: store.get("robots_view", "table"), running: new Set() };
  const statusOf = (r) => (ui.running.has(r.id) ? "running" : last[r.id]?.status || "never");
  const domains = (r) => r.definition?.allowed_domains || r.allowed_domains || [];

  function draw() {
    const list = robots.filter((r) => {
      const q = ui.q.toLowerCase();
      if (q && !(`${r.name} ${r.id} ${domains(r).join(" ")}`.toLowerCase().includes(q))) return false;
      const s = statusOf(r);
      if (ui.filter === "healthy") return s === "succeeded";
      if (ui.filter === "attention") return s === "failed" || s === "blocked";
      if (ui.filter === "never") return s === "never";
      return true;
    });
    const counts = { all: robots.length, healthy: robots.filter((r) => statusOf(r) === "succeeded").length, attention: robots.filter((r) => ["failed", "blocked"].includes(statusOf(r))).length, never: robots.filter((r) => statusOf(r) === "never").length };
    const runBtn = (r) => html`<button class="btn sm" data-run="${r.id}" ${raw(ui.running.has(r.id) ? "disabled" : "")} aria-label="Run ${r.name}">${ui.running.has(r.id) ? raw('<span class="spinner"></span>') : ico("play", 13)} ${ui.running.has(r.id) ? "Running" : "Run"}</button>`;
    mount($("#robots-body"), !robots.length ? html`<div class="card">${emptyState({ art: "robots", title: "No robots yet", text: "Create one from any page URL. Webscout detects the list and fields for you.", actions: html`<a class="btn primary" href="#/new">${ico("plus", 16)} New robot</a>` })}</div>`
      : !list.length ? html`<div class="card">${emptyState({ art: "search", title: "No robots match", text: "Try a different search or filter.", actions: html`<button class="btn" data-clear>Clear filters</button>` })}</div>`
      : ui.view === "cards" ? html`<div class="cards">${list.map((r) => { const l = last[r.id]; return html`<article class="card rcard" data-open="${r.id}" tabindex="0" aria-label="${r.name}">
          <div class="row" style="justify-content:space-between;align-items:flex-start"><div style="min-width:0"><h3>${r.name}</h3><div class="mono muted" style="font-size:12px;overflow:hidden;text-overflow:ellipsis">${r.id}</div></div>${statusBadge(statusOf(r))}</div>
          <p class="desc">${r.definition?.description || "No description."}</p>
          <div class="chips">${domains(r).map((d) => html`<span class="chip mono">${d}</span>`)}</div>
          <div class="meta"><span><b>${l ? fmtNum(l.rows) : "—"}</b> rows</span><span>${l ? timeEl(l.started_at) : "never run"}</span><span class="spacer"></span>${runBtn(r)}</div></article>`; })}</div>`
      : html`<div class="card"><div class="table-wrap"><table class="t" aria-label="Robots"><thead><tr><th scope="col">Robot</th><th scope="col">Domain</th><th scope="col">Last run</th><th scope="col">Last run time</th><th scope="col" class="right">Rows</th><th scope="col" class="actions-col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${
        list.map((r) => { const l = last[r.id]; return html`<tr class="link" data-open="${r.id}" tabindex="0"><td><div class="primary-cell"><b>${r.name}</b><small>${r.id}</small></div></td>
          <td><div class="chips">${domains(r).slice(0, 2).map((d) => html`<span class="chip mono">${d}</span>`)}</div></td><td>${statusBadge(statusOf(r))}</td>
          <td>${l ? timeEl(l.started_at) : html`<span class="muted">Never</span>`}</td><td class="right num">${l ? fmtNum(l.rows) : html`<span class="muted">—</span>`}</td>
          <td class="actions-col"><div class="row">${runBtn(r)}<span class="muted" aria-hidden="true">${ico("chevron-right", 16)}</span></div></td></tr>`; })}</tbody></table></div></div>`);
    $$("[data-filter]", el).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.filter === ui.filter)));
    $$("[data-count-f]", el).forEach((b) => { b.textContent = counts[b.dataset.countF]; });
    $$("[data-view]", el).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === ui.view)));
  }

  mount(el, html`<div class="page-head"><div><h1>Robots</h1><p class="sub">A robot is a saved recipe: open a page, extract a list, follow pagination.</p></div>
      <div class="actions"><a class="btn primary" href="#/new">${ico("plus", 16)} New robot</a></div></div>
    <div class="toolbar"><div class="input-icon">${ico("search", 16)}<input class="input" type="search" placeholder="Search robots…" aria-label="Search robots" id="rq"></div>
      <div class="seg" role="group" aria-label="Filter">${[["all", "All"], ["healthy", "Healthy"], ["attention", "Needs attention"], ["never", "Never run"]].map(([k, l]) => html`<button data-filter="${k}" aria-pressed="false">${l} <span class="muted num" data-count-f="${k}"></span></button>`)}</div>
      <span class="grow"></span>
      <div class="seg" role="group" aria-label="View"><button data-view="table" aria-pressed="false" aria-label="Table view">${ico("list-checks", 16)}</button><button data-view="cards" aria-pressed="false" aria-label="Card view">${ico("layout-dashboard", 16)}</button></div></div>
    <div id="robots-body"></div>`);
  draw();
  $("#rq").addEventListener("input", (e) => { ui.q = e.target.value.trim(); draw(); });
  on(el, "click", "[data-filter]", (e, b) => { ui.filter = b.dataset.filter; draw(); });
  on(el, "click", "[data-view]", (e, b) => { ui.view = b.dataset.view; store.set("robots_view", ui.view); draw(); });
  on(el, "click", "[data-clear]", () => { ui.q = ""; ui.filter = "all"; $("#rq").value = ""; draw(); });
  on(el, "click", "[data-run]", async (e, b) => {
    e.stopPropagation();
    const id = b.dataset.run; ui.running.add(id); draw();
    try {
      const run = await runRobot(id, {});
      last[id] = { ...(last[id] || {}), ...run, rows: Object.values(run.data || {}).reduce((a, v) => a + (Array.isArray(v) ? v.length : v ? 1 : 0), 0), started_at: run.started_at };
      toast(run.status === "succeeded" ? { type: "success", title: `${id} finished`, message: `${fmtNum(last[id].rows)} rows in ${duration(run.duration_ms ?? null)}` } : { type: "error", title: `${id} ${run.status}`, message: run.error || "" });
    } catch (err) { toast({ type: "error", title: "Run failed to start", message: err.message }); }
    ui.running.delete(id); if (alive()) draw();
  });
  const open = (t) => go(`/robots/${encodeURIComponent(t.dataset.open)}`);
  on(el, "click", "[data-open]", (e, t) => { if (!e.target.closest("button, a")) open(t); });
  on(el, "keydown", "[data-open]", (e, t) => { if (e.key === "Enter" && e.target === t) open(t); });
}

/* ───────── detail ───────── */
const STEP_ICON = { goto: "globe", click: "zap", fill: "square-pen", press: "corner-down-left", select: "chevrons-up-down", wait: "clock", scroll: "arrow-down", extract_list: "table-2", extract_fields: "list-checks", screenshot: "eye" };
const sel = (s) => (Array.isArray(s) ? html`<code class="sel">${s[0]}</code>${s.length > 1 ? html` <span class="muted">+${s.length - 1} fallback${s.length > 2 ? "s" : ""}</span>` : ""}` : html`<code class="sel">${s}</code>`);

function stepView(st, i) {
  const a = st.action; let title = a, sub = html``, extra = html``;
  if (a === "goto") { title = "Open page"; sub = html`<code class="sel">${st.url}</code>`; }
  else if (a === "click") { title = "Click"; sub = sel(st.selector); }
  else if (a === "fill") { title = "Type into field"; sub = html`${sel(st.selector)} ${st.value_env ? html`from secret <code class="sel">$${st.value_env}</code>` : html`with “${st.value ?? ""}”`}`; }
  else if (a === "press") { title = `Press ${st.key}`; sub = st.selector ? sel(st.selector) : html``; }
  else if (a === "select") { title = "Choose option"; sub = html`${sel(st.selector)} → ${st.value ?? st.label ?? ""}`; }
  else if (a === "wait") { title = "Wait"; sub = st.selector ? html`until ${sel(st.selector)} appears` : html`${st.ms ?? ""} ms`; }
  else if (a === "scroll") { title = "Scroll"; sub = html`${st.selector ? sel(st.selector) : "the page"}`; }
  else if (a === "screenshot") { title = "Take screenshot"; }
  else if (a === "extract_list" || a === "extract_fields") {
    const fields = Object.entries(st.fields || {});
    title = a === "extract_list" ? html`Extract list <span class="chip mono">${st.name}</span>` : html`Extract fields <span class="chip mono">${st.name}</span>`;
    sub = a === "extract_list" ? html`Each item matches ${sel(st.item_selector)}${st.limit ? html` · up to ${st.limit} rows` : ""}` : html`${fields.length} fields from the page`;
    extra = html`<div class="fields"><table><thead><tr><th>Field</th><th>Selector</th><th>Reads</th></tr></thead><tbody>${fields.map(([k, f]) => html`<tr><td><b>${k}</b></td><td>${sel(f.selector)}</td><td class="muted">${f.attr ? `@${f.attr}` : "text"}${f.type && f.type !== "string" ? ` · ${f.type}` : ""}${f.multiple ? " · list" : ""}</td></tr>`)}</tbody></table></div>`;
    if (st.paginate) extra = html`${extra}<div class="chips" style="margin-top:12px"><span class="chip">${ico("chevron-right", 12)} ${st.paginate.mode === "load_more" ? "Load more button" : "Next page"}: ${sel(st.paginate.next_selector)}</span><span class="chip">up to ${st.paginate.max_pages} page${st.paginate.max_pages > 1 ? "s" : ""}</span></div>`;
  }
  return html`<li class="step"><span class="step-ico">${ico(STEP_ICON[a] || "zap", 18)}</span><div class="step-body"><div class="step-title"><span class="muted num" style="font-weight:500">${i + 1}.</span> ${title}</div><div class="step-sub">${sub}</div>${extra}</div></li>`;
}

const rowCount = (data) => Object.entries(data || {}).filter(([k]) => !k.startsWith("_")).reduce((a, [, v]) => a + (Array.isArray(v) ? v.length : v ? 1 : 0), 0);

export async function renderRobot({ el, params: [id], query, crumbs, go, invalidate, alive }) {
  crumbs([{ label: "Robots", href: "#/robots" }, { label: id }]);
  mount(el, html`<div class="page-head"><div><div class="skeleton" style="width:280px;height:30px"></div><div class="skeleton" style="width:180px;height:16px;margin-top:10px"></div></div></div><div class="card">${skeletonRows(6, 5)}</div>`);
  const [robot, runs] = await Promise.all([get(`/robots/${encodeURIComponent(id)}`), get(`/robots/${encodeURIComponent(id)}/runs?limit=25`)]);
  if (!alive()) return;
  crumbs([{ label: "Robots", href: "#/robots" }, { label: robot.name }]);
  const def = robot.definition;
  const ui = { tab: query.tab || "data", runs, current: null, dataset: null, running: false, elapsed: 0 };

  async function loadCurrent() {
    ui.current = null; ui.error = null;
    try {
      if (query.run) ui.current = await get(`/runs/${encodeURIComponent(query.run)}`);
      else if (runs.length) ui.current = await get(`/runs/${encodeURIComponent(runs.find((r) => r.status === "succeeded")?.run_id || runs[0].run_id)}`);
    } catch (e) { ui.error = e; }
    const sets = Object.keys(ui.current?.data || {}).filter((k) => !k.startsWith("_"));
    ui.dataset = sets.includes(ui.dataset) ? ui.dataset : sets[0] || null;
  }

  const head = () => {
    const lastStatus = ui.running ? "running" : ui.runs[0]?.status || "never";
    return html`<div class="page-head"><div>
      <div class="title-row"><h1>${robot.name}</h1>${statusBadge(lastStatus)}</div>
      <p class="sub"><span class="mono">${robot.id}</span>${def.description ? html` · ${def.description}` : ""}</p>
      <div class="chips" style="margin-top:12px">${(def.allowed_domains || []).map((d) => html`<span class="chip mono">${ico("globe", 12)} ${d}</span>`)}<span class="chip">${ico("clock", 12)} ${def.rate_limit_ms || 0} ms between pages</span></div></div>
      <div class="actions"><button class="btn ghost icon-only danger" data-delete aria-label="Delete robot" title="Delete robot">${ico("trash-2", 16)}</button>
        <button class="btn" data-diagnose>${ico("stethoscope", 16)} Diagnose</button>
        <button class="btn" data-options>${ico("settings", 16)} Run options</button>
        <button class="btn primary" data-run ${raw(ui.running ? "disabled" : "")}>${ui.running ? raw('<span class="spinner"></span>') : ico("play", 16)} ${ui.running ? "Running…" : "Run now"}</button></div></div>`;
  };

  function dataTab() {
    const r = ui.current;
    if (ui.error) return html`<div class="card">${errorState(ui.error)}</div>`;
    if (!r) return html`<div class="card">${emptyState({ art: "data", title: "No data yet", text: "Run this robot to collect its first rows. Results appear here as a table you can filter, sort and download.", actions: html`<button class="btn primary" data-run>${ico("play", 16)} Run now</button>` })}</div>`;
    const sets = Object.keys(r.data || {}).filter((k) => !k.startsWith("_"));
    const meta = html`<div class="row" style="gap:16px;flex-wrap:wrap;margin-bottom:16px;font-size:13px;color:var(--text-3)">${statusBadge(r.status)}
      <span><b class="num" style="color:var(--text)">${fmtNum(rowCount(r.data))}</b> rows</span><span><b class="num" style="color:var(--text)">${r.pages_visited}</b> page${r.pages_visited === 1 ? "" : "s"}</span><span>${duration(r.duration_ms)}</span>
      <span title="${fullTime(r.started_at)}">${localTime(r.started_at)}</span><span class="mono">${r.run_id}</span>
      ${query.run || ui.runs[0]?.run_id !== r.run_id ? html`<a href="#/robots/${encodeURIComponent(id)}">Show latest</a>` : ""}</div>`;
    if (r.status !== "succeeded") {
      const policy = r.status === "blocked";
      return html`${meta}<div class="alert ${policy ? "warning" : "danger"}">${ico(policy ? "shield-alert" : "triangle-alert", 18)}<div><b>${policy ? "Blocked by policy" : "The run failed"}</b><div>${r.error || "No error message was recorded."}</div>
        ${policy ? html`<div style="margin-top:6px;opacity:.9">Webscout only visits allow-listed domains, honours robots.txt and never solves CAPTCHAs.</div>` : ""}</div></div>`;
    }
    return html`${meta}${sets.length > 1 ? html`<div class="seg" role="tablist" aria-label="Dataset" style="margin-bottom:12px">${sets.map((s) => html`<button role="tab" aria-selected="${s === ui.dataset}" data-ds="${s}">${s} <span class="muted num">${Array.isArray(r.data[s]) ? r.data[s].length : 1}</span></button>`)}</div>` : ""}
      <div class="card" id="dt"></div>`;
  }

  function stepsTab() { return html`<div class="card"><div class="card-body"><ol class="steps" aria-label="Robot steps">${def.steps.map(stepView)}</ol></div></div>`; }
  function runsTab() {
    if (!ui.runs.length) return html`<div class="card">${emptyState({ art: "runs", title: "No runs yet", text: "Every run is kept here with its status, duration and data.", actions: html`<button class="btn primary" data-run>${ico("play", 16)} Run now</button>` })}</div>`;
    return html`<div class="card"><div class="table-wrap"><table class="t" aria-label="Runs"><thead><tr><th scope="col">Run</th><th scope="col">Status</th><th scope="col" class="right">Rows</th><th scope="col" class="right">Pages</th><th scope="col" class="right">Duration</th><th scope="col">Started</th></tr></thead><tbody>${
      ui.runs.map((r) => html`<tr class="link" data-open-run="${r.run_id}" tabindex="0"><td><div class="primary-cell"><b class="mono" style="font-size:13px">${r.run_id}</b>${r.error ? html`<small style="font-family:var(--font);color:var(--danger)" title="${r.error}">${r.error}</small>` : ""}</div></td><td>${statusBadge(r.status)}</td>
        <td class="right num">${fmtNum(r.rows)}</td><td class="right num">${r.pages_visited}</td><td class="right num">${duration(r.duration_ms)}</td><td title="${fullTime(r.started_at)}">${timeEl(r.started_at)}</td></tr>`)}</tbody></table></div></div>`;
  }
  function defTab() {
    const json = JSON.stringify(def, null, 2);
    return html`<div class="card"><div class="card-head"><div><h2>Definition</h2><div class="sub">The JSON a robot is stored as. Edit it in the New robot editor or via the API.</div></div>
      <div class="row"><button class="btn sm" data-copy>${ico("copy", 14)} Copy</button></div></div><div class="card-body copy-wrap"><pre class="code" tabindex="0">${json}</pre></div></div>`;
  }

  function draw() {
    const tabs = [["data", "Data"], ["steps", "Steps", def.steps.length], ["runs", "Runs", ui.runs.length], ["definition", "Definition"]];
    mount(el, html`${head()}
      <div id="banner" ${raw(ui.running ? "" : "hidden")}><div class="run-banner" role="status"><span class="spinner" style="width:20px;height:20px"></span><div class="grow"><b>Running ${robot.name}…</b> <span class="muted" id="elapsed">0.0 s</span>
        <div class="progress indeterminate" aria-hidden="true"><i></i></div></div></div></div>
      <div class="tabs" role="tablist" aria-label="Robot sections">${tabs.map(([k, l, n]) => html`<button class="tab" role="tab" id="tab-${k}" aria-selected="${ui.tab === k}" aria-controls="panel" data-tab="${k}" tabindex="${ui.tab === k ? 0 : -1}">${l}${n !== undefined ? html`<span class="count">${n}</span>` : ""}</button>`)}</div>
      <div id="panel" role="tabpanel" aria-labelledby="tab-${ui.tab}">${ui.tab === "steps" ? stepsTab() : ui.tab === "runs" ? runsTab() : ui.tab === "definition" ? defTab() : dataTab()}</div>`);
    if (ui.tab === "data") mountTable();
  }
  function mountTable() {
    const host = $("#dt"); const r = ui.current;
    if (!host || !r?.data || !ui.dataset) return;
    const v = r.data[ui.dataset];
    const rows = Array.isArray(v) ? v : [v];
    dataTable(host, { rows, title: ui.dataset, filename: `${id}-${ui.dataset}`,
      onDownload: (fmt) => download(`/runs/${encodeURIComponent(r.run_id)}/export?format=${fmt}&dataset=${encodeURIComponent(ui.dataset)}`, `${id}-${ui.dataset}.${fmt}`) });
  }

  async function startRun(inputs = {}) {
    if (ui.running) return;
    ui.running = true; ui.tab = "data"; draw();
    const t0 = Date.now(); const timer = setInterval(() => { const e = $("#elapsed"); if (e) e.textContent = ((Date.now() - t0) / 1000).toFixed(1) + " s"; }, 100);
    try {
      const run = await runRobot(id, inputs);
      ui.runs = await get(`/robots/${encodeURIComponent(id)}/runs?limit=25`);
      delete query.run; ui.current = run; const sets = Object.keys(run.data || {}).filter((k) => !k.startsWith("_")); ui.dataset = sets[0] || null;
      toast(run.status === "succeeded" ? { type: "success", title: "Run finished", message: `${fmtNum(rowCount(run.data))} rows from ${run.pages_visited} page${run.pages_visited === 1 ? "" : "s"}` }
        : { type: "error", title: run.status === "blocked" ? "Run blocked by policy" : "Run failed", message: run.error || "" });
      invalidate();
    } catch (e) { toast({ type: "error", title: "Run failed to start", message: e.message }); }
    clearInterval(timer); ui.running = false; if (alive()) draw();
  }

  await loadCurrent();
  if (!alive()) return;
  draw();
  if (query.autorun) { delete query.autorun; history.replaceState(null, "", `#/robots/${encodeURIComponent(id)}`); startRun(); }

  on(el, "click", "[data-run]", () => startRun());
  on(el, "click", "[data-tab]", (e, b) => { ui.tab = b.dataset.tab; draw(); $(`#tab-${ui.tab}`)?.focus(); });
  on(el, "keydown", "[data-tab]", (e) => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const keys = $$("[data-tab]", el).map((b) => b.dataset.tab); const i = keys.indexOf(ui.tab);
    ui.tab = keys[(i + (e.key === "ArrowRight" ? 1 : keys.length - 1)) % keys.length]; draw(); $(`#tab-${ui.tab}`)?.focus();
  });
  on(el, "click", "[data-ds]", (e, b) => { ui.dataset = b.dataset.ds; draw(); });
  on(el, "click", "[data-open-run]", async (e, row) => { query.run = row.dataset.openRun; await loadCurrent(); ui.tab = "data"; draw(); history.replaceState(null, "", `#/robots/${encodeURIComponent(id)}?run=${query.run}`); });
  on(el, "keydown", "[data-open-run]", (e, row) => { if (e.key === "Enter") row.click(); });
  on(el, "click", "[data-copy]", () => copyText(JSON.stringify(def, null, 2)));
  on(el, "click", "[data-delete]", async () => {
    if (!await confirmDialog({ title: `Delete “${robot.name}”?`, message: "The robot is removed. Its run history stays in the database. Monitors that use it will stop working.", confirm: "Delete robot", danger: true })) return;
    try { await del(`/robots/${encodeURIComponent(id)}`); invalidate(); toast({ type: "success", title: "Robot deleted" }); go("/robots"); }
    catch (e) { toast({ type: "error", title: "Could not delete", message: e.message }); }
  });
  on(el, "click", "[data-options]", () => {
    const inputs = def.inputs || {}; const keys = Object.keys(inputs);
    openDialog({ title: "Run options", subtitle: "Override this robot's inputs for a single run.",
      body: keys.length ? html`<div class="stack">${keys.map((k) => html`<div class="field"><label for="in-${k}">${k}</label><input class="input" id="in-${k}" data-input="${k}" value="${inputs[k]}"></div>`)}</div>` : html`<p class="muted">This robot has no inputs. It always runs as defined.</p>`,
      actions: [{ label: "Cancel" }, { label: "Run", kind: "primary", submit: true, onClick: (d) => { const vals = {}; $$("[data-input]", d).forEach((i) => { vals[i.dataset.input] = i.value; }); startRun(vals); } }] });
  });
  on(el, "click", "[data-diagnose]", async (e, b) => {
    b.disabled = true; const prev = b.innerHTML; b.innerHTML = '<span class="spinner"></span> Checking…';
    try {
      const d = await post(`/robots/${encodeURIComponent(id)}/diagnose`, {});
      const ok = d.healthy;
      openDialog({ title: ok ? "All selectors match" : `${d.issues.length} problem${d.issues.length === 1 ? "" : "s"} found`, wide: true,
        subtitle: ok ? "Every selector found its elements on the live page." : "Some selectors no longer match what the site shows.",
        body: html`${d.error ? html`<div class="alert warning" style="margin-bottom:12px">${ico("triangle-alert", 18)}<div>${d.error}</div></div>` : ""}<div class="card"><div class="table-wrap"><table class="t compact" aria-label="Selector checks"><thead><tr><th>Step</th><th>Target</th><th>Selector</th><th class="right">Matches</th></tr></thead><tbody>${
          d.checked.map((c) => { const bad = d.issues.some((i) => i.step === c.step && i.kind === c.kind && i.field === c.field); return html`<tr><td class="num">${c.step + 1}</td><td>${c.field || "list items"}</td><td><code class="sel">${Array.isArray(c.selector) ? c.selector[0] : c.selector}</code></td>
            <td class="right"><span class="badge ${bad ? "danger" : "success"}">${bad ? "No match" : c.matches ?? "OK"}</span></td></tr>`; })}</tbody></table></div></div>`,
        actions: ok ? [{ label: "Done", kind: "primary" }] : [{ label: "Close" }, { label: "Suggest repairs", kind: "primary", onClick: () => { setTimeout(() => repair(), 50); } }] });
    } catch (err) { toast({ type: "error", title: "Diagnose failed", message: err.message }); }
    b.disabled = false; b.innerHTML = prev;
  });
  async function repair() {
    toast({ type: "info", title: "Looking for replacement selectors…", ms: 2500 });
    try {
      const r = await post(`/robots/${encodeURIComponent(id)}/repair`, { apply: false });
      openDialog({ title: `${r.fixes.length} verified fix${r.fixes.length === 1 ? "" : "es"}`, wide: true, subtitle: r.llm_used ? "Candidates came from heuristics and your LLM; each was verified on the live page." : "Found with built-in heuristics. Each was verified on the live page.",
        body: html`${r.fixes.length ? html`<div class="stack">${r.fixes.map((f) => html`<div class="card card-body" style="padding:12px 16px"><b>${f.kind === "item_selector" ? "List items" : f.field}</b><div class="muted" style="font-size:13px;margin-top:4px">${ico("arrow-right", 12)} <code class="sel">${f.new}</code>${f.sample_value ? html` · sample: “${String(f.sample_value).slice(0, 60)}”` : ""}</div></div>`)}</div>` : html`<p class="muted">No verified fixes were found.</p>`}
          ${r.unresolved.length ? html`<div class="alert warning" style="margin-top:12px">${ico("triangle-alert", 18)}<div>${r.unresolved.length} problem${r.unresolved.length === 1 ? "" : "s"} could not be repaired.${r.note ? " " + r.note : ""}</div></div>` : ""}`,
        actions: [{ label: "Close" }, ...(r.patched_robot ? [{ label: "Save patched robot", kind: "primary", onClick: async () => { await post("/robots", r.patched_robot); toast({ type: "success", title: "Robot updated" }); go(`/robots/${encodeURIComponent(id)}?tab=steps`); location.reload(); } }] : [])] });
    } catch (err) { toast({ type: "error", title: "Repair failed", message: err.message }); }
  }
}
