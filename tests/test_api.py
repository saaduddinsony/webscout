from conftest import products_robot
from fastapi.testclient import TestClient

from webscout.api import create_app
from webscout.service import Webscout


def client(settings):
    return TestClient(create_app(Webscout(settings)))


def test_create_list_run_fetch(site, settings):
    c = client(settings)
    assert c.get("/health").json()["ok"] is True
    r = c.post("/robots", json=products_robot(site))
    assert r.status_code == 201, r.text
    assert [x["id"] for x in c.get("/robots").json()] == ["fixture-products"]
    run = c.post("/robots/fixture-products/runs", json={"inputs": {}}).json()
    assert run["status"] == "succeeded" and len(run["data"]["products"]) == 7
    got = c.get(f"/runs/{run['run_id']}").json()
    assert got["data"]["products"][0]["title"] == "Walnut Desk"
    latest = c.get("/robots/fixture-products/latest").json()
    assert latest["run_id"] == run["run_id"]
    runs = c.get("/robots/fixture-products/runs").json()
    assert runs[0]["status"] == "succeeded" and "data" not in runs[0]


def test_validation_and_404(settings):
    c = client(settings)
    assert c.post("/robots", json={"id": "x", "name": "x", "steps": []}).status_code == 422
    assert c.get("/robots/nope").status_code == 404
    assert c.post("/robots/nope/runs", json={}).status_code == 404
    assert c.get("/runs/run_missing").status_code == 404


def test_token_auth(settings):
    settings.api_token = "s3cret"
    c = client(settings)
    assert c.get("/health").status_code == 200
    assert c.get("/robots").status_code == 401
    assert c.get("/robots", headers={"Authorization": "Bearer s3cret"}).status_code == 200


def test_suggest_and_convert_endpoints(site, settings):
    c = client(settings)
    s = c.post("/suggest", json={"url": f"{site}/products.html"}).json()
    assert s["items_on_page"] == 4
    conv = c.post("/convert/codegen", json={"script": 'page.goto("https://a.example.com/")\npage.locator("#b").click()'}).json()
    assert conv["robot"]["steps"][1] == {"action": "click", "selector": "#b"}
    assert c.post("/suggest", json={"url": f"{site}/private/secret.html"}).status_code == 400


def test_m4_m6_endpoints(site, settings, webhook_sink):
    from conftest import detail_robot

    hook_url, received = webhook_sink
    c = client(settings)
    robot = products_robot(site, max_pages=1)
    assert c.post("/robots", json=robot).status_code == 201
    assert c.post("/robots", json=detail_robot(site)).status_code == 201

    # monitors
    m = c.post("/monitors", json={"id": "m1", "robot_id": "fixture-products", "interval": "1h", "key_fields": ["url"],
                                  "webhook_url": hook_url, "notify_on": "always"})
    assert m.status_code == 201, m.text
    assert c.post("/monitors", json={"robot_id": "fixture-products", "interval": "5s"}).status_code == 400
    first = c.post("/monitors/m1/check").json()
    assert first["baseline"] is True
    second = c.post("/monitors/m1/check").json()
    assert second["summary"] == "no changes" and second["alerts"][0]["ok"] is True  # notify_on=always
    assert received[-1]["body"]["event"] == "monitor.checked"
    assert c.patch("/monitors/m1", json={"enabled": False}).json()["enabled"] is False
    assert c.get("/monitors").json()[0]["id"] == "m1"
    assert c.get("/monitors/m1/changes").json() == []

    # bulk + export
    b = c.post("/robots/fixture-products/bulk", json={"csv": f"url\n{site}/products.html\n{site}/products-2.html"}).json()
    assert b["status"] == "succeeded" and len(b["results"]["datasets"]["products"]) == 7
    exp = c.get(f"/batches/{b['batch_id']}/export?format=csv")
    assert exp.status_code == 200 and exp.headers["content-type"].startswith("text/csv")
    assert "attachment" in exp.headers["content-disposition"] and "Maple Chair" in exp.text
    run_id = b["results"]["runs"][0]["run_id"]
    assert c.get(f"/runs/{run_id}/export?format=json").json()["products"][0]["title"] == "Walnut Desk"
    assert c.post(f"/runs/{run_id}/sheets", json={"spreadsheet_id": "x"}).status_code == 409  # not configured

    # workflows
    assert c.post("/workflows", json={"id": "wf", "name": "wf", "source_robot": "fixture-products",
                                      "detail_robot": "product-detail", "limit": 2}).status_code == 201
    w = c.post("/workflows/wf/runs", json={"wait": True}).json()
    assert w["status"] == "succeeded" and w["results"]["datasets"]["items"][1]["sku"] == "OS-200"

    # diagnose / repair / status
    assert c.post("/robots/fixture-products/diagnose", json={}).json()["healthy"] is True
    rep = c.post("/robots/fixture-products/repair", json={}).json()
    assert rep["fixes"] == [] and rep["patched_robot"] is None
    st = c.get("/status").json()
    assert st["llm"] is False and st["email_alerts"] is False and st["scheduler"] is False

    # UI
    assert c.get("/", follow_redirects=False).headers["location"] == "/ui"
    ui = c.get("/ui")
    assert ui.status_code == 200 and "<title>Webscout</title>" in ui.text
    assert "default-src 'self'" in ui.headers["content-security-policy"]
