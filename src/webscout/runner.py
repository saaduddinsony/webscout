"""Deterministic robot runner built on Playwright. No LLM at run time."""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlparse

from playwright.async_api import Locator, Page, Route, Request, async_playwright
from playwright.async_api import TimeoutError as PWTimeout

from .config import Settings
from .models import (
    ClickStep,
    ExtractFieldsStep,
    ExtractListStep,
    FieldSpec,
    FillStep,
    GotoStep,
    PressStep,
    Robot,
    ScreenshotStep,
    ScrollStep,
    SelectStep,
    Selector,
    WaitStep,
)
from .policy import ChallengeDetected, Policy, PolicyError, RateLimiter, RobotsCache, host_matches
from .storage import new_run_id, now_iso

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")

CHALLENGE_JS = """
() => {
  const t = (document.title || '').toLowerCase();
  if (t.includes('just a moment') || t.includes('attention required') || t.includes('verify you are human'))
    return 'challenge page title: ' + document.title;
  const sel = ['.g-recaptcha', '.h-captcha', '.cf-turnstile', '#challenge-form', '#cf-challenge-running',
               'iframe[src*="recaptcha"]', 'iframe[src*="hcaptcha"]', 'iframe[src*="challenges.cloudflare.com"]'];
  for (const s of sel) { if (document.querySelector(s)) return 'challenge element: ' + s; }
  return null;
}
"""


class RunError(Exception):
    pass


def render(value: str, inputs: dict[str, str]) -> str:
    def sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in inputs:
            raise RunError(f"missing input '{key}'")
        return str(inputs[key])

    return PLACEHOLDER_RE.sub(sub, value)


def _candidates(selector: Selector) -> list[str]:
    return [selector] if isinstance(selector, str) else list(selector)


def _clean_text(s: str | None) -> str | None:
    if s is None:
        return None
    return re.sub(r"\s+", " ", s).strip()


def _to_number(s: str | None) -> float | int | None:
    if s is None:
        return None
    m = NUMBER_RE.search(s)
    if not m:
        return None
    raw = m.group(0).replace(",", "")
    num = float(raw)
    return int(num) if num.is_integer() and "." not in raw else num


