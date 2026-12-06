// Monitors: list, create, detail with row-level change diff.
import { html, raw, mount, ico, $, $$, on, get, post, patch, del, toast, confirmDialog, openDialog, statusBadge, timeEl, localTime, fullTime, humanInterval, nextIn,
  fmtNum, emptyState, skeletonRows } from "./lib.js";

const INTERVALS = [[900, "15 minutes"], [1800, "30 minutes"], [3600, "1 hour"], [21600, "6 hours"], [43200, "12 hours"], [86400, "1 day"], [604800, "1 week"]];

function createDialog({ robots, onDone }) {
  openDialog({ title: "New monitor", subtitle: "Re-run a robot on a schedule and get told when its rows change.", wide: true,
    body: html`<div class="form-grid">
      <div class="field"><label for="m-robot">Robot</label><select class="select" id="m-robot">${robots.map((r) => html`<option value="${r.id}">${r.name}</option>`)}</select></div>
      <div class="field"><label for="m-int">Check</label><select class="select" id="m-int">${INTERVALS.map(([s, l]) => html`<option value="${s}" ${raw(s === 3600 ? "selected" : "")}>Every ${l}</option>`)}</select></div>
      <div class="field"><label for="m-keys">Identify rows by</label><input class="input" id="m-keys" placeholder="url" aria-describedby="m-keys-h"><span class="hint" id="m-keys-h">Comma-separated field names. Needed to tell “changed” from “added + removed”.</span></div>
      <div class="field"><label for="m-name">Name (optional)</label><input class="input" id="m-name" placeholder="Prices on the shelf page"></div>
      <div class="field full"><label for="m-hook">Webhook URL (optional)</label><input class="input" id="m-hook" type="url" placeholder="https://hooks.example.com/webscout" aria-describedby="m-hook-h"><span class="hint" id="m-hook-h">Receives a JSON POST on every change. Signed with HMAC-SHA256 when WEBSCOUT_WEBHOOK_SECRET is set.</span></div>
      <div class="field full"><label for="m-mail">Email (optional)</label><input class="input" id="m-mail" type="email" placeholder="you@example.com" aria-describedby="m-mail-h"><span class="hint" id="m-mail-h">Only sends if the server has SMTP configured and WEBSCOUT_EMAIL_ALERTS=true.</span></div></div>`,
    actions: [{ label: "Cancel" }, { label: "Create monitor", kind: "primary", submit: true, onClick: async (d) => {
      const spec = { robot_id: $("#m-robot", d).value, interval: Number($("#m-int", d).value), key_fields: $("#m-keys", d).value.split(",").map((s) => s.trim()).filter(Boolean) };
      if ($("#m-name", d).value.trim()) spec.name = $("#m-name", d).value.trim();
      if ($("#m-hook", d).value.trim()) spec.webhook_url = $("#m-hook", d).value.trim();
      if ($("#m-mail", d).value.trim()) spec.email_to = [$("#m-mail", d).value.trim()];
      const m = await post("/monitors", spec);
      toast({ type: "success", title: "Monitor created", message: "Run “Check now” once to save the baseline." }); onDone(m);
    } }] });
}

