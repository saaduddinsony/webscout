import asyncio

from conftest import products_robot

from webscout.service import Webscout


def broken_robot(site):
    r = products_robot(site, max_pages=1)
    r["id"] = "redesigned"
    r["inputs"] = {"start_url": f"{site}/products-v2.html"}
    r["steps"][1].pop("paginate")
    return r


def llm_on(settings, fake_llm):
    settings.llm_enabled = True
    settings.llm_base_url = fake_llm.base_url
    settings.llm_model = "local-test-model"
    settings.llm_api_key = "user-own-key"


def test_diagnose_reports_broken_selectors_without_llm(site, settings):
    ws = Webscout(settings)
    ws.create_robot(products_robot(site, max_pages=1))
    ok = asyncio.run(ws.diagnose_robot("fixture-products"))
    assert ok["healthy"] is True and ok["issues"] == []
    ws.create_robot(broken_robot(site))
    bad = asyncio.run(ws.diagnose_robot("redesigned"))
    assert bad["healthy"] is False
    assert bad["issues"][0]["kind"] == "item_selector" and bad["issues"][0]["matches"] == 0


def test_repair_without_llm_fixes_list_selector_only(site, settings):
    ws = Webscout(settings)
    ws.create_robot(broken_robot(site))
    res = asyncio.run(ws.repair_robot("redesigned"))
    assert res["llm_used"] is False
    item_fix = res["fixes"][0]
    assert item_fix["kind"] == "item_selector" and item_fix["verified_matches"] == 4
    assert {i["field"] for i in res["unresolved"]} == {"title", "url", "price", "price_value", "in_stock"}
    assert "LLM helpers are off" in res["note"]
    assert res["applied"] is False


def test_repair_with_llm_verifies_and_applies(site, settings, fake_llm):
    llm_on(settings, fake_llm)
    fake_llm.rules = [
        ('"broken_selector": "h3 a"', {"selectors": [".does-not-exist", "a.tile-link"]}),  # first one gets rejected
        ('"broken_selector": ".price"', {"selectors": ["span.cost"]}),
        ('"broken_selector": ".availability"', {"selectors": ["em.stock"]}),
    ]
    ws = Webscout(settings)
    ws.create_robot(broken_robot(site))
    res = asyncio.run(ws.repair_robot("redesigned", apply=True))
    assert res["llm_used"] is True and res["unresolved"] == [] and res["applied"] is True
    by_field = {f.get("field"): f for f in res["fixes"]}
    assert by_field["title"]["new"] == "a.tile-link" and by_field["title"]["sample_value"] == "Walnut Desk"
    assert by_field["price_value"]["sample_value"] == 249.0
    assert by_field["in_stock"]["new"] == "em.stock"
    # old selectors are kept as fallbacks
    saved = ws.get_robot("redesigned")["definition"]["steps"][1]
    assert saved["fields"]["price"]["selector"] == ["span.cost", ".price"]
    run = asyncio.run(ws.run("redesigned"))
    assert run["status"] == "succeeded" and run["data"]["products"][0] == {
        "title": "Walnut Desk", "url": f"{site}/desk.html", "price": "£249.00", "price_value": 249.0, "in_stock": "In stock"}
    assert fake_llm.requests[0]["auth"] == "Bearer user-own-key"
    assert fake_llm.requests[0]["body"]["model"] == "local-test-model"


def test_unverifiable_llm_proposals_are_rejected(site, settings, fake_llm):
    llm_on(settings, fake_llm)
    fake_llm.rules = [("broken_selector", {"selectors": [".nope", "#also-nope"]})]
    ws = Webscout(settings)
    ws.create_robot(broken_robot(site))
    res = asyncio.run(ws.repair_robot("redesigned", apply=True))
    assert [f["kind"] for f in res["fixes"]] == ["item_selector"]  # heuristic still fixes the list
    assert len(res["unresolved"]) == 5


def test_suggest_with_llm_field_names(site, settings, fake_llm):
    ws = Webscout(settings)
    plain = asyncio.run(ws.suggest(f"{site}/products.html", llm_names=True))
    assert "LLM helpers are off" in plain["llm_note"]
    llm_on(settings, fake_llm)
    fields = list(plain["robot"]["steps"][1]["fields"])
    fake_llm.rules = [("sample_rows", {"names": {f: ("Product Price!" if f == "price" else f) for f in fields}})]
    res = asyncio.run(Webscout(settings).suggest(f"{site}/products.html", llm_names=True))
    assert res["llm_renamed"] == {"price": "product_price"}
    assert res["preview"][0]["product_price"] == "£249.00"
    assert "product_price" in res["robot"]["steps"][1]["fields"]
