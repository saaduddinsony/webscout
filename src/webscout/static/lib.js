// Shared helpers: safe templating, API client, toasts, dialogs, formatting.
import { icon } from "./icons.js";

/* ───────── safe html templating: interpolated values are escaped unless wrapped by html`` ───────── */
class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Safe(String(s));
export function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function part(v) {
  if (v instanceof Safe) return v.s;
  if (Array.isArray(v)) return v.map(part).join("");
  if (v === null || v === undefined || v === false) return "";
  return esc(v);
}
export function html(strings, ...vals) {
  let out = strings[0];
  vals.forEach((v, i) => { out += part(v) + strings[i + 1]; });
  return new Safe(out);
}
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
export function mount(el, safe) { el.innerHTML = safe instanceof Safe ? safe.s : String(safe); return el; }
export { icon };
export const ico = (name, size = 16, cls = "") => raw(icon(name, size, cls));

/** Delegated events: on(root, "click", "[data-x]", (e, el) => ...). */
export function on(root, type, selector, handler) {
  root.addEventListener(type, (e) => {
    const el = e.target.closest(selector);
    if (el && root.contains(el)) handler(e, el);
  });
}

/* ───────── storage ───────── */
export const store = {
  get(k, d = null) { try { const v = localStorage.getItem("webscout_" + k); return v === null ? d : v; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("webscout_" + k, v); } catch { /* private mode */ } },
  del(k) { try { localStorage.removeItem("webscout_" + k); } catch { /* ignore */ } },
};

/* ───────── API ───────── */
export class ApiError extends Error { constructor(msg, status) { super(msg); this.status = status; } }
export async function api(path, opts = {}) {
  const token = store.get("token");
  const headers = { ...(opts.body ? { "Content-Type": "application/json" } : {}), ...(token ? { Authorization: "Bearer " + token } : {}) };
  let res;
  try { res = await fetch(path, { ...opts, headers: { ...headers, ...(opts.headers || {}) } }); }
  catch (e) { throw new ApiError("Cannot reach the Webscout API. Is `webscout serve` still running?", 0); }
  const text = await res.text();
  let body = text;
  try { body = text ? JSON.parse(text) : null; } catch { /* keep text */ }
  if (res.status === 401) { window.dispatchEvent(new CustomEvent("auth-required")); throw new ApiError("Authentication required", 401); }
  if (!res.ok) {
    let msg = typeof body === "string" ? body : body?.detail ?? JSON.stringify(body);
    if (Array.isArray(msg)) msg = msg.map((e) => `${(e.loc || []).join(".")}: ${e.msg}`).join("; ");
    throw new ApiError(String(msg), res.status);
  }
  return body;
}
export const get = (p) => api(p);
export const post = (p, b) => api(p, { method: "POST", body: JSON.stringify(b ?? {}) });
export const patch = (p, b) => api(p, { method: "PATCH", body: JSON.stringify(b ?? {}) });
export const del = (p) => api(p, { method: "DELETE" });

export async function download(path, filename) {
  const token = store.get("token");
  const res = await fetch(path, { headers: token ? { Authorization: "Bearer " + token } : {} });
  if (!res.ok) { toast({ type: "error", title: "Download failed", message: await res.text() }); return; }
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  toast({ type: "success", title: "Download started", message: filename });
}

/** Start a run and poll until it finishes. Resolves to the full run record. */
export async function runRobot(robotId, inputs = {}, { onTick, signal } = {}) {
  const started = await post(`/robots/${encodeURIComponent(robotId)}/runs`, { inputs, wait: false });
  const t0 = Date.now();
  for (;;) {
    await sleep(700);
    if (signal?.aborted) throw new Error("cancelled");
    const run = await get(`/runs/${started.run_id}`);
    onTick?.(Date.now() - t0, run);
    if (run.status !== "running") return run;
  }
}
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ───────── toasts ───────── */
export function toast({ type = "info", title, message = "", ms = 4500 }) {
  const host = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.setAttribute("role", type === "error" ? "alert" : "status");
  const ic = { success: "check", error: "x", info: "info" }[type];
  el.innerHTML = `<span class="t-icon">${icon(ic, 14)}</span><div class="t-body"><div class="t-title">${esc(title)}</div>${message ? `<div class="t-msg">${esc(message)}</div>` : ""}</div><button class="btn ghost icon-only sm" aria-label="Dismiss">${icon("x", 14)}</button>`;
  host.appendChild(el);
  const close = () => { el.classList.add("leaving"); setTimeout(() => el.remove(), 200); };
  el.querySelector("button").onclick = close;
  if (ms) setTimeout(close, ms);
  while (host.children.length > 4) host.firstChild.remove();
}

