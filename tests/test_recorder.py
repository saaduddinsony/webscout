import asyncio
import json

import pytest

from webscout.models import Robot
from webscout.recorder import CodegenParseError, codegen_to_robot, suggest
from webscout.runner import run_robot

CODEGEN = '''
import asyncio
import re
from playwright.async_api import Playwright, async_playwright, expect


async def run(playwright: Playwright) -> None:
    browser = await playwright.chromium.launch(headless=False)
    context = await browser.new_context()
    page = await context.new_page()
    await page.goto("SITE/search.html")
    await page.get_by_placeholder("Search").click()
    await page.get_by_placeholder("Search").fill("oak")
    await page.locator("#sort").select_option("price")
    await page.get_by_role("button", name="Search").click()
    await page.get_by_text("Oak Table").click()

    # ---------------------
    await context.close()
    await browser.close()


async def main() -> None:
    async with async_playwright() as playwright:
        await run(playwright)


asyncio.run(main())
'''


def test_codegen_conversion_shape():
    robot, warnings = codegen_to_robot(CODEGEN.replace("SITE", "https://shop.example.com"), robot_id="shop-search")
    assert robot["id"] == "shop-search"
    assert robot["allowed_domains"] == ["shop.example.com"]
    assert robot["inputs"]["start_url"] == "https://shop.example.com/search.html"
    actions = [s["action"] for s in robot["steps"]]
    assert actions == ["goto", "click", "fill", "select", "click", "click"]
    assert robot["steps"][1]["selector"] == 'internal:attr=[placeholder="Search"i]'
    assert robot["steps"][4]["selector"] == 'internal:role=button[name="Search"i]'
    assert robot["steps"][5]["selector"] == 'internal:text="Oak Table"i'
    assert warnings == []


def test_codegen_password_becomes_env_secret():
    script = '''
page.goto("https://app.example.com/login")
page.get_by_label("Password").fill("hunter2")
page.get_by_role("row", name="Acme").get_by_role("button").first.click()
page.locator("li").nth(2).click()
page.frame_locator("#f").get_by_text("x").click()
'''
    robot, warnings = codegen_to_robot(script)
    fill = robot["steps"][1]
    assert fill == {"action": "fill", "selector": 'internal:label="Password"i', "value_env": "WEBSCOUT_SECRET_PASSWORD"}
    assert "hunter2" not in json.dumps(robot)
    assert robot["steps"][2]["selector"] == 'internal:role=row[name="Acme"i] >> internal:role=button >> nth=0'
    assert robot["steps"][3]["selector"] == "li >> nth=2"
    assert any("frame_locator" in w for w in warnings)


def test_codegen_without_goto_errors():
    with pytest.raises(CodegenParseError):
        codegen_to_robot("page.locator('#a').click()")


def test_converted_robot_runs_against_fixture(site, settings):
    robot, _ = codegen_to_robot(CODEGEN.replace("SITE", site))
    robot["steps"] = robot["steps"][:-1]  # drop the final click on a result
    robot["steps"] += [
        {"action": "wait", "selector": ".result"},
        {"action": "extract_list", "name": "hits", "item_selector": ".result", "fields": {"title": {"selector": ".title"}}},
    ]
    res = asyncio.run(run_robot(Robot.model_validate(robot), None, settings))
    assert res["status"] == "succeeded", res
    assert [h["title"] for h in res["data"]["hits"]] == ["Oak Shelf", "Oak Table"]


def test_suggest_finds_product_list_and_pagination(site, settings):
    res = asyncio.run(suggest(f"{site}/products.html", settings))
    robot = res["robot"]
    step = robot["steps"][1]
    assert step["action"] == "extract_list"
    assert res["items_on_page"] == 4
    assert step["paginate"]["next_selector"]
    first = res["preview"][0]
    assert first["title"] == "Walnut Desk"
    assert first["url"] == f"{site}/desk.html"
    assert "£249.00" in first.values()
    # the suggested robot runs end to end, across both pages
    full = asyncio.run(run_robot(Robot.model_validate(robot), None, settings))
    assert full["status"] == "succeeded" and len(full["data"]["items"]) == 7


def test_suggest_respects_robots_txt(site, settings):
    from webscout.policy import PolicyError

    with pytest.raises(PolicyError):
        asyncio.run(suggest(f"{site}/private/secret.html", settings))


def test_suggest_prefers_product_cards_over_a_large_sidebar(site, settings):
    """A category sidebar with many thin links must not beat a smaller product grid."""
    res = asyncio.run(suggest(f"{site}/nav-heavy.html", settings))
    assert res["items_on_page"] == 4, res
    first = res["preview"][0]
    assert first["title"] == "Walnut Desk"
    assert first["url"] == f"{site}/desk.html"
    assert "£249.00" in first.values()
    titles = [r["title"] for r in res["preview"]]
    assert "Travel" not in titles and "Mystery" not in titles
    fields = res["robot"]["steps"][1]["fields"]
    assert "btn" not in fields and "button" not in fields
    assert "Add to basket" not in json.dumps(res["preview"])
