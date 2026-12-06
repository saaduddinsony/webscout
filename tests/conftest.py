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


# ---- helpers for M4-M6 tests -------------------------------------------------------------
import json  # noqa: E402
from http.server import BaseHTTPRequestHandler  # noqa: E402


def _serve(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def mutable_site(tmp_path):
    """A writable site (tmp dir) so tests can change page content between monitor checks."""
    root = tmp_path / "www"
    root.mkdir()
    (root / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    handler = functools.partial(_QuietHandler, directory=str(root))
    server = _serve(handler)
    yield f"http://127.0.0.1:{server.server_address[1]}", root
    server.shutdown()


@pytest.fixture
def webhook_sink():
    """Captures POSTed webhook bodies."""
    received = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            received.append({"path": self.path, "headers": dict(self.headers), "body": json.loads(body)})
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = _serve(H)
    yield f"http://127.0.0.1:{server.server_address[1]}/hook", received
    server.shutdown()


@pytest.fixture
def fake_llm():
    """OpenAI-compatible /v1/chat/completions stub. Set .rules = [(substring_in_user_msg, response_obj)]."""

    class State:
        rules: list = []
        requests: list = []

    st = State()

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
            st.requests.append({"path": self.path, "auth": self.headers.get("authorization"), "body": req})
            user = req["messages"][-1]["content"]
            reply = {"selectors": []}
            for needle, resp in st.rules:
                if needle in user:
                    reply = resp
                    break
            out = json.dumps({"choices": [{"message": {"role": "assistant", "content": json.dumps(reply)}}]}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    server = _serve(H)
    st.base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    yield st
    server.shutdown()


def detail_robot(site):
    return {
        "id": "product-detail",
        "name": "Product detail",
        "allowed_domains": ["127.0.0.1"],
        "inputs": {"start_url": f"{site}/desk.html"},
        "steps": [
            {"action": "goto", "url": "{{start_url}}"},
            {"action": "extract_fields", "name": "detail", "fields": {
                "name": {"selector": "h1.name"}, "sku": {"selector": ".sku"}, "description": {"selector": ".desc"}}},
        ],
    }
