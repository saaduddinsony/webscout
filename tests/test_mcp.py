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
            return tools, created, listed, ran, latest, bad, suggested


def test_mcp_stdio_end_to_end(site, tmp_path):
    tools, created, listed, ran, latest, bad, suggested = asyncio.run(_session_flow(site, tmp_path))
    assert tools == [
        "webscout_create_robot",
        "webscout_get_results",
        "webscout_get_robot",
        "webscout_list_robots",
        "webscout_list_runs",
        "webscout_robot_schema",
        "webscout_run_robot",
        "webscout_suggest_robot",
    ]
    assert created["saved"]["id"] == "fixture-products"
    assert listed[0]["id"] == "fixture-products"
    assert ran["status"] == "succeeded" and len(ran["data"]["products"]) == 7
    assert latest["run_id"] == ran["run_id"]
    assert "error" in bad
    assert suggested["items_on_page"] == 4
