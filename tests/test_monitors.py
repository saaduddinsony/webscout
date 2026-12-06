import asyncio
import hashlib
import hmac
import json
import time

import pytest

from webscout.service import Webscout

STOCK = """<!doctype html><html><body><ul id="stock">{items}</ul></body></html>"""


def write_stock(root, items):
    li = "".join(f'<li class="item"><a href="/{n.lower()}">{n}</a> <b class="price">{p}</b></li>' for n, p in items)
    (root / "stock.html").write_text(STOCK.format(items=li))


def stock_robot(base):
    return {
        "id": "stock",
        "name": "stock",
        "allowed_domains": ["127.0.0.1"],
        "steps": [
            {"action": "goto", "url": f"{base}/stock.html"},
            {"action": "extract_list", "name": "items", "item_selector": "li.item",
             "fields": {"name": {"selector": "a"}, "url": {"selector": "a", "attr": "href", "type": "url"},
                        "price": {"selector": ".price", "type": "number"}}},
        ],
    }


def test_monitor_baseline_then_row_level_changes_and_signed_webhook(mutable_site, settings, webhook_sink):
    base, root = mutable_site
    hook_url, received = webhook_sink
    settings.webhook_secret = "whsec"
    ws = Webscout(settings)
    ws.create_robot(stock_robot(base))
    m = ws.create_monitor({"id": "stock-watch", "robot_id": "stock", "interval": "5m", "key_fields": ["url"],
                           "webhook_url": hook_url})
    assert m["interval_seconds"] == 300 and m["has_baseline"] is False

    write_stock(root, [("Desk", "£100"), ("Shelf", "£50"), ("Stool", "£20")])
    first = asyncio.run(ws.check_monitor("stock-watch"))
    assert first["baseline"] is True and first["alerts"] == [] and received == []

    write_stock(root, [("Desk", "£100"), ("Shelf", "£45"), ("Lamp", "£30")])
    second = asyncio.run(ws.check_monitor("stock-watch"))
    assert second["summary"] == "items: +1 added, -1 removed, 1 changed"
    ch = second["changes"]["datasets"]["items"]
    assert [r["name"] for r in ch["added"]] == ["Lamp"]
    assert [r["name"] for r in ch["removed"]] == ["Stool"]
    assert ch["changed"][0]["before"] == {"price": 50} and ch["changed"][0]["after"] == {"price": 45}
    assert second["alerts"] == [{"channel": "webhook", "ok": True, "status": 204}]

    assert len(received) == 1
    hook = received[0]
    assert hook["body"]["event"] == "monitor.changed" and hook["body"]["counts"]["changed"] == 1
    raw = json.dumps(hook["body"], ensure_ascii=False, default=str).encode()
    expected = "sha256=" + hmac.new(b"whsec", raw, hashlib.sha256).hexdigest()
    assert hook["headers"]["X-Webscout-Signature"] == expected

    third = asyncio.run(ws.check_monitor("stock-watch"))
    assert third["summary"] == "no changes" and third["alerts"] == [] and len(received) == 1

    changes = ws.list_changes("stock-watch")
    assert len(changes) == 1 and changes[0]["alerts"][0]["ok"] is True


def test_email_alerts_off_by_default_and_via_smtp_when_enabled(mutable_site, settings, monkeypatch):
    base, root = mutable_site
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            self.host, self.port = host, port

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent.append("starttls")

        def login(self, user, pw):
            sent.append(("login", user))

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    ws = Webscout(settings)
    ws.create_robot(stock_robot(base))
    ws.create_monitor({"id": "mail", "robot_id": "stock", "interval": 60, "key_fields": ["url"], "email_to": ["ops@example.com"]})
    write_stock(root, [("Desk", "£100")])
    asyncio.run(ws.check_monitor("mail"))
    write_stock(root, [("Desk", "£90")])
    off = asyncio.run(ws.check_monitor("mail"))
    assert off["alerts"][0]["channel"] == "email" and "off" in off["alerts"][0]["skipped"]
    assert sent == []

    settings.email_alerts = True
    settings.smtp_host, settings.smtp_user, settings.smtp_password = "smtp.example.com", "bot@example.com", "pw"
    write_stock(root, [("Desk", "£80")])
    on = asyncio.run(ws.check_monitor("mail"))
    assert on["alerts"] == [{"channel": "email", "ok": True, "to": ["ops@example.com"]}]
    msg = sent[-1]
    assert msg["To"] == "ops@example.com" and "items: 1 changed" in msg["Subject"]
    assert "starttls" in sent and ("login", "bot@example.com") in sent


def test_scheduler_claims_due_monitors_once(mutable_site, settings):
    base, root = mutable_site
    write_stock(root, [("Desk", "£100")])
    ws = Webscout(settings)
    ws.create_robot(stock_robot(base))
    ws.create_monitor({"id": "due", "robot_id": "stock", "interval": "1h"})
    ws.create_monitor({"id": "paused", "robot_id": "stock", "interval": "1h", "enabled": False})

    async def go():
        due = await ws.scheduler_tick()
        again = await ws.scheduler_tick()  # already claimed: next_run_at moved an hour ahead
        await asyncio.gather(*list(ws._tasks))
        return due, again

    due, again = asyncio.run(go())
    assert due == ["due"] and again == []
    m = ws.get_monitor("due")
    assert m["last_status"] == "succeeded" and m["has_baseline"] is True
    assert m["next_run_at"] > time.time() + 3000


def test_monitor_validation(settings, site):
    from conftest import products_robot

    ws = Webscout(settings)
    ws.create_robot(products_robot(site))
    with pytest.raises(ValueError, match="at least 60s"):
        ws.create_monitor({"robot_id": "fixture-products", "interval": "10s"})
    with pytest.raises(Exception):
        ws.create_monitor({"robot_id": "fixture-products", "webhook_url": "ftp://x"})
    with pytest.raises(Exception):
        ws.create_monitor({"robot_id": "no-such-robot"})
    m = ws.create_monitor({"robot_id": "fixture-products", "interval": "1d"})
    assert m["id"].startswith("mon_") and m["interval_seconds"] == 86400
    paused = ws.update_monitor(m["id"], {"enabled": False})
    assert paused["enabled"] is False and paused["interval_seconds"] == 86400


def test_page_disappearing_shows_removals(mutable_site, settings):
    base, root = mutable_site
    write_stock(root, [("Desk", "£100")])
    ws = Webscout(settings)
    ws.create_robot(stock_robot(base))
    ws.create_monitor({"id": "w", "robot_id": "stock", "interval": 60})
    asyncio.run(ws.check_monitor("w"))
    (root / "stock.html").unlink()
    res = asyncio.run(ws.check_monitor("w"))
    assert res["status"] == "succeeded"  # 404 page loads, list is just empty
    assert res["changes"]["counts"]["removed"] == 1
