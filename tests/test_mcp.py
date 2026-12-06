"""End-to-end: spawn `python -m webscout mcp` over stdio exactly as an agent would."""

import asyncio
import json
import os
import sys

from conftest import products_robot
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def _payload(result):
    sc = getattr(result, "structured_content", None)
    if sc is not None:
        return sc["result"] if isinstance(sc, dict) and set(sc) == {"result"} else sc
    items = [json.loads(c.text) for c in result.content]
    return items[0] if len(items) == 1 else items


async def _session_flow(site, home):
    env = {**os.environ, "WEBSCOUT_HOME": str(home), "WEBSCOUT_MIN_DELAY_MS": "0"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "webscout", "mcp"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = sorted(t.name for t in (await session.list_tools()).tools)
            created = _payload(await session.call_tool("webscout_create_robot", {"robot": products_robot(site)}))
            listed = _payload(await session.call_tool("webscout_list_robots", {}))
            ran = _payload(await session.call_tool("webscout_run_robot", {"robot_id": "fixture-products"}))
            latest = _payload(await session.call_tool("webscout_get_results", {"robot_id": "fixture-products"}))
            bad = _payload(await session.call_tool("webscout_create_robot", {"robot": {"id": "x", "name": "x", "steps": []}}))
            suggested = _payload(await session.call_tool("webscout_suggest_robot", {"url": f"{site}/products.html"}))
            extra = {}
            extra["monitor"] = _payload(await session.call_tool("webscout_create_monitor", {"monitor": {
                "id": "mcp-mon", "robot_id": "fixture-products", "interval": "1h", "key_fields": ["url"]}}))
            extra["check1"] = _payload(await session.call_tool("webscout_check_monitor", {"monitor_id": "mcp-mon"}))
            extra["check2"] = _payload(await session.call_tool("webscout_check_monitor", {"monitor_id": "mcp-mon"}))
            extra["bulk"] = _payload(await session.call_tool("webscout_bulk_run", {
                "robot_id": "fixture-products", "csv": f"url\n{site}/products-2.html", "wait": True}))
            extra["export"] = _payload(await session.call_tool("webscout_export", {"batch_id": extra["bulk"]["batch_id"]}))
            extra["diagnose"] = _payload(await session.call_tool("webscout_diagnose_robot", {"robot_id": "fixture-products"}))
            extra["sheets"] = _payload(await session.call_tool("webscout_export_to_sheets", {
                "spreadsheet_id": "x", "batch_id": extra["bulk"]["batch_id"]}))
            return tools, created, listed, ran, latest, bad, suggested, extra


def test_mcp_stdio_end_to_end(site, tmp_path):
    tools, created, listed, ran, latest, bad, suggested, extra = asyncio.run(_session_flow(site, tmp_path))
    assert tools == sorted([
        "webscout_create_robot", "webscout_get_results", "webscout_get_robot", "webscout_list_robots",
        "webscout_list_runs", "webscout_robot_schema", "webscout_run_robot", "webscout_suggest_robot",
        "webscout_create_monitor", "webscout_list_monitors", "webscout_update_monitor", "webscout_delete_monitor",
        "webscout_check_monitor", "webscout_monitor_changes", "webscout_bulk_run", "webscout_get_batch",
        "webscout_create_workflow", "webscout_list_workflows", "webscout_run_workflow", "webscout_export",
        "webscout_export_to_sheets", "webscout_diagnose_robot", "webscout_repair_robot",
    ])
    assert extra["monitor"]["id"] == "mcp-mon"
    assert extra["check1"]["baseline"] is True and extra["check2"]["summary"] == "no changes"
    assert extra["bulk"]["status"] == "succeeded" and len(extra["bulk"]["results"]["datasets"]["products"]) == 3
    assert extra["export"]["path"].endswith(".csv") and "Birch Lamp" in extra["export"]["preview"]
    assert str(tmp_path) in extra["export"]["path"]
    assert extra["diagnose"]["healthy"] is True
    assert "WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON" in extra["sheets"]["error"]
    assert created["saved"]["id"] == "fixture-products"
    assert listed[0]["id"] == "fixture-products"
    assert ran["status"] == "succeeded" and len(ran["data"]["products"]) == 7
    assert latest["run_id"] == ran["run_id"]
    assert "error" in bad
    assert suggested["items_on_page"] == 4