export async function renderMonitors({ el, crumbs, go, invalidate, loadRobots, loadMonitors, alive }) {
  crumbs([{ label: "Monitors" }]);
  mount(el, html`<div class="page-head"><div><h1>Monitors</h1></div></div><div class="card">${skeletonRows(4, 5)}</div>`);
  const [monitors, robots] = await Promise.all([loadMonitors(true), loadRobots()]);
  if (!alive()) return;
  const busy = new Set();
  const names = Object.fromEntries(robots.map((r) => [r.id, r.name]));

  function draw() {
    mount(el, html`<div class="page-head"><div><h1>Monitors</h1><p class="sub">A monitor re-runs a robot on a schedule, compares rows with the last run, and alerts you on changes.</p></div>
      <div class="actions"><button class="btn primary" data-new ${raw(robots.length ? "" : "disabled")}>${ico("plus", 16)} New monitor</button></div></div>
      ${!monitors.length ? html`<div class="card">${emptyState({ art: "monitors", title: "No monitors yet", text: robots.length ? "Watch a page for price changes, new listings or removed items. Webscout shows exactly which rows were added, removed or changed." : "Create a robot first, then monitor it for changes.",
        actions: robots.length ? html`<button class="btn primary" data-new>${ico("plus", 16)} Create a monitor</button>` : html`<a class="btn primary" href="#/new">${ico("plus", 16)} New robot</a>` })}</div>`
      : html`<div class="card"><div class="table-wrap"><table class="t" aria-label="Monitors"><thead><tr><th scope="col">Monitor</th><th scope="col">Schedule</th><th scope="col">Last check</th><th scope="col">Status</th><th scope="col">Next check</th><th scope="col">Enabled</th><th scope="col" class="actions-col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${
        monitors.map((m) => html`<tr class="link" data-open="${m.id}" tabindex="0"><td><div class="primary-cell"><b>${m.name || m.id}</b><small>${names[m.robot_id] || m.robot_id}</small></div></td>
          <td>${humanInterval(m.interval_seconds)}</td><td>${m.last_run_at ? html`<div class="primary-cell"><b style="font-weight:500">${localTime(m.last_run_at)}</b><small style="font-family:var(--font)">${timeEl(m.last_run_at)}</small></div>` : html`<span class="muted">Not checked yet</span>`}</td>
          <td>${busy.has(m.id) ? statusBadge("running") : statusBadge(m.last_status || "never")}${m.has_baseline ? "" : html` <span class="chip" title="The first check saves a baseline and alerts nothing">no baseline</span>`}</td>
          <td class="muted">${m.enabled ? nextIn(m.next_run_at) : "paused"}</td>
          <td><label class="switch" title="${m.enabled ? "Pause" : "Resume"} ${m.id}"><input type="checkbox" role="switch" data-toggle="${m.id}" ${raw(m.enabled ? "checked" : "")} aria-label="${m.enabled ? "Pause" : "Resume"} monitor ${m.id}"><i></i></label></td>
          <td class="actions-col"><div class="row"><button class="btn sm" data-check="${m.id}" ${raw(busy.has(m.id) ? "disabled" : "")}>${busy.has(m.id) ? raw('<span class="spinner"></span>') : ico("refresh-cw", 13)} Check now</button><span class="muted" aria-hidden="true">${ico("chevron-right", 16)}</span></div></td></tr>`)}</tbody></table></div></div>`}`);
  }
  draw();
  const created = (m) => { invalidate(); go(`/monitors/${encodeURIComponent(m.id)}`); };
  on(el, "click", "[data-new]", () => createDialog({ robots, onDone: created }));
  on(el, "click", "[data-check]", async (e, b) => {
    e.stopPropagation(); const id = b.dataset.check; busy.add(id); draw();
    try { const r = await post(`/monitors/${encodeURIComponent(id)}/check`); const i = monitors.findIndex((m) => m.id === id); monitors[i] = await get(`/monitors/${encodeURIComponent(id)}`);
      toast({ type: r.status === "succeeded" ? "success" : "error", title: r.baseline ? "Baseline saved" : r.status === "succeeded" ? r.summary : "Check failed", message: r.error || (r.baseline ? "Future checks will compare against this snapshot." : "") });
    } catch (err) { toast({ type: "error", title: "Check failed", message: err.message }); }
    busy.delete(id); if (alive()) draw();
  });
  on(el, "change", "[data-toggle]", async (e, i) => {
    const id = i.dataset.toggle; try { const m = await patch(`/monitors/${encodeURIComponent(id)}`, { enabled: i.checked }); monitors[monitors.findIndex((x) => x.id === id)] = m; invalidate(); toast({ type: "info", title: i.checked ? "Monitor resumed" : "Monitor paused", message: id }); }
    catch (err) { i.checked = !i.checked; toast({ type: "error", title: "Could not update", message: err.message }); } draw();
  });
  const open = (t) => go(`/monitors/${encodeURIComponent(t.dataset.open)}`);
  on(el, "click", "[data-open]", (e, t) => { if (!e.target.closest("button, a, label, input")) open(t); });
  on(el, "keydown", "[data-open]", (e, t) => { if (e.key === "Enter" && e.target === t) open(t); });
}

