import asyncio

from conftest import products_robot

from webscout.models import Robot
from webscout.runner import run_robot


def run(defn, settings, inputs=None):
    return asyncio.run(run_robot(Robot.model_validate(defn), inputs, settings))


def test_extract_list_with_pagination_and_fallback_selector(site, settings):
    res = run(products_robot(site), settings)
    assert res["status"] == "succeeded", res
    rows = res["data"]["products"]
    assert len(rows) == 7
    assert rows[0] == {
        "title": "Walnut Desk",
        "url": f"{site}/desk.html",
        "price": "£249.00",
        "price_value": 249.0,
        "in_stock": "In stock",
    }
    assert rows[5]["title"] == "Maple Chair" and rows[5]["price_value"] == 1150.0
    assert res["pages_visited"] == 2


def test_pagination_respects_max_pages(site, settings):
    res = run(products_robot(site, max_pages=1), settings)
    assert len(res["data"]["products"]) == 4


def test_fill_select_click_wait_and_fields(site, settings):
    defn = {
        "id": "search",
        "name": "search",
        "allowed_domains": ["127.0.0.1"],
        "inputs": {"q": "oak"},
        "steps": [
            {"action": "goto", "url": f"{site}/search.html"},
            {"action": "fill", "selector": "internal:attr=[placeholder=\"Search\"i]", "value": "{{q}}"},
            {"action": "select", "selector": "#sort", "value": "price"},
            {"action": "click", "selector": "#go"},
            {"action": "wait", "selector": ".result"},
            {"action": "extract_fields", "name": "summary", "fields": {"text": {"selector": ".summary"}}},
            {"action": "extract_list", "name": "hits", "item_selector": ".result", "fields": {"title": {"selector": ".title"}}},
        ],
    }
    res = run(defn, settings)
    assert res["status"] == "succeeded", res
    assert res["data"]["summary"]["text"] == "2 results for oak (sorted by price)"
    assert [h["title"] for h in res["data"]["hits"]] == ["Oak Shelf", "Oak Table"]
    # input override
    res2 = run(defn, settings, {"q": "pine"})
    assert [h["title"] for h in res2["data"]["hits"]] == ["Pine Stool"]


def test_multiple_values_and_screenshot(site, settings):
    defn = {
        "id": "detail",
        "name": "detail",
        "allowed_domains": ["127.0.0.1"],
        "steps": [
            {"action": "goto", "url": f"{site}/detail.html"},
            {"action": "extract_fields", "name": "item", "fields": {
                "name": {"selector": "h1.name", "required": True},
                "tags": {"selector": ".tags li", "multiple": True},
                "back": {"selector": "a.back", "attr": "href", "type": "url"},
                "missing": {"selector": ".nope"},
            }},
            {"action": "screenshot", "name": "detail"},
        ],
    }
    res = run(defn, settings)
    assert res["status"] == "succeeded", res
    item = res["data"]["item"]
    assert item == {"name": "Walnut Desk", "tags": ["wood", "office", "desk"], "back": f"{site}/products.html", "missing": None}
    assert res["data"]["_screenshots"][0].endswith("-detail.png")


def test_secret_from_env_is_used_and_redacted(site, settings, monkeypatch):
    monkeypatch.setenv("WEBSCOUT_SECRET_PASSWORD", "letmein")
    defn = {
        "id": "login",
        "name": "login",
        "allowed_domains": ["127.0.0.1"],
        "steps": [
            {"action": "goto", "url": f"{site}/login.html"},
            {"action": "fill", "selector": "#user", "value": "saad"},
            {"action": "fill", "selector": "#password", "value_env": "WEBSCOUT_SECRET_PASSWORD"},
            {"action": "click", "selector": "#login"},
            {"action": "extract_fields", "name": "status", "fields": {"msg": {"selector": "#status"}}},
        ],
    }
    res = run(defn, settings)
    assert res["data"]["status"]["msg"] == "Welcome saad"
    assert "letmein" not in str(res)


def test_robots_txt_blocks_run(site, settings):
    defn = {"id": "p", "name": "p", "allowed_domains": ["127.0.0.1"], "steps": [{"action": "goto", "url": f"{site}/private/secret.html"}]}
    res = run(defn, settings)
    assert res["status"] == "blocked" and "robots.txt" in res["error"]


def test_off_allowlist_navigation_blocked(site, settings):
    defn = {"id": "p", "name": "p", "allowed_domains": ["127.0.0.1"], "steps": [
        {"action": "goto", "url": f"{site}/products.html"},
        {"action": "goto", "url": "https://example.org/"},
    ]}
    res = run(defn, settings)
    assert res["status"] == "blocked" and "allowed_domains" in res["error"]


def test_click_navigation_is_policy_checked(site, settings, tmp_path):
    # a click that navigates is also checked (route-level guard), not just goto steps
    defn = {"id": "p", "name": "p", "allowed_domains": ["127.0.0.1"], "steps": [
        {"action": "goto", "url": f"{site}/products.html"},
        {"action": "click", "selector": "a[href='search.html']"},
        {"action": "extract_fields", "name": "t", "fields": {"label": {"selector": "label"}}},
    ]}
    res = run(defn, settings)
    assert res["status"] == "succeeded" and res["data"]["t"]["label"] == "Search catalogue"
    settings.global_allowed_domains = ["127.0.0.1"]
    settings.max_pages_per_run = 1
    res2 = run(defn, settings)
    assert res2["status"] == "blocked" and "page limit" in res2["error"]


def test_captcha_is_detected_not_solved(site, settings):
    defn = {"id": "c", "name": "c", "allowed_domains": ["127.0.0.1"], "steps": [{"action": "goto", "url": f"{site}/captcha.html"}]}
    res = run(defn, settings)
    assert res["status"] == "blocked"
    assert "does not solve CAPTCHAs" in res["error"]


def test_missing_input_fails_cleanly(site, settings):
    defn = {"id": "m", "name": "m", "allowed_domains": ["127.0.0.1"], "steps": [{"action": "goto", "url": "{{nope}}"}]}
    res = run(defn, settings)
    assert res["status"] == "failed" and "missing input 'nope'" in res["error"]


def test_rate_limit_applies_between_pages(site, settings):
    settings.min_delay_ms = 700
    res = run(products_robot(site), settings)
    assert res["status"] == "succeeded"
    assert res["duration_ms"] >= 700


def test_load_more_button_pagination(site, settings):
    defn = {"id": "feed", "name": "feed", "allowed_domains": ["127.0.0.1"], "steps": [
        {"action": "goto", "url": f"{site}/feed.html"},
        {"action": "extract_list", "name": "posts", "item_selector": ".post", "fields": {"title": {"selector": ".t"}},
         "paginate": {"next_selector": "#more", "mode": "load_more", "max_pages": 10}},
    ]}
    res = run(defn, settings)
    assert res["status"] == "succeeded", res
    assert [p["title"] for p in res["data"]["posts"]] == [f"Post {i}" for i in range(1, 10)]  # no duplicates
    assert any("button gone" in entry["info"] for entry in res["log"])
    defn["steps"][1]["paginate"]["max_pages"] = 2
    assert len(run(defn, settings)["data"]["posts"]) == 6
    defn["steps"][1]["paginate"]["max_pages"] = 10
    defn["steps"][1]["limit"] = 4
    assert len(run(defn, settings)["data"]["posts"]) == 4
