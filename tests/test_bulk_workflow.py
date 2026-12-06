import asyncio
import json

import httpx
import pytest
from conftest import detail_robot, products_robot

from webscout.service import Webscout
from webscout.sheets import SheetsNotConfigured


def svc(settings, site):
    ws = Webscout(settings)
    robot = products_robot(site, max_pages=1)
    ws.create_robot(robot)
    ws.create_robot(detail_robot(site))
    return ws


def test_bulk_from_csv_url_column(site, settings):
    ws = svc(settings, site)
    csv_text = f"url\n{site}/products.html\n{site}/products-2.html\n"
    b = asyncio.run(ws.bulk_run("fixture-products", csv_text=csv_text, wait=True))
    assert b["status"] == "succeeded" and b["total"] == 2 and b["done"] == 2 and b["failed"] == 0
    rows = b["results"]["datasets"]["products"]
    assert len(rows) == 7
    assert {r["_input_row"] for r in rows} == {0, 1}
    assert [r["inputs"]["start_url"] for r in b["results"]["runs"]] == [f"{site}/products.html", f"{site}/products-2.html"]
    csv_out, media = ws.export_batch(b["batch_id"], "csv")
    lines = csv_out.strip().splitlines()
    assert media == "text/csv" and lines[0].startswith("title,url,price") and len(lines) == 8


def test_bulk_partial_when_a_row_is_blocked(site, settings):
    ws = svc(settings, site)
    rows = [{"start_url": f"{site}/products.html"}, {"start_url": f"{site}/private/secret.html"}]
    b = asyncio.run(ws.bulk_run("fixture-products", rows=rows, wait=True))
    assert b["status"] == "partial" and b["done"] == 1 and b["failed"] == 1
    blocked = [r for r in b["results"]["runs"] if r["status"] != "succeeded"][0]
    assert blocked["status"] == "blocked" and "robots.txt" in blocked["error"]


def test_bulk_limits_and_background_mode(site, settings):
    ws = svc(settings, site)
    settings.max_bulk_rows = 1
    with pytest.raises(ValueError, match="too many rows"):
        asyncio.run(ws.bulk_run("fixture-products", rows=[{"start_url": "a"}, {"start_url": "b"}]))
    with pytest.raises(ValueError, match="no input rows"):
        asyncio.run(ws.bulk_run("fixture-products", csv_text="url\n"))

    async def bg():
        started = await ws.bulk_run("fixture-products", rows=[{"start_url": f"{site}/products.html"}], wait=False)
        assert started["status"] == "running"
        await asyncio.gather(*list(ws._tasks))
        return ws.get_batch(started["batch_id"])

    assert asyncio.run(bg())["status"] == "succeeded"


def test_list_to_detail_workflow(site, settings):
    ws = svc(settings, site)
    ws.create_robot(products_robot(site, max_pages=2))
    ws.create_workflow({"id": "products-with-detail", "name": "Products + detail", "source_robot": "fixture-products",
                        "url_field": "url", "detail_robot": "product-detail", "limit": 5})
    b = asyncio.run(ws.run_workflow("products-with-detail"))
    assert b["kind"] == "workflow" and b["status"] == "succeeded" and b["total"] == 5
    items = b["results"]["datasets"]["items"]
    assert len(items) == 5
    assert items[0]["title"] == "Walnut Desk" and items[0]["sku"] == "WD-100" and items[0]["description"] == "Solid walnut writing desk."
    assert items[4]["title"] == "Birch Lamp" and items[4]["sku"] == "BL-500"  # 5th item comes from page 2
    assert b["results"]["source_run_id"].startswith("run_")
    as_json = json.loads(ws.export_batch(b["batch_id"], "json", "items")[0])
    assert as_json[1]["sku"] == "OS-200"


def test_workflow_needs_existing_robots(site, settings):
    ws = svc(settings, site)
    with pytest.raises(Exception, match="not found"):
        ws.create_workflow({"id": "x", "name": "x", "source_robot": "nope", "detail_robot": "product-detail"})


def test_run_export_csv_and_json(site, settings):
    ws = svc(settings, site)
    run = asyncio.run(ws.run("fixture-products"))
    csv_out, _ = ws.export_run(run["run_id"], "csv")
    assert "Walnut Desk" in csv_out and csv_out.count("\n") == 5
    js, media = ws.export_run(run["run_id"], "json")
    assert media == "application/json" and len(json.loads(js)["products"]) == 4
    with pytest.raises(ValueError):
        ws.export_run(run["run_id"], "xlsx")
    with pytest.raises(KeyError):
        ws.export_run(run["run_id"], "csv", "nope")


def test_google_sheets_export(site, settings):
    ws = svc(settings, site)
    run = asyncio.run(ws.run("fixture-products"))
    with pytest.raises(SheetsNotConfigured):
        asyncio.run(ws.export_to_sheets("sheet123", run_id=run["run_id"]))

    settings.google_service_account = json.dumps({"type": "service_account", "client_email": "bot@x.iam.gserviceaccount.com"})
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers["authorization"]
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"updates": {"updatedRange": "Data!A1:E5"}})

    res = asyncio.run(ws.export_to_sheets("sheet123", "Data", run_id=run["run_id"], token_provider=lambda s: "tok-1",
                                          transport=httpx.MockTransport(handler)))
    assert res == {"ok": True, "rows_written": 4, "updated_range": "Data!A1:E5", "dataset": "products"}
    assert captured["url"].startswith("https://sheets.googleapis.com/v4/spreadsheets/sheet123/values/Data%21A1:append")
    assert captured["auth"] == "Bearer tok-1"
    assert captured["body"]["values"][0] == ["title", "url", "price", "price_value", "in_stock"]
    assert captured["body"]["values"][1][0] == "Walnut Desk"
