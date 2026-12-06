// App shell: sidebar, top bar, hash router, theme, command palette, auth gate.
import { html, raw, mount, ico, esc, $, $$, on, store, get, post, toast, ApiError, errorState, illus } from "./lib.js";
import { renderHome } from "./view-home.js";
import { renderRobots, renderRobot } from "./view-robots.js";
import { renderNew } from "./view-new.js";
import { renderMonitors, renderMonitor } from "./view-monitors.js";
import { renderRuns, renderBulk, renderWorkflows, renderSettings } from "./view-ops.js";

const NAV = [
  { label: null, items: [["overview", "Overview", "layout-dashboard"], ["robots", "Robots", "bot"], ["runs", "Runs", "activity"], ["monitors", "Monitors", "radar"]] },
  { label: "Automate", items: [["bulk", "Bulk runs", "layers"], ["workflows", "Workflows", "workflow"]] },
];
const ROUTES = [
  [/^\/overview$/, renderHome, "overview"], [/^\/robots$/, renderRobots, "robots"], [/^\/robots\/([^/]+)$/, renderRobot, "robots"],
  [/^\/new$/, renderNew, "robots"], [/^\/runs$/, renderRuns, "runs"], [/^\/monitors$/, renderMonitors, "monitors"],
  [/^\/monitors\/([^/]+)$/, renderMonitor, "monitors"], [/^\/bulk$/, renderBulk, "bulk"], [/^\/workflows$/, renderWorkflows, "workflows"],
  [/^\/settings$/, renderSettings, "settings"],
];

const cache = { status: null, robots: null, monitors: null, workflows: null };
export const ctx = {
  cache, status: () => cache.status,
  async loadStatus(force = false) { if (force || !cache.status) cache.status = await get("/status"); return cache.status; },
  async loadRobots(force = false) { if (force || !cache.robots) cache.robots = await get("/robots"); return cache.robots; },
  async loadMonitors(force = false) { if (force || !cache.monitors) cache.monitors = await get("/monitors"); return cache.monitors; },
  async loadWorkflows(force = false) { if (force || !cache.workflows) cache.workflows = await get("/workflows"); return cache.workflows; },
  invalidate() { cache.robots = cache.monitors = cache.workflows = null; refreshCounts(); },
  go(path) { location.hash = "#" + path; },
  crumbs(list) { setCrumbs(list); },
  refreshShell() { drawPills(); refreshCounts(); },
  applyTheme: (p) => applyTheme(p), themePref: () => themePref(),
};

