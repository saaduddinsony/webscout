"""Drive the bundled web UI in a real browser against a live API server."""

import socket
import threading
import time

import uvicorn
from conftest import products_robot
from playwright.sync_api import expect, sync_playwright

from webscout.api import create_app
from webscout.service import Webscout


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_ui_lists_and_runs_a_robot(site, settings):
    settings.api_token = "ui-token"
    ws = Webscout(settings)
    ws.create_robot(products_robot(site, max_pages=1))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(ws, scheduler=False), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/ui")
            expect(page.locator("#status")).to_contain_text("API")  # 401 until a token is saved
            page.click("text=Settings")
            page.fill("#token", "ui-token")
            page.click("#token-save")
            expect(page.locator("#status")).to_contain_text("v0.2.0")
            page.click("nav >> text=Robots")
            page.click("[data-open='fixture-products']")
            page.click("#run-btn")
            expect(page.locator("#run-out")).to_contain_text("succeeded", timeout=30000)
            expect(page.locator("#run-out table")).to_contain_text("Walnut Desk")
            page.click("#diag-btn")
            expect(page.locator("#run-out")).to_contain_text("All selectors match", timeout=30000)
            page.click("nav >> text=New robot")
            page.fill("#sug-url", f"{site}/products.html")
            page.click("#sug-btn")
            expect(page.locator("#sug-out")).to_contain_text("4 items on the page", timeout=30000)
            assert '"extract_list"' in page.input_value("#robot-json")
            browser.close()
    finally:
        server.should_exit = True
        t.join(timeout=10)
