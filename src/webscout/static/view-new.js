// New robot: URL -> Suggest -> review/rename fields with live preview -> Save.
import { html, raw, mount, ico, esc, $, $$, on, get, post, toast, errorState, emptyState, fmtNum, isUrl, shortUrl } from "./lib.js";

const KEY_RE = /^[a-z][a-z0-9_]*$/;
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 48) || "robot";

export async function renderNew({ el, crumbs, go, invalidate, loadStatus, query, alive }) {
  crumbs([{ label: "Robots", href: "#/robots" }, { label: "New robot" }]);
  const status = await loadStatus().catch(() => ({}));
  const st = { url: query.url || "", s: null, cols: [], loading: false, error: null, id: "", name: "", maxPages: 3, json: "" };

  function stepper(n) {
    const steps = ["Page URL", "Review fields", "Save"];
    return html`<ol class="stepper" aria-label="Progress" style="list-style:none;padding:0;margin:0 0 24px">${steps.map((t, i) => html`<li class="s ${i + 1 === n ? "active" : i + 1 < n ? "done" : ""}" ${raw(i + 1 === n ? 'aria-current="step"' : "")}><span class="n">${i + 1 < n ? ico("check", 12) : i + 1}</span>${t}</li>${i < 2 ? html`<li class="bar" aria-hidden="true"></li>` : ""}`)}</ol>`;
  }

  function draw() {
    const step = st.s ? 2 : 1;
    const head = html`<div class="page-head"><div><h1>New robot</h1><p class="sub">Paste a page that shows a list of things: products, jobs, listings. Webscout finds the repeating list and proposes the fields.</p></div></div>${stepper(step)}`;
    const form = html`<form class="card hero ${st.s ? "compact" : ""}" id="url-form" novalidate>
      <div class="field"><label for="url">Page URL</label>
        <div class="url-row"><div class="input-icon lg">${ico("globe", 18)}<input class="input lg" id="url" type="url" inputmode="url" placeholder="https://books.toscrape.com/catalogue/category/books/travel_2/index.html" value="${st.url}" autocomplete="off" required aria-describedby="url-hint"></div>
          <button class="btn primary lg" type="submit" ${raw(st.loading ? "disabled" : "")}>${st.loading ? raw('<span class="spinner"></span> Detecting…') : html`${ico("wand-sparkles", 18)} Suggest`}</button></div>
        <div class="hint" id="url-hint">Webscout loads the page in a headless browser, honouring robots.txt and your domain allow-list. Try <a href="#/new?url=https://books.toscrape.com/catalogue/category/books/mystery_3/index.html" data-sample>a books.toscrape.com category</a>.</div></div>
      ${status.llm ? html`<label class="check"><input type="checkbox" id="llm"> Ask the configured LLM for better field names</label>` : ""}
      ${st.error ? html`<div class="alert danger" role="alert">${ico("triangle-alert", 18)}<div><b>Couldn't build a draft.</b> ${st.error}</div></div>` : ""}</form>`;
    if (!st.s) {
      mount(el, html`${head}${form}${st.loading ? html`<div class="card" style="margin-top:20px;padding:24px"><div class="stack" aria-busy="true"><div class="skeleton" style="height:18px;width:40%"></div><div class="skeleton" style="height:120px"></div></div></div>` : ""}`);
      return;
    }
    const used = st.cols.filter((c) => !c.removed);
    const dup = (c) => used.filter((x) => x.key === c.key).length > 1;
    const invalid = (c) => !KEY_RE.test(c.key) || dup(c);
    const bad = used.some(invalid) || !used.length;
    const prev = st.s.preview || [];
    mount(el, html`${head}${form}
      <section class="card" style="margin-top:20px" aria-labelledby="rev-h">
        <div class="detect-strip"><span class="item" id="rev-h">${ico("circle-check", 16)} <b>${fmtNum(st.s.items_on_page)}</b> items detected on this page</span>
          <span class="item"><b>${used.length}</b> fields</span>
          <span class="item">${st.pag ? html`${ico("chevron-right", 14)} Pagination found: <code class="sel">${st.pag.next_selector}</code>` : "No pagination detected"}</span></div>
        <div class="table-wrap"><table class="t" aria-label="Detected fields preview"><thead><tr>${used.map((c) => html`<th scope="col" style="height:auto;padding:12px 16px;vertical-align:top"><div class="col-edit"><input value="${c.key}" data-key="${c.orig}" aria-label="Field name for ${c.orig}" aria-invalid="${invalid(c)}" spellcheck="false"><button class="btn ghost icon-only sm" data-remove="${c.orig}" aria-label="Remove field ${c.key}" title="Remove field">${ico("x", 14)}</button></div><div class="col-sel" title="${Array.isArray(c.spec.selector) ? c.spec.selector[0] : c.spec.selector}">${Array.isArray(c.spec.selector) ? c.spec.selector[0] : c.spec.selector}${c.spec.attr ? " @" + c.spec.attr : ""}</div></th>`)}</tr></thead>
          <tbody>${prev.map((r) => html`<tr>${used.map((c) => { const v = r[c.orig]; return html`<td>${v === null || v === undefined || v === "" ? html`<span class="muted">—</span>` : isUrl(v) ? html`<a class="cell-link" href="${v}" target="_blank" rel="noopener noreferrer">${shortUrl(v)}</a>` : String(v)}</td>`; })}</tr>`)}</tbody></table></div>
        ${st.cols.some((c) => c.removed) ? html`<div class="t-footer" style="justify-content:flex-start;gap:8px"><span>Removed:</span>${st.cols.filter((c) => c.removed).map((c) => html`<button class="chip" data-restore="${c.orig}" title="Restore ${c.orig}">${ico("rotate-ccw", 12)} ${c.orig}</button>`)}</div>` : ""}
        ${footer(bad, used.length, prev.length)}
        <div class="save-bar"><div class="field"><label for="rname">Robot name</label><input class="input" id="rname" value="${st.name}"></div>
          <div class="field"><label for="rid">Robot ID</label><input class="input" id="rid" value="${st.id}" spellcheck="false" aria-describedby="rid-h"><span class="hint" id="rid-h">Lowercase letters, numbers, dashes.</span></div>
          <div class="field" style="max-width:140px;flex:none"><label for="rpages">Max pages</label><input class="input" id="rpages" type="number" min="1" max="1000" value="${st.maxPages}" ${raw(st.pag ? "" : "disabled")}></div>
          <div class="row"><button class="btn" data-save ${raw(bad ? "disabled" : "")}>Save robot</button><button class="btn primary" data-save-run ${raw(bad ? "disabled" : "")}>${ico("play", 16)} Save &amp; run</button></div></div>
      </section>
      <details class="adv"><summary>Advanced: edit the robot JSON</summary><div class="stack" style="margin-top:12px"><textarea class="textarea" id="rjson" style="min-height:260px" spellcheck="false" aria-label="Robot JSON">${build() ? JSON.stringify(build(), null, 2) : ""}</textarea>
        <div><button class="btn" data-save-json>Save this JSON</button></div></div></details>`);
  }

  function footer(bad, nUsed, nPrev) {
    return bad
      ? html`<div class="t-footer" id="t-foot" style="justify-content:flex-start;color:var(--danger)" role="alert">${ico("triangle-alert", 14)} Field names must be unique, start with a letter and use only a–z, 0–9 and _.${nUsed ? "" : " Keep at least one field."}</div>`
      : html`<div class="t-footer" id="t-foot"><span>Showing the first ${nPrev} of ${fmtNum(st.s.items_on_page)} rows. Rename a field by editing its header; remove one with ✕.</span></div>`;
  }
  /** Re-validate in place while typing: never replaces the DOM, so focus and clicks are never lost. */
  function sync() {
    const used = st.cols.filter((c) => !c.removed);
    const invalid = (c) => !KEY_RE.test(c.key) || used.filter((x) => x.key === c.key).length > 1;
    const bad = used.some(invalid) || !used.length;
    $$("[data-key]", el).forEach((inp) => { const c = st.cols.find((x) => x.orig === inp.dataset.key); inp.setAttribute("aria-invalid", String(invalid(c))); });
    const foot = $("#t-foot", el); if (foot) foot.outerHTML = footer(bad, used.length, (st.s.preview || []).length).s;
    $$("[data-save], [data-save-run]", el).forEach((b) => { b.disabled = bad; });
    const j = $("#rjson", el); if (j) j.value = JSON.stringify(build(), null, 2);
  }

  function build() {
    if (!st.s?.robot) return null;
    const r = JSON.parse(JSON.stringify(st.s.robot));
    const ex = r.steps.find((s) => s.action === "extract_list");
    ex.fields = Object.fromEntries(st.cols.filter((c) => !c.removed).map((c) => [c.key, c.spec]));
    if (ex.paginate) ex.paginate.max_pages = Number(st.maxPages) || 1;
    r.id = st.id; r.name = st.name;
    return r;
  }

  async function suggest(url) {
    st.url = url; st.loading = true; st.error = null; st.s = null; draw();
    try {
      const s = await post("/suggest", { url, llm_names: !!$("#llm")?.checked });
      if (!alive()) return;
      if (!s.robot) { st.error = s.message || "No repeating list found on this page."; st.loading = false; draw(); return; }
      const ex = s.robot.steps.find((x) => x.action === "extract_list");
      st.s = s; st.pag = ex.paginate || null; st.maxPages = ex.paginate?.max_pages ?? 3;
      st.cols = Object.entries(ex.fields).map(([k, spec]) => ({ orig: k, key: k, spec, removed: false }));
      const host = new URL(url).hostname.replace(/^www\./, "");
      st.name = host + " list"; st.id = slug(host + "-" + (new URL(url).pathname.split("/").filter(Boolean).slice(-2, -1)[0] || "list"));
      st.loading = false; draw();
      window.scrollTo({ top: 0 });
    } catch (e) { st.loading = false; st.error = e.message; if (alive()) draw(); }
  }

  draw();
  on(el, "submit", "#url-form", (e) => {
    e.preventDefault(); const u = $("#url").value.trim();
    if (!/^https?:\/\/[^\s/]+\.[^\s]+/.test(u) && !/^https?:\/\/localhost|^https?:\/\/127\./.test(u)) { st.error = "Enter a full URL starting with http:// or https://"; st.url = u; draw(); $("#url").focus(); return; }
    suggest(u);
  });
  on(el, "click", "[data-sample]", (e, a) => { e.preventDefault(); $("#url").value = "https://books.toscrape.com/catalogue/category/books/mystery_3/index.html"; $("#url").focus(); });
  on(el, "input", "[data-key]", (e, inp) => { const c = st.cols.find((x) => x.orig === inp.dataset.key); c.key = inp.value.trim(); sync(); });
  on(el, "click", "[data-remove]", (e, b) => { st.cols.find((c) => c.orig === b.dataset.remove).removed = true; draw(); });
  on(el, "click", "[data-restore]", (e, b) => { st.cols.find((c) => c.orig === b.dataset.restore).removed = false; draw(); });
  on(el, "input", "#rname", (e, i) => { st.name = i.value; sync(); });
  on(el, "input", "#rid", (e, i) => { st.id = i.value.trim(); sync(); });
  on(el, "input", "#rpages", (e, i) => { st.maxPages = i.value; });
  async function save(run) {
    const r = build();
    if (!/^[a-z0-9][a-z0-9-_]*$/.test(r.id)) { toast({ type: "error", title: "Invalid robot ID", message: "Use lowercase letters, numbers, dashes and underscores." }); $("#rid").focus(); return; }
    try { const saved = await post("/robots", r); invalidate(); toast({ type: "success", title: "Robot saved", message: saved.name }); go(`/robots/${encodeURIComponent(saved.id)}${run ? "?autorun=1" : ""}`); }
    catch (err) { toast({ type: "error", title: "Could not save", message: err.message }); }
  }
  on(el, "click", "[data-save]", () => save(false));
  on(el, "click", "[data-save-run]", () => save(true));
  on(el, "click", "[data-save-json]", async () => {
    try { const saved = await post("/robots", JSON.parse($("#rjson").value)); invalidate(); toast({ type: "success", title: "Robot saved", message: saved.name }); go(`/robots/${encodeURIComponent(saved.id)}`); }
    catch (err) { toast({ type: "error", title: "Could not save JSON", message: err.message }); }
  });
  if (query.url) suggest(query.url);
}