/* ───────── theme ───────── */
function applyTheme(pref) {
  store.set("theme", pref);
  const dark = pref === "dark" || (pref === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  const b = $("#theme-btn");
  if (b) { b.innerHTML = ico(dark ? "sun" : "moon", 16).s; b.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode"); b.title = b.getAttribute("aria-label"); }
}
export function themePref() { return store.get("theme", "system"); }
export { applyTheme };
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => { if (themePref() === "system") applyTheme("system"); });

/* ───────── shell ───────── */
function shell() {
  mount($("#root"), html`
  <div class="app ${store.get("collapsed") === "1" ? "collapsed" : ""}" id="app">
    <aside class="sidebar" id="sidebar" aria-label="Sidebar">
      <a class="brand" href="#/overview" aria-label="Webscout home"><span class="brand-mark">${ico("table-2", 16)}</span><span class="brand-name">Webscout</span></a>
      <nav aria-label="Main">${NAV.map((g) => html`<div class="nav-group">${g.label ? html`<div class="nav-label">${g.label}</div>` : ""}${
        g.items.map(([id, label, ic]) => html`<a class="nav-link" href="#/${id}" data-nav="${id}" title="${label}">${ico(ic, 18)}<span>${label}</span>${id === "robots" || id === "monitors" ? html`<span class="count" data-count="${id}"></span>` : ""}</a>`)}</div>`)}</nav>
      <div class="sidebar-foot">
        <a class="nav-link" href="#/settings" data-nav="settings" title="Settings">${ico("settings", 18)}<span>Settings</span></a>
        <button class="nav-link" id="collapse-btn" aria-label="Collapse sidebar" title="Collapse sidebar">${ico("panel-left", 18)}<span>Collapse</span></button>
        <div class="ver" id="ver"></div>
      </div>
    </aside>
    <div class="backdrop" id="backdrop"></div>
    <div class="main">
      <header class="topbar">
        <button class="btn ghost icon-only" id="menu-btn" aria-label="Open navigation" style="display:none">${ico("menu", 18)}</button>
        <nav class="crumbs" id="crumbs" aria-label="Breadcrumb"></nav>
        <span class="top-spacer"></span>
        <button class="search-trigger" id="search-btn" aria-label="Search robots, monitors and pages" aria-keyshortcuts="Control+K Meta+K /">${ico("search", 16)}<span>Search…</span><kbd class="kbd">⌘K</kbd></button>
        <div class="pills" id="pills"></div>
        <button class="btn ghost icon-only" id="theme-btn" aria-label="Toggle theme"></button>
      </header>
      <main class="content" id="view" tabindex="-1" aria-live="polite"></main>
    </div>
  </div>`);
  const mq = matchMedia("(max-width: 900px)");
  const menu = $("#menu-btn"); const syncMenu = () => { menu.style.display = mq.matches ? "" : "none"; }; syncMenu(); mq.addEventListener?.("change", syncMenu);
  menu.onclick = () => { $("#app").classList.add("nav-open"); $("#sidebar a, #sidebar button")?.focus(); };
  $("#backdrop").onclick = () => $("#app").classList.remove("nav-open");
  $("#collapse-btn").onclick = () => { const a = $("#app"); a.classList.toggle("collapsed"); store.set("collapsed", a.classList.contains("collapsed") ? "1" : "0"); };
  $("#theme-btn").onclick = () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
  $("#search-btn").onclick = openPalette;
  applyTheme(themePref());
  if (/Mac|iPhone|iPad/.test(navigator.platform)) $(".kbd", $("#search-btn")).textContent = "⌘K"; else $(".kbd", $("#search-btn")).textContent = "Ctrl K";
}

function setCrumbs(list) {
  $("#crumbs").innerHTML = list.map((c, i) => {
    const last = i === list.length - 1;
    return (i ? '<span class="sep" aria-hidden="true">/</span>' : "") + (last || !c.href ? `<span class="here" ${last ? 'aria-current="page"' : ""}>${esc(c.label)}</span>` : `<a href="${esc(c.href)}">${esc(c.label)}</a>`);
  }).join("");
}

async function drawPills() {
  const el = $("#pills"); if (!el) return;
  try {
    const s = await ctx.loadStatus();
    $("#ver").textContent = "v" + s.version;
    mount(el, html`<a class="pill-status ${s.scheduler ? "on" : ""}" href="#/settings" title="${s.scheduler ? "Monitors run on a schedule" : "Scheduler is off. Start `webscout serve` without --no-scheduler"}"><span class="dot"></span>Scheduler ${s.scheduler ? "on" : "off"}</a>
      <a class="pill-status ${s.llm ? "on" : ""}" href="#/settings" title="${s.llm ? "LLM helpers: " + (s.llm_model || "") : "LLM helpers are off"}"><span class="dot"></span>LLM ${s.llm ? "on" : "off"}</a>`);
  } catch { mount(el, html`<span class="pill-status"><span class="dot" style="background:var(--danger-bar)"></span>Offline</span>`); }
}
async function refreshCounts() {
  try {
    const [r, m] = await Promise.all([ctx.loadRobots(), ctx.loadMonitors()]);
    const set = (k, n) => { const e = $(`[data-count="${k}"]`); if (e) e.textContent = n || ""; };
    set("robots", r.length); set("monitors", m.length);
  } catch { /* shown elsewhere */ }
}

/* ───────── router ───────── */
let token = 0;
async function route() {
  const raw_ = location.hash.replace(/^#/, "") || "/overview";
  const [path, qs] = raw_.split("?");
  const query = Object.fromEntries(new URLSearchParams(qs || ""));
  const old = $("#view");
  const view = old.cloneNode(false); // fresh element per route: drops the previous view's delegated listeners
  old.replaceWith(view);
  const my = ++token;
  for (const [re, fn, nav] of ROUTES) {
    const m = path.match(re);
    if (!m) continue;
    $$("[data-nav]").forEach((a) => (a.dataset.nav === nav ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
    $("#app").classList.remove("nav-open");
    try {
      await fn({ el: view, params: m.slice(1).map(decodeURIComponent), query, ...ctx, alive: () => my === token });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return showAuth();
      if (my === token) { setCrumbs([{ label: "Error" }]); mount(view, errorState(e)); on(view, "click", "[data-retry]", () => route()); }
    }
    if (my === token) window.scrollTo({ top: 0 });
    return;
  }
  location.replace("#/overview");
}

function showAuth() {
  setCrumbs([{ label: "Connect" }]);
  mount($("#view"), html`<div class="card auth-card"><div class="brand-mark">${ico("key-round", 22)}</div><h1 style="font-size:20px">Connect to Webscout</h1>
    <p class="muted" style="margin-top:8px">This server needs an API token. It is the value of <code>WEBSCOUT_API_TOKEN</code>. It's kept in this browser only.</p>
    <form id="auth-form"><div class="field"><label for="tok">API token</label><input class="input" id="tok" type="password" autocomplete="current-password" required></div>
    <button class="btn primary lg" type="submit">Connect</button></form></div>`);
  $("#auth-form").onsubmit = async (e) => {
    e.preventDefault(); store.set("token", $("#tok").value.trim());
    try { await get("/robots"); cache.status = null; ctx.refreshShell(); toast({ type: "success", title: "Connected" }); route(); }
    catch (err) { toast({ type: "error", title: err.status === 401 ? "That token was not accepted" : "Could not connect", message: err.message }); }
  };
  $("#tok").focus();
}
window.addEventListener("auth-required", () => { if (!$("#auth-form")) showAuth(); });

/* ───────── command palette ───────── */
async function openPalette() {
  if ($("#palette")) return;
  const d = document.createElement("dialog"); d.id = "palette"; d.className = "palette"; d.setAttribute("aria-label", "Search");
  d.innerHTML = `<div class="p-input">${ico("search", 18).s}<input type="text" role="combobox" aria-expanded="true" aria-controls="p-list" aria-autocomplete="list" placeholder="Search robots, monitors, workflows, pages…" aria-label="Search" autocomplete="off"><kbd class="kbd">Esc</kbd></div>
    <div class="p-list" id="p-list" role="listbox"></div><div class="p-foot"><span>↑↓ to move</span><span>↵ to open</span><span>Esc to close</span></div>`;
  document.body.appendChild(d); d.showModal();
  d.addEventListener("close", () => d.remove()); d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
  const input = $("input", d), list = $("#p-list", d);
  const [robots, monitors, workflows] = await Promise.all([ctx.loadRobots().catch(() => []), ctx.loadMonitors().catch(() => []), ctx.loadWorkflows().catch(() => [])]);
  const items = [
    ...[["overview", "Overview", "layout-dashboard"], ["robots", "Robots", "bot"], ["runs", "Runs", "activity"], ["monitors", "Monitors", "radar"], ["bulk", "Bulk runs", "layers"], ["workflows", "Workflows", "workflow"], ["settings", "Settings", "settings"]]
      .map(([id, label, ic]) => ({ g: "Pages", label, ic, to: "/" + id })),
    { g: "Actions", label: "New robot", ic: "plus", to: "/new" },
    { g: "Actions", label: "Toggle light / dark theme", ic: "sun", fn: () => $("#theme-btn").click() },
    ...robots.map((r) => ({ g: "Robots", label: r.name, sub: r.id, ic: "bot", to: "/robots/" + encodeURIComponent(r.id) })),
    ...monitors.map((m) => ({ g: "Monitors", label: m.name || m.id, sub: m.id, ic: "radar", to: "/monitors/" + encodeURIComponent(m.id) })),
    ...workflows.map((w) => ({ g: "Workflows", label: w.name || w.id, sub: w.id, ic: "workflow", to: "/workflows" })),
  ];
  let sel = 0, shown = [];
  const draw = () => {
    const q = input.value.trim().toLowerCase();
    shown = items.filter((i) => !q || (i.label + " " + (i.sub || "")).toLowerCase().includes(q)).slice(0, 30);
    sel = Math.min(sel, Math.max(0, shown.length - 1));
    let lastG = "";
    list.innerHTML = shown.length ? shown.map((i, n) => {
      const head = i.g !== lastG ? `<div class="p-group" role="presentation">${esc(i.g)}</div>` : ""; lastG = i.g;
      return `${head}<button class="p-item" role="option" id="p-${n}" data-n="${n}" aria-selected="${n === sel}">${ico(i.ic, 16).s}<span>${esc(i.label)}</span>${i.sub ? `<small>${esc(i.sub)}</small>` : ""}</button>`;
    }).join("") : `<div class="p-empty">No results for “${esc(input.value)}”</div>`;
    input.setAttribute("aria-activedescendant", shown.length ? "p-" + sel : "");
    $(`#p-${sel}`, list)?.scrollIntoView({ block: "nearest" });
  };
  const go = (n) => { const i = shown[n]; if (!i) return; d.close(); i.fn ? i.fn() : ctx.go(i.to); };
  input.addEventListener("input", () => { sel = 0; draw(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(sel + 1, shown.length - 1); draw(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(sel - 1, 0); draw(); }
    else if (e.key === "Enter") { e.preventDefault(); go(sel); }
  });
  on(list, "click", "[data-n]", (e, el) => go(Number(el.dataset.n)));
  on(list, "mousemove", "[data-n]", (e, el) => { const n = Number(el.dataset.n); if (n !== sel) { sel = n; $$(".p-item", list).forEach((b) => b.setAttribute("aria-selected", String(Number(b.dataset.n) === n))); } });
  draw(); input.focus();
}
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
  if (((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") || (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey)) { e.preventDefault(); openPalette(); }
});

/* ───────── boot ───────── */
shell();
drawPills();
refreshCounts();
window.addEventListener("hashchange", route);
route();
