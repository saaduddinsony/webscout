"""Recorder (M2).

Two ways to build a robot without writing JSON by hand:

1. ``record`` - opens Playwright codegen (a headed browser, needs a display), lets you click
   through the site, then converts the generated script into robot JSON with ``codegen_to_robot``.
2. ``suggest`` - headless capture: loads one page, finds the main repeating list on it and
   proposes an ``extract_list`` step (fields + pagination) with a preview of the rows.
   No LLM is used; it is a deterministic DOM heuristic.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from .config import SECRET_ENV_PREFIX, Settings
from .models import ExtractListStep, Robot
from .policy import Policy
from .runner import _Run
from .storage import new_run_id

SECRET_HINTS = re.compile(r"pass(word|wd)?|secret|token|otp|pin\b|api[_-]?key", re.I)


class CodegenParseError(ValueError):
    pass


def slugify(text: str, fallback: str = "robot") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:56]
    return s or fallback


def _q(value: str) -> str:
    return json.dumps(value)


def _const(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    raise CodegenParseError(f"unsupported non-literal argument: {ast.unparse(node)}")


def _kw(call: ast.Call) -> dict[str, Any]:
    return {k.arg: _const(k.value) for k in call.keywords if k.arg}


def _selector_part(name: str, call: ast.Call | None) -> str:
    args = [_const(a) for a in call.args] if call else []
    kw = _kw(call) if call else {}
    flag = "s" if kw.get("exact") else "i"
    if name == "locator":
        return str(args[0])
    if name == "get_by_role":
        role = args[0]
        if "name" in kw:
            return f"internal:role={role}[name={_q(str(kw['name']))}{flag}]"
        return f"internal:role={role}"
    if name == "get_by_text":
        return f"internal:text={_q(str(args[0]))}{flag}"
    if name == "get_by_label":
        return f"internal:label={_q(str(args[0]))}{flag}"
    if name == "get_by_placeholder":
        return f"internal:attr=[placeholder={_q(str(args[0]))}{flag}]"
    if name == "get_by_alt_text":
        return f"internal:attr=[alt={_q(str(args[0]))}{flag}]"
    if name == "get_by_title":
        return f"internal:attr=[title={_q(str(args[0]))}{flag}]"
    if name == "get_by_test_id":
        return f"internal:testid=[data-testid={_q(str(args[0]))}s]"
    if name == "nth":
        return f"nth={int(args[0])}"
    if name == "first":
        return "nth=0"
    if name == "last":
        return "nth=-1"
    if name == "filter":
        if "has_text" in kw:
            return f"internal:has-text={_q(str(kw['has_text']))}i"
        raise CodegenParseError("only filter(has_text=...) is supported")
    raise CodegenParseError(f"unsupported locator method: {name}")


ACTIONS = {"click", "dblclick", "check", "uncheck", "fill", "press", "select_option", "goto"}


def _parse_chain(node: ast.AST) -> tuple[list[str], str, list[Any]] | None:
    """Return (selector_parts, action, action_args) for `page.<chain>.<action>(...)`."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    action = node.func.attr
    if action not in ACTIONS:
        return None
    action_args = [_const(a) for a in node.args]
    parts: list[str] = []
    cur: ast.AST = node.func.value
    while True:
        if isinstance(cur, ast.Name):
            break  # reached `page` / `page1`
        if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
            parts.append(_selector_part(cur.func.attr, cur))
            cur = cur.func.value
        elif isinstance(cur, ast.Attribute) and cur.attr in ("first", "last"):
            parts.append(_selector_part(cur.attr, None))
            cur = cur.value
        else:
            raise CodegenParseError(f"unsupported expression: {ast.unparse(cur)}")
    parts.reverse()
    return parts, action, action_args


def codegen_to_robot(script: str, robot_id: str | None = None, name: str | None = None) -> tuple[dict[str, Any], list[str]]:
    """Convert a Playwright codegen script (python or python-async target) to robot JSON.

    Returns (robot_definition, warnings).
    """
    tree = ast.parse(script)
    steps: list[dict[str, Any]] = []
    warnings: list[str] = []
    start_url: str | None = None
    secret_n = 0
    for node in ast.walk(tree):
        call = node.value if isinstance(node, ast.Await) else None
        if call is None and isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value  # sync codegen target
        if call is None:
            continue
        try:
            parsed = _parse_chain(call)
        except CodegenParseError as e:
            warnings.append(f"line {getattr(node, 'lineno', '?')}: skipped ({e})")
            continue
        if not parsed:
            continue
        parts, action, args = parsed
        selector = " >> ".join(parts)
        if action == "goto":
            url = str(args[0])
            if start_url is None:
                start_url = url
                steps.append({"action": "goto", "url": "{{start_url}}"})
            else:
                steps.append({"action": "goto", "url": url})
        elif action in ("click", "dblclick", "check", "uncheck"):
            steps.append({"action": "click", "selector": selector})
        elif action == "fill":
            value = str(args[0]) if args else ""
            if SECRET_HINTS.search(selector):
                secret_n += 1
                env = f"{SECRET_ENV_PREFIX}{'PASSWORD' if secret_n == 1 else f'VALUE_{secret_n}'}"
                steps.append({"action": "fill", "selector": selector, "value_env": env})
                warnings.append(f"recorded value for {selector!r} looked secret; replaced with env {env} (not saved)")
            else:
                steps.append({"action": "fill", "selector": selector, "value": value})
        elif action == "press":
            steps.append({"action": "press", "selector": selector, "key": str(args[0])})
        elif action == "select_option":
            steps.append({"action": "select", "selector": selector, "value": str(args[0])})
    if start_url is None:
        raise CodegenParseError("recording has no page.goto(); nothing to convert")
    host = urlparse(start_url).hostname or "site"
    definition = {
        "id": robot_id or slugify(f"{host}-recorded"),
        "name": name or f"Recorded robot for {host}",
        "description": "Recorded with `webscout record`. Add extract_list / extract_fields steps for the data you need.",
        "allowed_domains": [host],
        "inputs": {"start_url": start_url},
        "steps": steps,
    }
    Robot.model_validate(definition)
    return definition, warnings