class _Run:
    def __init__(self, robot: Robot, inputs: dict[str, str], settings: Settings, policy: Policy, run_id: str,
                 on_extract: Callable[[Page, int, Any, "_Run"], Awaitable[None]] | None = None):
        self.on_extract = on_extract
        self.robot = robot
        self.inputs = inputs
        self.settings = settings
        self.policy = policy
        self.run_id = run_id
        self.pages_visited = 0
        self.violations: list[str] = []
        self.log: list[dict[str, Any]] = []
        self.data: dict[str, Any] = {}
        self.t0 = time.monotonic()

    def note(self, step: int | None, action: str, info: str) -> None:
        self.log.append({"t_ms": int((time.monotonic() - self.t0) * 1000), "step": step, "action": action, "info": info})

    # navigation guard: every main-frame navigation goes through the policy
    async def on_route(self, route: Route, request: Request) -> None:
        try:
            is_main = request.is_navigation_request() and request.frame.parent_frame is None
        except Exception:
            is_main = False
        if is_main:
            if self.pages_visited >= self.settings.max_pages_per_run:
                self.violations.append(f"page limit reached ({self.settings.max_pages_per_run})")
                await route.abort("blockedbyclient")
                return
            try:
                await self.policy.before_navigation(request.url)
            except PolicyError as e:
                self.violations.append(str(e))
                await route.abort("blockedbyclient")
                return
            self.pages_visited += 1
        await route.continue_()

    def _raise_violations(self) -> None:
        if self.violations:
            raise PolicyError(self.violations[-1])

    async def after_navigation(self, page: Page) -> None:
        self._raise_violations()
        host = (urlparse(page.url).hostname or "").lower()
        if page.url not in ("about:blank", "") and not host_matches(host, self.policy.allowed_domains):
            raise PolicyError(f"redirected to {host}, which is not in allowed_domains")
        reason = await page.evaluate(CHALLENGE_JS)
        if reason:
            raise ChallengeDetected(f"{reason} at {page.url}. Webscout does not solve CAPTCHAs or bot challenges.")

    async def locate(self, scope: Page | Locator, selector: Selector) -> Locator:
        cands = _candidates(selector)
        loc = scope.locator(cands[0])
        for c in cands[1:]:
            loc = loc.or_(scope.locator(c))
        return loc.first

    async def first_present(self, scope: Page | Locator, selector: Selector) -> Locator | None:
        for c in _candidates(selector):
            loc = scope.locator(c)
            if await loc.count() > 0:
                return loc
        return None

    async def goto(self, page: Page, url: str) -> None:
        await self.policy.check(url)
        try:
            await page.goto(url, wait_until="load")
        except Exception as e:
            self._raise_violations()
            raise RunError(f"failed to load {url}: {e}") from e
        await self.after_navigation(page)

    async def read_field(self, scope: Page | Locator, spec: FieldSpec, base_url: str, is_item: bool) -> Any:
        if spec.selector is None:
            if not is_item:
                raise RunError("extract_fields needs a selector for every field")
            targets = [scope]
        else:
            loc = await self.first_present(scope, spec.selector)
            if loc is None:
                if spec.required:
                    raise RunError(f"required field selector not found: {spec.selector}")
                return [] if spec.multiple else None
            targets = await loc.all() if spec.multiple else [loc.first]
        values = []
        for el in targets:
            if spec.attr:
                v = await el.get_attribute(spec.attr)
            elif spec.type == "html":
                v = await el.inner_html()
            else:
                v = _clean_text(await el.text_content())
            if spec.type == "url" and v is not None:
                v = urljoin(base_url, v.strip())
            elif spec.type == "number":
                v = _to_number(v)
            values.append(v)
        return values if spec.multiple else values[0]

    async def extract_items(self, page: Page, step: ExtractListStep) -> list[dict[str, Any]]:
        items_loc = await self.first_present(page, step.item_selector)
        if items_loc is None:
            return []
        rows = []
        for item in await items_loc.all():
            row = {}
            for fname, spec in step.fields.items():
                row[fname] = await self.read_field(item, spec, page.url, is_item=True)
            rows.append(row)
        return rows

    async def count_items(self, page: Page, selector: Selector) -> int:
        loc = await self.first_present(page, selector)
        return await loc.count() if loc is not None else 0

    async def load_more(self, page: Page, idx: int, step: ExtractListStep) -> None:
        """Click a "load more" button until it disappears, stops adding items, or max_pages is reached."""
        assert step.paginate is not None
        host = (urlparse(page.url).hostname or "").lower()
        delay = max(self.settings.min_delay_ms, self.robot.rate_limit_ms)
        for click_no in range(1, step.paginate.max_pages):
            if step.limit and await self.count_items(page, step.item_selector) >= step.limit:
                break
            btn = await self.first_present(page, step.paginate.next_selector)
            if btn is None or not await btn.first.is_visible():
                self.note(idx, "load_more", "button gone; stopping")
                break
            before = await self.count_items(page, step.item_selector)
            await self.policy.limiter.wait(host, delay)  # clicks fetch data too: keep them rate limited
            await btn.first.click()
            deadline = time.monotonic() + self.settings.step_timeout_ms / 1000
            after = before
            while time.monotonic() < deadline:
                after = await self.count_items(page, step.item_selector)
                if after > before:
                    break
                await page.wait_for_timeout(150)
            await self.after_navigation(page)
            self.note(idx, "load_more", f"click {click_no}: {before} -> {after} items")
            if after <= before:
                break

    async def do_extract_list(self, page: Page, idx: int, step: ExtractListStep) -> None:
        if step.paginate and step.paginate.mode == "load_more":
            await self.load_more(page, idx, step)
            rows = await self.extract_items(page, step)
            if step.limit:
                rows = rows[: step.limit]
            self.note(idx, "extract_list", f"{len(rows)} items from {page.url}")
            existing = self.data.get(step.name)
            self.data[step.name] = (existing or []) + rows if isinstance(existing, list) else rows
            return
        rows: list[dict[str, Any]] = []
        max_pages = step.paginate.max_pages if step.paginate else 1
        for page_no in range(1, max_pages + 1):
            got = await self.extract_items(page, step)
            rows.extend(got)
            self.note(idx, "extract_list", f"page {page_no}: {len(got)} items from {page.url}")
            if step.limit and len(rows) >= step.limit:
                rows = rows[: step.limit]
                break
            if not step.paginate or page_no == max_pages:
                break
            nxt = await self.first_present(page, step.paginate.next_selector)
            if nxt is None:
                self.note(idx, "paginate", "no next link; stopping")
                break
            nxt = nxt.first
            href = await nxt.get_attribute("href")
            mode = step.paginate.mode
            if mode == "href" or (mode == "auto" and href and not href.strip().lower().startswith(("javascript:", "#"))):
                if not href:
                    break
                await self.goto(page, urljoin(page.url, href))
            else:
                await nxt.click()
                await page.wait_for_load_state("load")
                await self.after_navigation(page)
        existing = self.data.get(step.name)
        self.data[step.name] = (existing or []) + rows if isinstance(existing, list) else rows

    async def run_step(self, page: Page, idx: int, step: Any) -> None:
        r = lambda s: render(s, self.inputs)  # noqa: E731
        if isinstance(step, GotoStep):
            url = r(step.url)
            self.note(idx, "goto", url)
            await self.goto(page, url)
        elif isinstance(step, ClickStep):
            loc = await self.locate(page, step.selector)
            self.note(idx, "click", str(step.selector))
            if step.wait_for_navigation:
                async with page.expect_navigation(wait_until="load"):
                    await loc.click()
            else:
                await loc.click()
                await page.wait_for_load_state("load")
            await self.after_navigation(page)
        elif isinstance(step, FillStep):
            loc = await self.locate(page, step.selector)
            if step.value_env:
                value = os.environ.get(step.value_env)
                if value is None:
                    raise RunError(f"environment variable {step.value_env} is not set")
                self.note(idx, "fill", f"{step.selector} (value from env {step.value_env}, redacted)")
            else:
                value = r(step.value or "")
                self.note(idx, "fill", f"{step.selector} ({len(value)} chars)")
            await loc.fill(value)
        elif isinstance(step, PressStep):
            loc = await self.locate(page, step.selector)
            self.note(idx, "press", f"{step.key} on {step.selector}")
            await loc.press(step.key)
            await page.wait_for_load_state("load")
            await self.after_navigation(page)
        elif isinstance(step, SelectStep):
            loc = await self.locate(page, step.selector)
            self.note(idx, "select", f"{step.selector} = {step.value}")
            await loc.select_option(r(step.value))
        elif isinstance(step, WaitStep):
            if step.selector is not None:
                loc = await self.locate(page, step.selector)
                await loc.wait_for(state=step.state)
                self.note(idx, "wait", f"{step.selector} {step.state}")
            if step.load_state:
                await page.wait_for_load_state(step.load_state)
                self.note(idx, "wait", f"load_state {step.load_state}")
            if step.ms:
                await page.wait_for_timeout(step.ms)
                self.note(idx, "wait", f"{step.ms} ms")
        elif isinstance(step, ScrollStep):
            for _ in range(step.times):
                await page.mouse.wheel(0, 4000)
                await page.wait_for_timeout(step.delay_ms)
            self.note(idx, "scroll", f"{step.times}x")
        elif isinstance(step, (ExtractListStep, ExtractFieldsStep)) and self.on_extract is not None:
            await self.on_extract(page, idx, step, self)
        elif isinstance(step, ExtractListStep):
            await self.do_extract_list(page, idx, step)
        elif isinstance(step, ExtractFieldsStep):
            obj = {f: await self.read_field(page, s, page.url, is_item=False) for f, s in step.fields.items()}
            self.data[step.name] = obj
            self.note(idx, "extract_fields", f"{len(obj)} fields")
        elif isinstance(step, ScreenshotStep):
            path = self.settings.screenshots_dir() / f"{self.run_id}-{re.sub(r'[^a-zA-Z0-9_-]', '_', step.name)}.png"
            await page.screenshot(path=str(path), full_page=step.full_page)
            self.data.setdefault("_screenshots", []).append(str(path))
            self.note(idx, "screenshot", str(path))
        else:  # pragma: no cover
            raise RunError(f"unknown step {step!r}")

    async def execute(self) -> None:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=self.settings.headless)
            try:
                context = await browser.new_context(user_agent=self.settings.user_agent, locale="en-US")
                context.set_default_timeout(self.settings.step_timeout_ms)
                await context.route("**/*", self.on_route)
                page = await context.new_page()
                for idx, step in enumerate(self.robot.steps):
                    await self.run_step(page, idx, step)
            finally:
                await browser.close()


