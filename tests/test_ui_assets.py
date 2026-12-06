"""UI backend contract (overview, runs, assets, headers) and a WCAG AA contrast guard for the design tokens."""

import re
from pathlib import Path

import pytest
from conftest import products_robot
from fastapi.testclient import TestClient

from webscout.api import create_app
from webscout.service import Webscout

STATIC = Path(__file__).parent.parent / "src" / "webscout" / "static"


@pytest.fixture
def client(site, settings):
    ws = Webscout(settings)
    ws.create_robot(products_robot(site, max_pages=1))
    return TestClient(create_app(ws, scheduler=False))


def test_overview_and_runs_feed_the_dashboard(client):
    empty = client.get("/overview").json()
    assert empty["stats"]["robots"] == 1 and empty["stats"]["runs_today"] == 0 and empty["recent_runs"] == []
    assert empty["by_day"] == []  # the UI fills the empty days itself
    run = client.post("/robots/fixture-products/runs", json={"wait": True}).json()
    assert run["status"] == "succeeded"
    ov = client.get("/overview").json()
    assert ov["stats"]["runs_today"] == 1 and ov["stats"]["rows_today"] == 4
    assert sum(d["n"] for d in ov["by_day"]) == 1
    # bucketing honours the caller's UTC offset: a run now lands on the local day for +14:00 as well as for UTC
    from datetime import datetime, timedelta, timezone
    for off in (0, 360, -720, 840):
        day = (datetime.now(timezone.utc) + timedelta(minutes=off)).strftime("%Y-%m-%d")
        assert client.get("/overview", params={"tz_offset": off}).json()["by_day"][0]["day"] == day
    assert ov["recent_runs"][0]["robot_name"] == "Fixture products"
    assert ov["last_run_by_robot"]["fixture-products"]["rows"] == 4
    runs = client.get("/runs", params={"limit": 5}).json()
    assert runs[0]["rows"] == 4 and isinstance(runs[0]["duration_ms"], int) and runs[0]["duration_ms"] > 0
    assert client.get("/runs", params={"status": "failed"}).json() == []


def test_ui_assets_are_served_with_a_whitelist_and_safe_headers(client):
    css = client.get("/ui/assets/app.css")
    assert css.status_code == 200 and "text/css" in css.headers["content-type"]
    js = client.get("/ui/assets/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    font = client.get("/ui/assets/fonts/inter-latin-wght.woff2")
    assert font.status_code == 200 and font.content[:4] == b"wOF2"
    for bad in ("../api.py", "nope.js", "fonts/../../api.py", "%2e%2e/api.py"):
        assert client.get(f"/ui/assets/{bad}").status_code == 404
    ui = client.get("/ui")
    csp = ui.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "connect-src 'self'" in csp and "unsafe-eval" not in csp
    assert ui.headers["x-content-type-options"] == "nosniff"
    # the shell never pulls anything from the network
    assert not re.search(r"""(src|href)=["']https?://""", ui.text)


def test_no_external_urls_in_ui_sources():
    for f in STATIC.glob("*"):
        if f.suffix in {".js", ".css", ".html"}:
            text = f.read_text()
            for m in re.finditer(r"""(?:url\(|src=|href=|import\s.*from\s)["']?(https?://[^"')\s]+)""", text):
                pytest.fail(f"{f.name} references an external resource: {m.group(1)}")


# ---- WCAG AA contrast on the design tokens ------------------------------------------------
def _tokens(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", block))


def _blocks():
    css = (STATIC / "app.css").read_text()
    light = _tokens(re.search(r"^:root \{(.*?)^\}", css, re.S | re.M).group(1))
    dark = {**light, **_tokens(re.search(r'^\[data-theme="dark"\] \{(.*?)^\}', css, re.S | re.M).group(1))}
    return {"light": light, "dark": dark}


def _lum(hex_):
    def ch(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_[1:3], hex_[3:5], hex_[5:7]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PAIRS = [
    ("text", "bg"), ("text", "surface"), ("text", "surface-2"),
    ("text-2", "bg"), ("text-2", "surface"), ("text-2", "surface-2"),
    ("text-3", "bg"), ("text-3", "surface"), ("text-3", "surface-2"), ("text-3", "sidebar"),
    ("accent-text", "surface"), ("accent-text", "accent-soft"), ("accent-text", "bg"),
    ("on-accent", "accent"), ("on-accent", "accent-hover"),
    ("success", "success-soft"), ("success", "surface"),
    ("danger", "danger-soft"), ("danger", "surface"),
    ("warning", "warning-soft"), ("warning", "surface"),
    ("add-fg", "add-bg"), ("del-fg", "del-bg"), ("chg-fg", "chg-bg"),
]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_design_tokens_meet_wcag_aa(theme):
    tokens = _blocks()[theme]
    failures = [(a, b, round(contrast(tokens[a], tokens[b]), 2)) for a, b in PAIRS if contrast(tokens[a], tokens[b]) < 4.5]
    assert not failures, f"{theme}: below 4.5:1 {failures}"