def record(url: str, out: Path, robot_id: str | None = None) -> tuple[dict[str, Any], list[str]]:
    """Open Playwright codegen (headed) and convert the recording. Requires a display."""
    with tempfile.TemporaryDirectory() as tmp:
        script_path = Path(tmp) / "recording.py"
        cmd = [sys.executable, "-m", "playwright", "codegen", "--target", "python-async", "-o", str(script_path), url]
        proc = subprocess.run(cmd)
        if proc.returncode != 0 or not script_path.exists():
            raise RuntimeError(
                "Playwright codegen did not produce a recording. It needs a desktop display "
                "(run `webscout record` on a machine with a screen, or use `webscout suggest` headless)."
            )
        definition, warnings = codegen_to_robot(script_path.read_text(), robot_id=robot_id)
    out.write_text(json.dumps(definition, indent=2) + "\n")
    return definition, warnings


SUGGEST_JS = r"""
() => {
  const esc = s => CSS.escape(s);
  const goodClass = c => c && !/\d{3,}/.test(c) && c.length < 40;
  const sig = el => el.tagName.toLowerCase() + [...el.classList].filter(goodClass).sort().map(c => '.' + esc(c)).join('');
  const txt = el => (el.textContent || '').replace(/\s+/g, ' ').trim();
  const skip = new Set(['script','style','br','option','meta','link','svg','path','noscript','head','title','button','input','select','textarea']);
  const uniqueSel = el => {
    if (el.id && !/\d{3,}/.test(el.id)) return '#' + esc(el.id);
    let sel = sig(el);
    let cur = el;
    for (let i = 0; i < 4 && document.querySelectorAll(sel).length > 1 && cur.parentElement; i++) {
      cur = cur.parentElement;
      const p = (cur.id && !/\d{3,}/.test(cur.id)) ? '#' + esc(cur.id) : sig(cur);
      sel = p + ' > ' + sel;
      if (p.startsWith('#')) break;
    }
    return sel;
  };
  let best = null;
  for (const parent of document.querySelectorAll('body, body *')) {
    if (parent.children.length < 3 || skip.has(parent.tagName.toLowerCase())) continue;
    const groups = {};
    for (const ch of parent.children) {
      if (skip.has(ch.tagName.toLowerCase())) continue;
      (groups[sig(ch)] ||= []).push(ch);
    }
    for (const [s, els] of Object.entries(groups)) {
      if (els.length < 3) continue;
      const avg = els.reduce((a, e) => a + Math.min(txt(e).length, 300), 0) / els.length;
      if (avg < 5) continue;
      const sample = els[0];
      const rich = sample.querySelectorAll('a,img,h1,h2,h3,h4,h5,h6,p,span,strong,em,time').length;
      if (rich === 0 && avg < 20) continue;
      // Prefer product-like cards (image, heading, price) over a large thin nav/sidebar list.
      const hasImg = !!sample.querySelector('img');
      const hasHeading = !!sample.querySelector('h1,h2,h3,h4,h5,h6');
      const priceLike = els.slice(0, Math.min(5, els.length)).some(e => /[$£€¥₹]\s*\d|\d[.,]\d{2}\s*[$£€¥₹]/.test(txt(e)));
      const thin = !hasImg && rich <= 2;
      const inNav = !!(parent.closest && parent.closest('nav, aside, footer, [role="navigation"]'));
      let bonus = 1;
      if (hasImg) bonus *= 3;
      if (hasHeading) bonus *= 2;
      if (priceLike) bonus *= 3;
      if (inNav) bonus *= 0.15;
      if (thin) bonus *= 0.25;
      const score = Math.log(1 + els.length) * Math.log(2 + avg) * Math.log(2 + rich) * bonus;
      if (!best || score > best.score) best = { score, parent, sig: s, els };
    }
  }
  if (!best) return null;
  let itemSel = best.sig;
  const n = document.querySelectorAll(itemSel).length;
  if (!itemSel.includes('.') || n > best.els.length * 1.5 || n < best.els.length) {
    itemSel = uniqueSel(best.parent) + ' > ' + best.sig;
  }
  const item = best.els[0];
  const relSel = el => {
    const s = sig(el);
    if (item.querySelector(s) === el) return s;
    const path = [];
    let cur = el;
    while (cur && cur !== item) {
      const sib = [...cur.parentElement.children].filter(c => c.tagName === cur.tagName);
      path.unshift(cur.tagName.toLowerCase() + (sib.length > 1 ? `:nth-of-type(${sib.indexOf(cur) + 1})` : ''));
      cur = cur.parentElement;
    }
    return path.join(' > ');
  };
  const fields = {};
  const used = new Set();
  const add = (name, spec, el) => {
    if (el) used.add(el);
    let k = name, i = 2;
    while (fields[k]) k = name + '_' + (i++);
    fields[k] = spec;
  };
  const link = [...item.querySelectorAll('a[href]')].find(a => (a.getAttribute('title') || txt(a)).length > 1);
  if (link) {
    add('title', link.getAttribute('title') ? { selector: relSel(link), attr: 'title' } : { selector: relSel(link) }, link);
    add('url', { selector: relSel(link), attr: 'href', type: 'url' });
  } else {
    const h = item.querySelector('h1,h2,h3,h4,h5,h6');
    if (h) add('title', { selector: relSel(h) }, h);
  }
  const img = item.querySelector('img');
  if (img) add('image', { selector: relSel(img), attr: 'src', type: 'url' }, img);
  const leaves = [...item.querySelectorAll('*')].filter(e => e.children.length === 0 && txt(e).length > 0 && !used.has(e) && !skip.has(e.tagName.toLowerCase()));
  for (const el of leaves) {
    if (Object.keys(fields).length >= 8) break;
    if (link && link.contains(el)) continue;
    const t = txt(el);
    if (/^(add to (basket|cart|bag)|buy now|shop now)$/i.test(t)) continue;
    let name;
    if (/^[\s$£€¥₹]*\d[\d.,]*\s*[$£€¥₹]?$/.test(t) && /[$£€¥₹]|\d[.,]\d{2}$/.test(t)) name = 'price';
    else if (el.classList.length && goodClass(el.classList[0])) name = el.classList[0].toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
    else name = el.tagName.toLowerCase() === 'p' ? 'text' : el.tagName.toLowerCase();
    if (!name) name = 'field';
    add(name, { selector: relSel(el) }, el);
  }
  let next = null;
  for (const s of ['a[rel="next"]', 'li.next > a', '.next > a', 'a.next', '.pagination .next a', 'a[aria-label="Next"]', 'a[aria-label="Next page"]']) {
    if (document.querySelector(s)) { next = s; break; }
  }
  if (!next) {
    const a = [...document.querySelectorAll('a[href]')].find(a => /^(next|next page|›|»|>)$/i.test(txt(a)));
    if (a) next = `a:has-text(${JSON.stringify(txt(a))})`;
  }
  return { item_selector: itemSel, fields, next_selector: next, count: best.els.length };
}
"""


