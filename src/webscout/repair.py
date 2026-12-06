"""Diagnose broken selectors and (optionally) repair them.

diagnose: replays the robot's navigation under the normal policy and checks every extract selector on
the live page. No LLM needed.

repair: for each broken selector, collects candidates (the LLM's proposals when LLM helpers are on, plus
a deterministic candidate from the list detector for broken item selectors), verifies each candidate on
the live page, and returns a patched robot. The new selector is put first and the old ones are kept as
fallbacks. Nothing is saved unless apply=True.
"""

from __future__ import annotations

import copy
from typing import Any

from playwright.async_api import Page

from .config import Settings
from .llm import LLM
from .models import ExtractFieldsStep, ExtractListStep, FieldSpec, Robot, Selector
from .policy import RateLimiter, RobotsCache
from .recorder import SUGGEST_JS
from .runner import _candidates, _Run, inspect_robot

TRIM_JS = """(el) => { const c = el.cloneNode(true);
  c.querySelectorAll('script,style,svg,noscript,iframe').forEach(n => n.remove());
  return c.outerHTML.replace(/\\s+/g, ' ').slice(0, 6000); }"""
SAMPLE_ITEMS = 5


def _prepend(selector: Selector, new: str) -> list[str]:
    return [new] + [c for c in _candidates(selector) if c != new]


class _Inspector:
    def __init__(self, llm: LLM | None, examples: dict[str, Any] | None) -> None:
        self.llm = llm
        self.examples = examples or {}
        self.issues: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.fixes: list[dict[str, Any]] = []
        self.checked: list[dict[str, Any]] = []
        self.llm_errors: list[str] = []

    async def _candidates_for(self, issue: dict[str, Any], html: str, extra: list[str]) -> list[str]:
        cands: list[str] = []
        if self.llm is not None and self.llm.ready:
            try:
                cands += await self.llm.propose_selectors(issue, html)
            except Exception as e:  # LLM problems never break a diagnosis
                self.llm_errors.append(f"{type(e).__name__}: {e}")
        cands += [c for c in extra if c and c not in cands]
        return cands

    async def __call__(self, page: Page, idx: int, step: Any, run: _Run) -> None:
        repairing = self.llm is not None
        if isinstance(step, ExtractListStep):
            await self._list(page, idx, step, run, repairing)
        elif isinstance(step, ExtractFieldsStep):
            await self._fields(page, idx, step, run, repairing)

    async def _list(self, page: Page, idx: int, step: ExtractListStep, run: _Run, repairing: bool) -> None:
        item_sel: Selector = step.item_selector
        items = await run.first_present(page, item_sel)
        count = await items.count() if items is not None else 0
        self.checked.append({"step": idx, "kind": "item_selector", "selector": item_sel, "matches": count})
        if count == 0:
            issue = {"step": idx, "kind": "item_selector", "selector": item_sel, "matches": 0}
            self.issues.append(issue)
            if not repairing:
                return
            found = await page.evaluate(SUGGEST_JS)
            html = await page.locator("body").evaluate(TRIM_JS)
            cands = await self._candidates_for(issue, html, [found["item_selector"]] if found else [])
            for c in cands:
                try:
                    n = await page.locator(c).count()
                except Exception:
                    continue
                if n >= 2:
                    item_sel = _prepend(item_sel, c)
                    self.fixes.append({"step": idx, "kind": "item_selector", "old": step.item_selector, "new": c,
                                       "verified_matches": n})
                    items = page.locator(c)
                    count = n
                    break
            else:
                return
        first_items = [items.nth(i) for i in range(min(count, SAMPLE_ITEMS))]
        for fname, spec in step.fields.items():
            if spec.selector is None:
                continue
            present = 0
            for it in first_items:
                if await run.first_present(it, spec.selector) is not None:
                    present += 1
            self.checked.append({"step": idx, "kind": "field", "field": fname, "selector": spec.selector,
                                 "present_in": f"{present}/{len(first_items)}"})
            if present == 0:
                issue = {"step": idx, "kind": "field", "field": fname, "selector": spec.selector, "attr": spec.attr,
                         "example": self.examples.get(fname)}
                self.issues.append(issue)
                if repairing:
                    await self._repair_field(page, idx, fname, spec, first_items, run, issue)
            elif present < len(first_items):
                self.warnings.append({"step": idx, "field": fname, "message": f"only in {present}/{len(first_items)} sampled items"})
        if step.paginate:
            nxt = await run.first_present(page, step.paginate.next_selector)
            if nxt is None:
                self.warnings.append({"step": idx, "message": "next/load-more selector not found (fine if this is the last page)",
                                      "selector": step.paginate.next_selector})

    async def _repair_field(self, page: Page, idx: int, fname: str, spec: FieldSpec, first_items: list,
                            run: _Run, issue: dict[str, Any]) -> None:
        html = await first_items[0].evaluate(TRIM_JS)
        for c in await self._candidates_for(issue, html, []):
            try:
                hits = sum([1 for it in first_items if await it.locator(c).count() > 0])
            except Exception:
                continue
            if hits == 0:
                continue
            trial = spec.model_copy(update={"selector": c})
            sample = await run.read_field(first_items[0], trial, page.url, is_item=True)
            if sample in (None, "", []):
                continue
            self.fixes.append({"step": idx, "kind": "field", "field": fname, "old": spec.selector, "new": c,
                               "present_in": f"{hits}/{len(first_items)}", "sample_value": sample})
            return

    async def _fields(self, page: Page, idx: int, step: ExtractFieldsStep, run: _Run, repairing: bool) -> None:
        for fname, spec in step.fields.items():
            loc = await run.first_present(page, spec.selector) if spec.selector is not None else None
            self.checked.append({"step": idx, "kind": "page_field", "field": fname, "selector": spec.selector,
                                 "found": loc is not None})
            if loc is not None:
                continue
            issue = {"step": idx, "kind": "page_field", "field": fname, "selector": spec.selector, "attr": spec.attr,
                     "example": self.examples.get(fname)}
            self.issues.append(issue)
            if not repairing:
                continue
            html = await page.locator("body").evaluate(TRIM_JS)
            for c in await self._candidates_for(issue, html, []):
                try:
                    if await page.locator(c).count() == 0:
                        continue
                except Exception:
                    continue
                sample = await run.read_field(page, spec.model_copy(update={"selector": c}), page.url, is_item=False)
                if sample in (None, "", []):
                    continue
                self.fixes.append({"step": idx, "kind": "page_field", "field": fname, "old": spec.selector, "new": c,
                                   "sample_value": sample})
                break