/* ───────── diff rendering ───────── */
const LABEL_KEYS = ["title", "name", "product", "headline", "id"];
function labelOf(row) {
  for (const k of LABEL_KEYS) if (row[k]) return [String(row[k]), k];
  const [k, v] = Object.entries(row).find(([, v]) => typeof v === "string") || ["", ""]; return [String(v), k];
}
function restOf(row, skip) {
  return Object.entries(row).filter(([k, v]) => k !== skip && v !== null && v !== "" && !k.startsWith("_") && !(typeof v === "string" && /^https?:/.test(v))).slice(0, 4);
}
function rowLine(row, kind) {
  const [label, k] = labelOf(row);
  return html`<div class="diff-row ${kind}"><span class="sign" aria-hidden="true">${kind === "add" ? "+" : "−"}</span><div><span class="sr-only">${kind === "add" ? "Added:" : "Removed:"}</span><div class="lbl">${label}</div><div class="rest">${restOf(row, k).map(([a, b]) => html`<span>${a} ${b}</span>`)}</div></div></div>`;
}
function changeLine(c) {
  const key = (c.key || []).map(String).join(" / ");
  const slug = String(key).replace(/^https?:\/\/[^/]+/, "").replace(/\.html?$/, "").split("/").filter(Boolean).pop() || key;
  const lbl = c.row ? labelOf(c.row)[0] : slug;
  return html`<div class="diff-row chg"><span class="sign" aria-hidden="true">~</span><div><span class="sr-only">Changed:</span><div class="lbl" title="${key}">${lbl}</div>${c.fields.map((f) => html`<div class="chg-line"><span class="f">${f}</span><span class="old">${String(c.before[f] ?? "—")}</span><span class="arrow" aria-hidden="true">→</span><span class="sr-only">now</span><span class="new">${String(c.after[f] ?? "—")}</span></div>`)}</div></div>`;
}
const LIMIT = 8;
function datasetDiff(name, ch, expanded) {
  const take = (arr) => (expanded ? arr : arr.slice(0, LIMIT));
  const hidden = ch.added.length + ch.removed.length + ch.changed.length - take(ch.added).length - take(ch.removed).length - take(ch.changed).length;
  return html`<div class="diff-ds"><h4>${name}</h4>${take(ch.changed).map(changeLine)}${take(ch.added).map((r) => rowLine(r, "add"))}${take(ch.removed).map((r) => rowLine(r, "del"))}
    ${hidden > 0 ? html`<div class="diff-more"><button class="btn ghost sm" data-expand>Show ${hidden} more</button></div>` : ""}</div>`;
}
export function diffCard(c, expanded = false) {
  const counts = c.diff.counts || { added: 0, removed: 0, changed: 0 };
  return html`<article class="card diff-card" aria-label="Change detected ${fullTime(c.detected_at)}"><div class="diff-head"><time datetime="${c.detected_at}" title="${fullTime(c.detected_at)}">${localTime(c.detected_at)}</time>
    ${counts.added ? html`<span class="badge success plain">+${counts.added} added</span>` : ""}${counts.removed ? html`<span class="badge danger plain">−${counts.removed} removed</span>` : ""}${counts.changed ? html`<span class="badge warning plain">~${counts.changed} changed</span>` : ""}
    <span class="grow" style="flex:1"></span><span class="muted mono" style="font-size:12px">${c.run_id}</span></div>
    ${Object.entries(c.diff.datasets || {}).map(([n, ch]) => datasetDiff(n, ch, expanded))}</article>`;
}