async def suggest(url: str, settings: Settings | None = None, preview_rows: int = 5) -> dict[str, Any]:
    """Load one page headless and propose a robot that extracts its main list."""
    settings = settings or Settings.from_env()
    host = (urlparse(url).hostname or "").lower()
    if not host:
        raise ValueError(f"not a valid URL: {url}")
    draft_policy = Policy(settings, [host])
    await draft_policy.check(url)
    placeholder = Robot.model_validate(
        {"id": "draft", "name": "draft", "allowed_domains": [host], "steps": [{"action": "goto", "url": url}]}
    )
    run = _Run(placeholder, {}, settings, draft_policy, new_run_id())
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=settings.headless)
        try:
            context = await browser.new_context(user_agent=settings.user_agent, locale="en-US")
            context.set_default_timeout(settings.step_timeout_ms)
            await context.route("**/*", run.on_route)
            page = await context.new_page()
            await run.goto(page, url)
            found = await page.evaluate(SUGGEST_JS)
            if not found:
                return {"robot": None, "preview": [], "message": "no repeating list found on this page"}
            step: dict[str, Any] = {
                "action": "extract_list",
                "name": "items",
                "item_selector": found["item_selector"],
                "fields": found["fields"],
            }
            if found.get("next_selector"):
                step["paginate"] = {"next_selector": found["next_selector"], "max_pages": 3}
            preview = await run.extract_items(page, ExtractListStep.model_validate(step))
        finally:
            await browser.close()
    definition = {
        "id": slugify(f"{host}-list"),
        "name": f"{host} list",
        "description": f"Suggested by `webscout suggest` from {url}. Review fields before saving.",
        "allowed_domains": [host],
        "inputs": {"start_url": url},
        "steps": [{"action": "goto", "url": "{{start_url}}"}, step],
    }
    Robot.model_validate(definition)
    return {
        "robot": definition,
        "items_on_page": len(preview),
        "preview": preview[:preview_rows],
        "message": "Draft robot. Check field names and selectors, then save it with create_robot.",
    }