def _apply_fixes(definition: dict[str, Any], fixes: list[dict[str, Any]]) -> dict[str, Any]:
    patched = copy.deepcopy(definition)
    for f in fixes:
        step = patched["steps"][f["step"]]
        if f["kind"] == "item_selector":
            step["item_selector"] = _prepend(step["item_selector"], f["new"])
        else:
            spec = step["fields"][f["field"]]
            spec["selector"] = _prepend(spec["selector"], f["new"])
    Robot.model_validate(patched)
    return patched


async def diagnose(robot: Robot, settings: Settings, inputs: dict[str, str] | None = None,
                   robots_cache: RobotsCache | None = None, limiter: RateLimiter | None = None) -> dict[str, Any]:
    insp = _Inspector(None, None)
    res = await inspect_robot(robot, insp, inputs, settings, robots_cache, limiter)
    return {"robot_id": robot.id, "status": res["status"], "error": res["error"], "healthy": res["status"] == "succeeded" and not insp.issues,
            "issues": insp.issues, "warnings": insp.warnings, "checked": insp.checked}


async def repair(robot: Robot, settings: Settings, inputs: dict[str, str] | None = None,
                 examples: dict[str, Any] | None = None, llm: LLM | None = None,
                 robots_cache: RobotsCache | None = None, limiter: RateLimiter | None = None) -> dict[str, Any]:
    llm = llm or LLM(settings)
    insp = _Inspector(llm, examples)
    res = await inspect_robot(robot, insp, inputs, settings, robots_cache, limiter)
    definition = robot.model_dump(mode="json", exclude_none=True)
    patched = _apply_fixes(definition, insp.fixes) if insp.fixes else None
    unresolved = [i for i in insp.issues if not any(
        f["step"] == i["step"] and f["kind"] == i["kind"] and f.get("field") == i.get("field") for f in insp.fixes)]
    note = None
    if unresolved and not llm.ready:
        note = "LLM helpers are off, so only broken list selectors can be auto-repaired. Enable WEBSCOUT_LLM_* to repair fields."
    return {"robot_id": robot.id, "status": res["status"], "error": res["error"], "llm_used": llm.ready,
            "issues": insp.issues, "fixes": insp.fixes, "unresolved": unresolved, "warnings": insp.warnings,
            "llm_errors": insp.llm_errors, "patched_robot": patched, "note": note}
