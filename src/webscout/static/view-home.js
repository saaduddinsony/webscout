// Overview: stats, 7-day activity, recent runs, monitors.
import { html, raw, mount, ico, on, get, post, toast, statusBadge, timeEl, duration, fmtNum, humanInterval, emptyState, errorState, skeletonRows, illus } from "./lib.js";

export const EXAMPLE_ROBOT = {
  id: "books-toscrape", name: "Books to Scrape catalogue",
  description: "Titles, prices and stock from books.toscrape.com (a sandbox site built for scraping practice).",
  allowed_domains: ["books.toscrape.com"], inputs: { start_url: "https://books.toscrape.com/catalogue/page-1.html" }, rate_limit_ms: 1000,
  steps: [{ action: "goto", url: "{{start_url}}" }, { action: "extract_list", name: "books", item_selector: "article.product_pod",
    fields: { title: { selector: "h3 a", attr: "title" }, url: { selector: "h3 a", attr: "href", type: "url" }, price: { selector: ".price_color" },
      price_value: { selector: ".price_color", type: "number" }, availability: { selector: ".availability" }, rating: { selector: "p.star-rating", attr: "class" } },
    paginate: { next_selector: "li.next > a", max_pages: 2 } }],
};

function lastDays(byDay, n = 7) {
  const out = [];
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(); d.setDate(d.getDate() - i);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; // local day, matching the server's tz_offset bucketing
    const rows = byDay.filter((r) => r.day === key);
    out.push({ key, label: new Intl.DateTimeFormat(undefined, { weekday: "short" }).format(d), ok: rows.filter((r) => r.status === "succeeded").reduce((a, r) => a + r.n, 0), bad: rows.filter((r) => r.status === "failed" || r.status === "blocked").reduce((a, r) => a + r.n, 0), today: i === 0 });
  }
  return out;
}

