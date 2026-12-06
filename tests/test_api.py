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