/* ───────── dialogs ───────── */
export function openDialog({ title, subtitle = "", body, actions = [], wide = false, onOpen }) {
  const d = document.createElement("dialog");
  if (wide) d.className = "wide";
  d.setAttribute("aria-labelledby", "dlg-title");
  d.innerHTML = `<div class="dlg-head"><div><h2 id="dlg-title">${esc(title)}</h2>${subtitle ? `<p>${esc(subtitle)}</p>` : ""}</div><button class="btn ghost icon-only sm" data-close aria-label="Close">${icon("x", 16)}</button></div>
    <form method="dialog" class="dlg-form" style="display:contents"><div class="dlg-body">${body instanceof Safe ? body.s : body}</div>
    <div class="dlg-foot"></div></form>`;
  const foot = d.querySelector(".dlg-foot");
  const api_ = { el: d, close: () => d.close() };
  actions.forEach((a) => {
    const b = document.createElement("button");
    b.type = a.submit ? "submit" : "button";
    b.className = "btn " + (a.kind || "");
    b.textContent = a.label;
    b.onclick = async (e) => {
      if (a.submit) e.preventDefault();
      if (a.onClick) {
        b.disabled = true;
        try { const keep = await a.onClick(d, api_); if (keep !== false) d.close(); }
        catch (err) { toast({ type: "error", title: "Something went wrong", message: err.message }); }
        finally { b.disabled = false; }
      } else d.close();
    };
    foot.appendChild(b);
  });
  d.querySelector("[data-close]").onclick = () => d.close();
  d.addEventListener("close", () => d.remove());
  d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
  document.body.appendChild(d);
  d.showModal();
  d.querySelector("input:not([type=hidden]), select, textarea")?.focus();
  onOpen?.(d, api_);
  return api_;
}
export function confirmDialog({ title, message, confirm = "Confirm", danger = false }) {
  return new Promise((resolve) => {
    let done = false;
    const dlg = openDialog({ title, body: html`<p class="muted">${message}</p>`,
      actions: [{ label: "Cancel", onClick: () => { done = true; resolve(false); } },
        { label: confirm, kind: danger ? "primary danger" : "primary", onClick: () => { done = true; resolve(true); } }] });
    dlg.el.addEventListener("close", () => { if (!done) resolve(false); });
  });
}