async def run_robot(
    robot: Robot,
    inputs: dict[str, str] | None = None,
    settings: Settings | None = None,
    run_id: str | None = None,
    robots_cache: RobotsCache | None = None,
    limiter: RateLimiter | None = None,
) -> dict[str, Any]:
    """Run a robot and return a JSON-serialisable result. Never raises for site-level failures."""
    settings = settings or Settings.from_env()
    merged = {**robot.inputs, **(inputs or {})}
    policy = Policy(settings, robot.allowed_domains, robot.rate_limit_ms, robots_cache, limiter)
    run = _Run(robot, merged, settings, policy, run_id or new_run_id())
    started = now_iso()
    status, error = "succeeded", None
    try:
        await asyncio.wait_for(run.execute(), timeout=settings.max_run_seconds)
    except PolicyError as e:
        status, error = "blocked", f"policy: {e}"
    except ChallengeDetected as e:
        status, error = "blocked", f"challenge: {e}"
    except asyncio.TimeoutError:
        status, error = "failed", f"run exceeded {settings.max_run_seconds}s"
    except PWTimeout as e:
        status, error = "failed", f"timeout: {str(e).splitlines()[0]}"
    except RunError as e:
        status, error = "failed", str(e)
    except Exception as e:  # keep the service alive on unexpected errors
        status, error = "failed", f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"
    if error:
        run.note(None, "error", error)
    return {
        "run_id": run.run_id,
        "robot_id": robot.id,
        "status": status,
        "error": error,
        "inputs": merged,
        "data": run.data,
        "pages_visited": run.pages_visited,
        "started_at": started,
        "finished_at": now_iso(),
        "duration_ms": int((time.monotonic() - run.t0) * 1000),
        "log": run.log,
    }


async def inspect_robot(
    robot: Robot,
    on_extract: Callable[[Page, int, Any, _Run], Awaitable[None]],
    inputs: dict[str, str] | None = None,
    settings: Settings | None = None,
    robots_cache: RobotsCache | None = None,
    limiter: RateLimiter | None = None,
) -> dict[str, Any]:
    """Run a robot's navigation steps under the same policy, calling on_extract instead of extracting.

    Used by diagnose / repair. Returns status, error and the log.
    """
    settings = settings or Settings.from_env()
    merged = {**robot.inputs, **(inputs or {})}
    policy = Policy(settings, robot.allowed_domains, robot.rate_limit_ms, robots_cache, limiter)
    run = _Run(robot, merged, settings, policy, new_run_id(), on_extract=on_extract)
    status, error = "succeeded", None
    try:
        await asyncio.wait_for(run.execute(), timeout=settings.max_run_seconds)
    except (PolicyError, ChallengeDetected) as e:
        status, error = "blocked", str(e)
    except asyncio.TimeoutError:
        status, error = "failed", f"exceeded {settings.max_run_seconds}s"
    except Exception as e:
        status, error = "failed", f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"
    return {"status": status, "error": error, "log": run.log, "pages_visited": run.pages_visited}
