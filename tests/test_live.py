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
