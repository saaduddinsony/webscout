import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from webscout.config import Settings

SITE = Path(__file__).parent / "fixtures" / "site"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass


@pytest.fixture(scope="session")
def site():
    handler = functools.partial(_QuietHandler, directory=str(SITE))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for var in ("WEBSCOUT_ALLOWED_DOMAINS", "WEBSCOUT_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    return Settings(
        home=tmp_path,
        db_path=tmp_path / "test.db",
        min_delay_ms=0,
        step_timeout_ms=5000,
        max_run_seconds=60,
    )


def products_robot(site, max_pages=3):
    return {
        "id": "fixture-products",
        "name": "Fixture products",
        "allowed_domains": ["127.0.0.1"],
        "inputs": {"start_url": f"{site}/products.html"},
        "steps": [
            {"action": "goto", "url": "{{start_url}}"},
            {
                "action": "extract_list",
                "name": "products",
                "item_selector": ["article.does-not-exist", "article.product-card"],
                "fields": {
                    "title": {"selector": "h3 a", "attr": "title"},
                    "url": {"selector": "h3 a", "attr": "href", "type": "url"},
                    "price": {"selector": ".price"},
                    "price_value": {"selector": ".price", "type": "number"},
                    "in_stock": {"selector": ".availability"},
                },
                "paginate": {"next_selector": "li.next > a", "max_pages": max_pages},
            },
        ],
    }