/* ───────── formatting ───────── */
const LOCALE = undefined; // user's own locale and time zone
export function parseTs(s) { if (!s) return null; const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + "Z"); return isNaN(d) ? null : d; }
export function localTime(s) {
  const d = parseTs(s); if (!d) return "—";
  return new Intl.DateTimeFormat(LOCALE, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }).format(d);
}
export function fullTime(s) {
  const d = parseTs(s); if (!d) return "";
  return new Intl.DateTimeFormat(LOCALE, { dateStyle: "full", timeStyle: "medium" }).format(d);
}
export function timeAgo(s) {
  const d = parseTs(s); if (!d) return "never";
  const sec = Math.round((d - Date.now()) / 1000);
  const rtf = new Intl.RelativeTimeFormat(LOCALE, { numeric: "auto" });
  const abs = Math.abs(sec);
  if (abs < 45) return sec > 0 ? "in a few seconds" : "just now";
  if (abs < 3600) return rtf.format(Math.round(sec / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(sec / 3600), "hour");
  if (abs < 86400 * 30) return rtf.format(Math.round(sec / 86400), "day");
  return localTime(s);
}
export function timeEl(s) { return html`<time datetime="${s || ""}" title="${fullTime(s)}">${timeAgo(s)}</time>`; }
export function duration(ms) {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`;
  return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}
export const fmtNum = (n) => new Intl.NumberFormat(LOCALE).format(n ?? 0);
export function humanInterval(sec) {
  const units = [[86400, "day"], [3600, "hour"], [60, "minute"]];
  for (const [n, name] of units) {
    if (sec % n === 0 && sec >= n) { const k = sec / n; return k === 1 ? `Every ${name}` : `Every ${k} ${name}s`; }
  }
  return `Every ${sec} seconds`;
}
export function nextIn(epoch) {
  if (!epoch) return "—";
  const sec = Math.round(epoch - Date.now() / 1000);
  if (sec <= 0) return "due now";
  if (sec < 90) return "in under a minute";
  if (sec < 3600) return `in ${Math.round(sec / 60)} min`;
  if (sec < 86400) return `in ${Math.round(sec / 3600)} h`;
  return `in ${Math.round(sec / 86400)} d`;
}
export const shortUrl = (u) => { try { const x = new URL(u); return x.host + (x.pathname === "/" ? "" : x.pathname) + x.search; } catch { return u; } };
export const isUrl = (v) => typeof v === "string" && /^https?:\/\/\S+$/.test(v);

export const STATUS = {
  succeeded: { label: "Succeeded", cls: "success" }, failed: { label: "Failed", cls: "danger" },
  blocked: { label: "Blocked", cls: "warning" }, running: { label: "Running", cls: "accent running" },
  partial: { label: "Partial", cls: "warning" }, never: { label: "Never run", cls: "" },
};
export function statusBadge(status) {
  const s = STATUS[status] || { label: status || "—", cls: "" };
  return html`<span class="badge ${s.cls}">${s.label}</span>`;
}

/* ───────── illustrations (inline, theme-aware) ───────── */
export function illus(kind) {
  const frame = `<rect x="12" y="20" width="136" height="92" rx="12" class="i-fill i-stroke" stroke-width="1.5"/><rect x="12" y="20" width="136" height="22" rx="12" class="i-fill2"/><rect x="12" y="32" width="136" height="10" class="i-fill2"/><circle cx="26" cy="31" r="3" class="i-line"/><circle cx="37" cy="31" r="3" class="i-line"/><circle cx="48" cy="31" r="3" class="i-line"/>`;
  const art = {
    robots: `${frame}<rect x="28" y="54" width="42" height="42" rx="10" class="i-acc-soft"/><rect x="38" y="68" width="22" height="14" rx="4" class="i-acc"/><circle cx="45" cy="75" r="2.2" fill="#fff"/><circle cx="53" cy="75" r="2.2" fill="#fff"/><rect x="82" y="58" width="52" height="6" rx="3" class="i-line"/><rect x="82" y="72" width="40" height="6" rx="3" class="i-line"/><rect x="82" y="86" width="46" height="6" rx="3" class="i-line"/>`,
    runs: `${frame}<circle cx="38" cy="62" r="5" class="i-acc"/><rect x="52" y="59" width="80" height="6" rx="3" class="i-line"/><circle cx="38" cy="82" r="5" class="i-acc-soft"/><rect x="52" y="79" width="60" height="6" rx="3" class="i-line"/><circle cx="38" cy="102" r="5" class="i-acc-soft"/><rect x="52" y="99" width="70" height="6" rx="3" class="i-line"/>`,
    data: `${frame}<rect x="24" y="52" width="112" height="14" rx="3" class="i-fill2"/><rect x="24" y="72" width="30" height="6" rx="3" class="i-line"/><rect x="64" y="72" width="40" height="6" rx="3" class="i-acc-soft"/><rect x="114" y="72" width="22" height="6" rx="3" class="i-line"/><rect x="24" y="86" width="36" height="6" rx="3" class="i-line"/><rect x="64" y="86" width="30" height="6" rx="3" class="i-acc-soft"/><rect x="114" y="86" width="22" height="6" rx="3" class="i-line"/><rect x="24" y="100" width="26" height="6" rx="3" class="i-line"/><rect x="64" y="100" width="44" height="6" rx="3" class="i-acc-soft"/>`,
    monitors: `${frame}<path d="M28 98 L52 80 L72 88 L96 62 L134 72" fill="none" class="i-acc-stroke" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><circle cx="96" cy="62" r="5" class="i-acc"/><circle cx="96" cy="62" r="10" class="i-acc-soft" opacity=".6"/>`,
    bulk: `<rect x="34" y="34" width="112" height="76" rx="12" class="i-fill2 i-stroke" stroke-width="1.5"/><rect x="22" y="26" width="112" height="76" rx="12" class="i-fill i-stroke" stroke-width="1.5"/><rect x="36" y="42" width="60" height="6" rx="3" class="i-line"/><rect x="36" y="56" width="84" height="6" rx="3" class="i-acc-soft"/><rect x="36" y="70" width="72" height="6" rx="3" class="i-line"/><rect x="36" y="84" width="48" height="6" rx="3" class="i-line"/>`,
    workflows: `<rect x="14" y="48" width="46" height="36" rx="10" class="i-fill i-stroke" stroke-width="1.5"/><rect x="100" y="48" width="46" height="36" rx="10" class="i-acc-soft i-acc-stroke" stroke-width="1.5"/><path d="M62 66 H98" class="i-acc-stroke" stroke-width="2.5" stroke-linecap="round" stroke-dasharray="1 7"/><path d="M92 60 L99 66 L92 72" fill="none" class="i-acc-stroke" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/><rect x="24" y="62" width="26" height="5" rx="2.5" class="i-line"/><rect x="24" y="72" width="18" height="5" rx="2.5" class="i-line"/><rect x="110" y="62" width="26" height="5" rx="2.5" class="i-acc"/><rect x="110" y="72" width="18" height="5" rx="2.5" class="i-acc" opacity=".5"/>`,
    error: `${frame}<circle cx="80" cy="76" r="18" class="i-acc-soft"/><path d="M80 66 V78" stroke="#e5484d" stroke-width="3.5" stroke-linecap="round"/><circle cx="80" cy="86" r="2.2" fill="#e5484d"/>`,
    search: `${frame}<circle cx="74" cy="74" r="16" class="i-acc-soft i-acc-stroke" stroke-width="3"/><path d="M86 86 L100 100" class="i-acc-stroke" stroke-width="4" stroke-linecap="round"/>`,
  }[kind] || "";
  return raw(`<svg class="illus" viewBox="0 0 160 130" fill="none" role="img" aria-hidden="true">${art}</svg>`);
}
export function emptyState({ art = "robots", title, text, actions = html`` }) {
  return html`<div class="empty">${illus(art)}<h3>${title}</h3><p>${text}</p><div class="actions">${actions}</div></div>`;
}
export function errorState(err, retryAttr = "data-retry") {
  const unreachable = err?.status === 0;
  return html`<div class="empty">${illus("error")}<h3>${unreachable ? "Can't reach Webscout" : "Something went wrong"}</h3>
    <p>${err?.message || String(err)}</p><div class="actions"><button class="btn" ${raw(retryAttr)}>${ico("refresh-cw")} Try again</button></div></div>`;
}
export const skeletonRows = (n = 5, cols = 5) => html`<div class="stack" style="padding:16px 20px;gap:14px" aria-busy="true" aria-label="Loading">${
  Array.from({ length: n }, () => html`<div class="row" style="gap:20px">${Array.from({ length: cols }, (_, i) => html`<div class="skeleton" style="height:16px;flex:${i === 0 ? 3 : 1}"></div>`)}</div>`)}</div>`;

export function copyText(text) {
  navigator.clipboard?.writeText(text).then(() => toast({ type: "success", title: "Copied to clipboard" }),
    () => toast({ type: "error", title: "Copy failed", message: "Select the text and copy it manually." }));
}

/** Close an element-attached popover on outside click or Escape. */
export function dismissOnOutside(pop, trigger, close) {
  const onDoc = (e) => { if (!pop.contains(e.target) && !trigger.contains(e.target)) { close(); cleanup(); } };
  const onKey = (e) => { if (e.key === "Escape") { close(); trigger.focus(); cleanup(); } };
  const cleanup = () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey); };
  setTimeout(() => { document.addEventListener("mousedown", onDoc); document.addEventListener("keydown", onKey); });
  return cleanup;
}