export async function renderMonitor({ el, params: [id], crumbs, go, invalidate, loadRobots, alive }) {
  crumbs([{ label: "Monitors", href: "#/monitors" }, { label: id }]);
  mount(el, html`<div class="page-head"><div class="skeleton" style="width:260px;height:30px"></div></div><div class="card">${skeletonRows(4, 3)}</div>`);
  const [m, changes, robots] = await Promise.all([get(`/monitors/${encodeURIComponent(id)}`), get(`/monitors/${encodeURIComponent(id)}/changes?limit=20`), loadRobots()]);
  if (!alive()) return;
  const robot = robots.find((r) => r.id === m.robot_id);
  crumbs([{ label: "Monitors", href: "#/monitors" }, { label: m.name || m.id }]);
  const cfg = m.config || {};
  const ui = { busy: false, expanded: new Set() };
  function draw() {
    mount(el, html`<div class="page-head"><div><div class="title-row"><h1>${m.name || m.id}</h1>${m.enabled ? statusBadge(ui.busy ? "running" : m.last_status || "never") : html`<span class="badge plain">Paused</span>`}</div>
      <p class="sub">${humanInterval(m.interval_seconds)} · watching <a href="#/robots/${encodeURIComponent(m.robot_id)}">${robot?.name || m.robot_id}</a></p></div>
      <div class="actions"><button class="btn ghost icon-only danger" data-delete aria-label="Delete monitor" title="Delete monitor">${ico("trash-2", 16)}</button>
        <label class="check" style="margin-right:4px"><span class="switch"><input type="checkbox" role="switch" data-toggle ${raw(m.enabled ? "checked" : "")}><i></i></span> Enabled</label>
        <button class="btn primary" data-check ${raw(ui.busy ? "disabled" : "")}>${ui.busy ? raw('<span class="spinner"></span> Checking…') : html`${ico("refresh-cw", 16)} Check now`}</button></div></div>
      <div class="grid-2" style="grid-template-columns:minmax(0,2fr) minmax(0,1fr)">
        <section aria-labelledby="ch-h"><div class="row" style="justify-content:space-between;margin-bottom:12px"><h2 id="ch-h" style="font-size:16px">Changes</h2>
          <div class="legend"><span><i style="background:var(--success-bar)"></i>Added</span><span><i style="background:var(--danger-bar)"></i>Removed</span><span><i style="background:var(--warning-bar)"></i>Changed</span></div></div>
          ${changes.length ? changes.map((c) => diffCard(c, ui.expanded.has(c.id))) : html`<div class="card">${emptyState({ art: "monitors", title: m.has_baseline ? "No changes detected" : "Waiting for a baseline", text: m.has_baseline ? "Every check so far matched the last one. When rows are added, removed or edited, you'll see exactly what changed here." : "Run “Check now” to save a baseline. After that, each check is compared against it.",
            actions: html`<button class="btn primary" data-check>${ico("refresh-cw", 16)} Check now</button>` })}</div>`}</section>
        <aside class="card" aria-label="Monitor details"><div class="card-head"><h2>Details</h2></div><div class="card-body"><dl class="kv" style="grid-template-columns:110px minmax(0,1fr)">
          <dt>Schedule</dt><dd>${humanInterval(m.interval_seconds)}</dd>
          <dt>Last check</dt><dd>${m.last_run_at ? html`${localTime(m.last_run_at)} <span class="muted">(${timeEl(m.last_run_at)})</span>` : html`<span class="muted">Not yet</span>`}</dd>
          <dt>Next check</dt><dd>${m.enabled ? nextIn(m.next_run_at) : "Paused"}</dd>
          <dt>Rows identified by</dt><dd>${(cfg.key_fields || []).length ? html`<div class="chips">${cfg.key_fields.map((k) => html`<span class="chip mono">${k}</span>`)}</div>` : html`<span class="muted">Whole row</span>`}</dd>
          <dt>Notify</dt><dd>${{ changes: "On changes", always: "After every check", never: "Never" }[cfg.notify_on] || "On changes"}</dd>
          <dt>Webhook</dt><dd>${cfg.webhook_url ? html`<code class="sel" style="word-break:break-all">${cfg.webhook_url}</code>` : html`<span class="muted">None</span>`}</dd>
          <dt>Email</dt><dd>${(cfg.email_to || []).length ? cfg.email_to.join(", ") : html`<span class="muted">None</span>`}</dd>
          ${m.last_error ? html`<dt>Last error</dt><dd class="bad-text">${m.last_error}</dd>` : ""}</dl></div></aside></div>`);
  }
  draw();
  on(el, "click", "[data-check]", async () => {
    ui.busy = true; draw();
    try {
      const r = await post(`/monitors/${encodeURIComponent(id)}/check`); Object.assign(m, await get(`/monitors/${encodeURIComponent(id)}`)); changes.splice(0, changes.length, ...(await get(`/monitors/${encodeURIComponent(id)}/changes?limit=20`)));
      const alerts = (r.alerts || []).filter((a) => a.ok).length;
      toast({ type: r.status === "succeeded" ? "success" : "error", title: r.baseline ? "Baseline saved" : r.status === "succeeded" ? r.summary : "Check failed", message: r.error || (alerts ? `${alerts} alert${alerts > 1 ? "s" : ""} sent` : "") });
    } catch (err) { toast({ type: "error", title: "Check failed", message: err.message }); }
    ui.busy = false; if (alive()) draw();
  });
  on(el, "change", "[data-toggle]", async (e, i) => { try { Object.assign(m, await patch(`/monitors/${encodeURIComponent(id)}`, { enabled: i.checked })); invalidate(); } catch (err) { toast({ type: "error", title: "Could not update", message: err.message }); } draw(); });
  on(el, "click", "[data-expand]", (e, b) => { const card = b.closest("article"); const idx = $$("article.diff-card", el).indexOf(card); ui.expanded.add(changes[idx].id); draw(); });
  on(el, "click", "[data-delete]", async () => {
    if (!await confirmDialog({ title: `Delete monitor “${m.name || id}”?`, message: "Its change history is deleted too. The robot and its runs are kept.", confirm: "Delete monitor", danger: true })) return;
    try { await del(`/monitors/${encodeURIComponent(id)}`); invalidate(); toast({ type: "success", title: "Monitor deleted" }); go("/monitors"); } catch (e) { toast({ type: "error", title: "Could not delete", message: e.message }); }
  });
}
