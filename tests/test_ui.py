"""Smoke-test the bundled web UI in a real browser against a live API server."""

import asyncio
import contextlib
import re
import socket
import threading
import time

import pytest
import uvicorn
from conftest import products_robot
from playwright.sync_api import expect, sync_playwright
from test_monitors import stock_robot, write_stock

from webscout.api import create_app
from webscout.service import Webscout

TOKEN = "ui-token"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def live_ui(ws):
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(ws, scheduler=False), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        t.join(timeout=10)


@contextlib.contextmanager
def browser_page():
    problems: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        page.problems = problems
        page.on("console", lambda m: m.type == "error" and "401" not in m.text and problems.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
        yield page
        browser.close()


def _watch_requests(page, base):
    page.on("request", lambda r: not r.url.startswith((base, "data:", "blob:")) and page.problems.append(f"external request: {r.url}"))


def test_ui_end_to_end(site, settings):
    settings.api_token = TOKEN
    ws = Webscout(settings)
    ws.create_robot(products_robot(site, max_pages=1))
    with browser_page() as page:
        with live_ui(ws) as base:
            _watch_requests(page, base)
            page.goto(f"{base}/ui")
            # 1. needs a token first
            expect(page.get_by_role("heading", name="Connect to Webscout")).to_be_visible()
            page.fill("#tok", "wrong")
            page.click("#auth-form button[type=submit]")
            expect(page.locator(".toast")).to_contain_text("not accepted")
            page.fill("#tok", TOKEN)
            page.click("#auth-form button[type=submit]")

            # 2. overview: stat cards + recent runs empty state, status pills in the top bar
            expect(page.get_by_role("heading", name="Overview")).to_be_visible()
            expect(page.locator(".stat")).to_have_count(4)
            expect(page.locator(".stat").first).to_contain_text("1")
            expect(page.locator(".topbar")).to_contain_text("LLM off")

            # 3. robots list -> quick Run -> toast -> detail shows the data table
            page.click("nav >> text=Robots")
            expect(page.locator("table.t")).to_contain_text("Fixture products")
            page.get_by_role("button", name="Run Fixture products").click()
            expect(page.locator(".toast.success").filter(has_text="finished")).to_be_visible(timeout=30000)
            page.locator("table.t tr.link").first.click()
            expect(page.locator("#dt table.t")).to_contain_text("Walnut Desk", timeout=15000)
            expect(page.locator("#dt table.t thead th").first).to_be_visible()
            with page.expect_download() as dl:
                page.get_by_role("button", name="CSV").click()
            assert dl.value.suggested_filename.endswith(".csv")

            # 4. theme toggle flips data-theme and persists
            before = page.evaluate("document.documentElement.dataset.theme")
            page.click("#theme-btn")
            after = page.evaluate("document.documentElement.dataset.theme")
            assert before != after and after in {"light", "dark"}
            page.reload()
            assert page.evaluate("document.documentElement.dataset.theme") == after

            # 5. monitors: empty state with a call to action
            page.click("nav >> text=Monitors")
            expect(page.get_by_text("No monitors yet")).to_be_visible()

            # 6. new robot: suggest -> preview -> rename a field -> save
            page.goto(f"{base}/ui#/new")
            page.fill("#url", f"{site}/products.html")
            page.click("#url-form button[type=submit]")
            expect(page.locator(".detect-strip")).to_contain_text("4 items", timeout=30000)
            field = page.locator(".col-edit input").first
            field.fill("product_name")
            page.fill("#rid", "ui-made")
            page.click("[data-save]")
            expect(page.locator(".toast.success").filter(has_text="Robot saved")).to_be_visible()
            page.wait_for_url(re.compile(r"#/robots/ui-made"))
            saved = ws.get_robot("ui-made")["definition"]
            extract = next(s for s in saved["steps"] if s["action"] == "extract_list")
            assert "product_name" in extract["fields"]

            # 7. keyboard: the command palette opens with Ctrl+K and Escape closes it
            page.keyboard.press("Control+k")
            expect(page.locator("#palette")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#palette")).to_have_count(0)

        assert page.problems == []


def test_ui_shows_monitor_diff_with_added_removed_changed(mutable_site, settings):
    base_site, root = mutable_site
    settings.api_token = TOKEN
    write_stock(root, [("Apple", 1), ("Pear", 2), ("Plum", 3)])
    ws = Webscout(settings)
    ws.create_robot(stock_robot(base_site))
    ws.create_monitor({"id": "stock-watch", "name": "Stock watch", "robot_id": "stock", "interval": "1h", "key_fields": ["url"]})
    asyncio.run(ws.check_monitor("stock-watch"))
    write_stock(root, [("Apple", 5), ("Plum", 3), ("Fig", 9)])  # Apple changed, Pear removed, Fig added
    asyncio.run(ws.check_monitor("stock-watch"))
    with browser_page() as page:
        page.add_init_script(f"localStorage.setItem('webscout_token','{TOKEN}')")
        with live_ui(ws) as base:
            _watch_requests(page, base)
            page.goto(f"{base}/ui#/monitors")
            expect(page.locator("table.t")).to_contain_text("Every hour")  # human interval, not "3600"
            page.locator("table.t tr.link").first.click()
            expect(page.locator(".diff-card").first).to_contain_text("1 added")
            card = page.locator(".diff-card").first
            expect(card).to_contain_text("1 removed")
            expect(card).to_contain_text("1 changed")
            expect(card.locator(".diff-row.add")).to_contain_text("Fig")
            expect(card.locator(".diff-row.del")).to_contain_text("Pear")
            expect(card.locator(".diff-row.chg")).to_contain_text("Apple")
        assert page.problems == []


def test_ui_is_responsive_without_horizontal_overflow(site, settings):
    settings.api_token = TOKEN
    ws = Webscout(settings)
    ws.create_robot(products_robot(site, max_pages=1))
    with browser_page() as page:
        page.set_viewport_size({"width": 390, "height": 800})
        page.add_init_script(f"localStorage.setItem('webscout_token','{TOKEN}')")
        with live_ui(ws) as base:
            for route in ("overview", "robots", "robots/fixture-products", "monitors", "runs", "settings"):
                page.goto(f"{base}/ui#/{route}")
                expect(page.locator("#view h1").first).to_be_visible()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(500)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), route
            expect(page.get_by_role("button", name="Open navigation")).to_be_visible()
        assert page.problems == []