export async function renderHome({ el, crumbs, go, loadMonitors, loadRobots, invalidate, alive }) {
  crumbs([{ label: "Overview" }]);
  mount(el, html`<div class="page-head"><div><h1>Overview</h1><p class="sub">Your robots, runs and monitors at a glance.</p></div></div>
    <div class="stats" aria-busy="true">${[0, 1, 2, 3].map(() => html`<div class="stat"><div class="skeleton" style="width:90px;height:14px"></div><div class="skeleton" style="width:64px;height:32px"></div><div class="skeleton" style="width:120px;height:14px"></div></div>`)}</div>
    <div class="grid-2"><div class="card">${skeletonRows(5, 5)}</div><div class="card">${skeletonRows(4, 2)}</div></div>`);
  const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
  const [ov, monitors, robots] = await Promise.all([get("/overview?since=" + encodeURIComponent(midnight.toISOString()) + "&tz_offset=" + (-new Date().getTimezoneOffset())), loadMonitors(true), loadRobots(true)]);
  if (!alive()) return;
  const st = ov.stats;

  if (!robots.length) {
    mount(el, html`<div class="page-head"><div><h1>Welcome to Webscout</h1><p class="sub">Self-hosted web robots for AI agents. Point one at a page, get clean structured data.</p></div></div>
      <div class="card">${emptyState({ art: "robots", title: "Build your first robot",
        text: "Paste a page URL and Webscout detects the repeating list, names the fields and previews the rows. Or load a ready-made example to see it work in seconds.",
        actions: html`<a class="btn primary lg" href="#/new">${ico("plus", 16)} New robot</a><button class="btn lg" data-example>${ico("sparkles", 16)} Try the books.toscrape.com example</button>` })}</div>`);
    on(el, "click", "[data-example]", async (e, b) => {
      b.disabled = true;
      try { await post("/robots", EXAMPLE_ROBOT); invalidate(); toast({ type: "success", title: "Example robot added" }); go("/robots/books-toscrape?autorun=1"); }
      catch (err) { toast({ type: "error", title: "Could not add the example", message: err.message }); b.disabled = false; }
    });
    return;
  }

  const days = lastDays(ov.by_day);
  const max = Math.max(1, ...days.map((d) => d.ok + d.bad));
  const total7 = days.reduce((a, d) => a + d.ok + d.bad, 0);
  mount(el, html`
    <div class="page-head"><div><h1>Overview</h1><p class="sub">Your robots, runs and monitors at a glance.</p></div>
      <div class="actions"><a class="btn primary" href="#/new">${ico("plus", 16)} New robot</a></div></div>
    <section class="stats" aria-label="Summary">
      <div class="stat"><span class="stat-ico">${ico("bot", 16)}</span><div class="stat-label">Robots</div><div class="stat-value">${fmtNum(st.robots)}</div><div class="stat-note"><a href="#/robots">View all robots</a></div></div>
      <div class="stat"><span class="stat-ico">${ico("activity", 16)}</span><div class="stat-label">Runs today</div><div class="stat-value">${fmtNum(st.runs_today)}</div>
        <div class="stat-note">${st.runs_today ? html`<b class="ok-text">${fmtNum(st.runs_today - st.runs_today_failed)} succeeded</b>${st.runs_today_failed ? html` · <b class="bad-text">${fmtNum(st.runs_today_failed)} failed</b>` : ""}` : "No runs yet today"}</div></div>
      <div class="stat"><span class="stat-ico">${ico("database", 16)}</span><div class="stat-label">Rows extracted today</div><div class="stat-value">${fmtNum(st.rows_today)}</div><div class="stat-note">${st.runs_today ? "across today's runs" : "Run a robot to collect data"}</div></div>
      <div class="stat"><span class="stat-ico">${ico("radar", 16)}</span><div class="stat-label">Active monitors</div><div class="stat-value">${fmtNum(st.monitors_active)}</div>
        <div class="stat-note">${st.monitors_total ? `${fmtNum(st.monitors_total)} total` : html`<a href="#/monitors">Create a monitor</a>`}</div></div>
    </section>
    <div class="grid-2">
      <section class="card" aria-labelledby="rr-h"><div class="card-head"><div><h2 id="rr-h">Recent runs</h2></div><a class="btn ghost sm" href="#/runs">View all ${ico("arrow-right", 14)}</a></div>
        ${ov.recent_runs.length ? html`<div class="table-wrap"><table class="t" aria-labelledby="rr-h"><thead><tr><th scope="col">Robot</th><th scope="col">Status</th><th scope="col" class="right">Rows</th><th scope="col" class="right">Duration</th><th scope="col">Started</th></tr></thead><tbody>${
          ov.recent_runs.map((r) => html`<tr class="link" data-run="${r.robot_id}|${r.run_id}" tabindex="0"><td><div class="primary-cell"><b>${r.robot_name}</b><small>${r.run_id}</small></div></td><td>${statusBadge(r.status)}</td>
            <td class="right num">${fmtNum(r.rows)}</td><td class="right num">${duration(r.duration_ms)}</td><td>${timeEl(r.started_at)}</td></tr>`)}</tbody></table></div>`
          : emptyState({ art: "runs", title: "No runs yet", text: "Run a robot and its results show up here.", actions: html`<a class="btn primary" href="#/robots">Go to robots</a>` })}
      </section>
      <div class="stack">
        <section class="card" aria-labelledby="ch-h"><div class="card-head"><div><h2 id="ch-h">Runs, last 7 days</h2><div class="sub">${fmtNum(total7)} total</div></div>
          <div class="legend"><span><i style="background:var(--accent)"></i>OK</span><span><i style="background:var(--danger-bar)"></i>Failed</span></div></div>
          <div class="card-body"><div class="chart" role="img" aria-label="Runs per day: ${days.map((d) => `${d.label} ${d.ok + d.bad}`).join(", ")}">${days.map((d) => {
            const h = (n) => Math.max(n ? 6 : 0, Math.round((n / max) * 88));
            return html`<div class="col ${d.ok + d.bad ? "" : "zero"} ${d.today ? "today" : ""}"><div class="bars">${d.ok ? html`<div class="bar-ok" style="height:${h(d.ok)}px" title="${d.ok} succeeded"></div>` : ""}${d.bad ? html`<div class="bar-bad" style="height:${h(d.bad)}px" title="${d.bad} failed"></div>` : ""}</div><span class="lab">${d.label}</span></div>`; })}</div></div></section>
        <section class="card" aria-labelledby="mo-h"><div class="card-head"><h2 id="mo-h">Monitors</h2><a class="btn ghost sm" href="#/monitors">Manage ${ico("arrow-right", 14)}</a></div>
          ${monitors.length ? monitors.slice(0, 4).map((m) => html`<a class="list-item" href="#/monitors/${encodeURIComponent(m.id)}" style="color:inherit;text-decoration:none"><div class="grow"><b>${m.name || m.id}</b><small>${humanInterval(m.interval_seconds)} · ${m.robot_id}</small></div>${m.enabled ? statusBadge(m.last_status || "never") : html`<span class="badge plain">Paused</span>`}</a>`)
            : html`<div class="card-body muted">No monitors yet. A monitor re-runs a robot on a schedule and alerts you when rows change. <a href="#/monitors">Create one</a>.</div>`}</section>
      </div>
    </div>`);
  const open = (el_) => { const [rid, run] = el_.dataset.run.split("|"); go(`/robots/${encodeURIComponent(rid)}?run=${run}`); };
  on(el, "click", "[data-run]", (e, row) => { if (!e.target.closest("a")) open(row); });
  on(el, "keydown", "[data-run]", (e, row) => { if (e.key === "Enter") open(row); });
}
