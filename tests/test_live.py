"""Opt-in live tests against books.toscrape.com, a sandbox built for scraping practice.

Run with WEBSCOUT_LIVE_TESTS=1. (example.com is not used: its page asks not to be relied on for testing.)
"""

import asyncio
import json
import os
from pathlib import Path

import pytest

from webscout.models import Robot
from webscout.recorder import suggest
from webscout.runner import run_robot

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("WEBSCOUT_LIVE_TESTS") != "1", reason="set WEBSCOUT_LIVE_TESTS=1"),
]
EXAMPLES = Path(__file__).parent.parent / "examples" / "robots"


def _run(name, settings):
    robot = Robot.model_validate(json.loads((EXAMPLES / name).read_text()))
    return asyncio.run(run_robot(robot, None, settings))


def test_books_toscrape_two_pages(settings):
    settings.min_delay_ms = 1000
    res = _run("books-toscrape.json", settings)
    assert res["status"] == "succeeded", res
    books = res["data"]["books"]
    assert len(books) == 40
    assert books[0]["title"] and books[0]["url"].startswith("https://books.toscrape.com/catalogue/")
    assert isinstance(books[0]["price_value"], float)


def test_books_toscrape_suggest(settings):
    settings.min_delay_ms = 1000
    res = asyncio.run(suggest("https://books.toscrape.com/catalogue/page-1.html", settings))
    assert res["items_on_page"] == 20
    assert res["robot"]["steps"][1]["paginate"]["next_selector"]


def _load(name):
    return json.loads((EXAMPLES / name).read_text())


def _service(settings):
    from webscout.service import Webscout

    settings.min_delay_ms = 1000
    ws = Webscout(settings)
    one_page = _load("books-toscrape.json")
    one_page["steps"][1]["paginate"]["max_pages"] = 1
    ws.create_robot(one_page)
    ws.create_robot(_load("books-toscrape-detail.json"))
    return ws


def test_books_toscrape_bulk_two_pages(settings):
    ws = _service(settings)
    csv_text = (EXAMPLES.parent / "bulk" / "books-pages.csv").read_text()
    res = asyncio.run(ws.bulk_run("books-toscrape", csv_text=csv_text, wait=True))
    assert res["status"] == "succeeded", res
    books = res["results"]["datasets"]["books"]
    assert len(books) == 40 and books[20]["_input_row"] == 1


def test_books_toscrape_list_to_detail_workflow(settings):
    ws = _service(settings)
    wf = json.loads((EXAMPLES.parent / "workflows" / "books-list-to-detail.json").read_text())
    wf["limit"] = 3
    ws.create_workflow(wf)
    res = asyncio.run(ws.run_workflow("books-list-to-detail", wait=True))
    assert res["status"] == "succeeded", res
    items = res["results"]["datasets"]["items"]
    assert len(items) == 3
    assert all(len(i["upc"]) == 16 for i in items)
    assert items[0]["title"] == "A Light in the Attic" and items[0]["category"] == "Poetry"



def test_books_toscrape_suggest_travel_category_not_sidebar(settings):
    """Travel has only 11 books; the category sidebar has ~50 links. Suggest must pick the books."""
    settings.min_delay_ms = 1000
    res = asyncio.run(suggest("https://books.toscrape.com/catalogue/category/books/travel_2/index.html", settings))
    assert res["robot"], res
    assert res["items_on_page"] == 11, res
    first = res["preview"][0]
    assert first["title"] == "It's Only the Himalayas"
    assert any("45.17" in str(v) for v in first.values())
    assert first["title"] != "Travel"
    sel = res["robot"]["steps"][1]["item_selector"]
    assert "product_pod" in sel or "col-lg-3" in sel, sel
