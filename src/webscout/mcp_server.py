"""MCP server (stdio) so AI agents can list, create and run robots and read results."""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from pydantic import ValidationError

from . import __version__
from .models import robot_json_schema
from .policy import PolicyError
from .recorder import suggest
from .service import NotFound, Webscout

MAX_ROWS = 200

INSTRUCTIONS = """Webscout runs deterministic web robots in a real (headless) browser.
Workflow: webscout_list_robots -> webscout_run_robot -> webscout_get_results.
To make a new robot: webscout_suggest_robot(url) proposes one for a list page; review it, then webscout_create_robot.
Rules enforced by the server: robots only visit their allowed_domains, robots.txt is respected, page loads are
rate limited, and CAPTCHAs/bot challenges are never solved (the run stops with status 'blocked').
Only automate sites whose terms allow it."""


def _trim(result: dict[str, Any], max_rows: int = MAX_ROWS) -> dict[str, Any]:
    out = dict(result)
    data = {}
    for k, v in (result.get("data") or {}).items():
        if isinstance(v, list) and len(v) > max_rows:
            data[k] = v[:max_rows]
            out.setdefault("truncated", {})[k] = f"showing {max_rows} of {len(v)} rows; use the REST API for all"
        else:
            data[k] = v
    out["data"] = data
    if "log" in out and isinstance(out["log"], list) and len(out["log"]) > 30:
        out["log"] = out["log"][-30:]
    return out


def build_server(service: Webscout | None = None) -> MCPServer:
    ws = service or Webscout()
    server = MCPServer(name="webscout", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(description="List saved robots with their ids, allowed domains and default inputs.")
    def webscout_list_robots() -> list[dict[str, Any]]:
        return ws.list_robots()

    @server.tool(description="Get a saved robot's full JSON definition.")
    def webscout_get_robot(robot_id: str) -> dict[str, Any]:
        try:
            return ws.get_robot(robot_id)
        except NotFound as e:
            return {"error": str(e)}

    @server.tool(
        description=(
            "Create or replace a robot from a JSON definition (object or JSON string). "
            "Call webscout_robot_schema for the format. Steps: goto, click, fill, press, select, wait, scroll, "
            "extract_list (item_selector + fields + optional paginate), extract_fields, screenshot. "
            "Secrets: use fill.value_env with a WEBSCOUT_SECRET_* environment variable, never literal passwords."
        )
    )
    def webscout_create_robot(robot: dict[str, Any] | str) -> dict[str, Any]:
        try:
            definition = json.loads(robot) if isinstance(robot, str) else robot
            return {"saved": ws.create_robot(definition)}
        except (ValidationError, ValueError) as e:
            return {"error": f"invalid robot: {e}"}

    @server.tool(description="JSON Schema for robot definitions.")
    def webscout_robot_schema() -> dict[str, Any]:
        return robot_json_schema()

    @server.tool(
        description=(
            "Run a saved robot now and return its data (lists are capped at 200 rows). "
            "inputs override the robot's default {{placeholders}}, e.g. {\"start_url\": \"https://...\"}."
        )
    )
    async def webscout_run_robot(robot_id: str, inputs: dict[str, str] | None = None) -> dict[str, Any]:
        try:
            return _trim(await ws.run(robot_id, inputs or {}))
        except NotFound as e:
            return {"error": str(e)}

    @server.tool(description="Fetch a run by run_id, or the latest successful run of a robot by robot_id.")
    def webscout_get_results(run_id: str | None = None, robot_id: str | None = None) -> dict[str, Any]:
        try:
            if run_id:
                return _trim(ws.get_run(run_id))
            if robot_id:
                return _trim(ws.latest_result(robot_id))
            return {"error": "pass run_id or robot_id"}
        except NotFound as e:
            return {"error": str(e)}

    @server.tool(description="Recent runs of a robot (status, timing, errors; no data).")
    def webscout_list_runs(robot_id: str, limit: int = 10) -> list[dict[str, Any]] | dict[str, Any]:
        try:
            return ws.list_runs(robot_id, limit)
        except NotFound as e:
            return {"error": str(e)}

    @server.tool(
        description=(
            "Load one page headless and propose a robot that extracts its main repeating list "
            "(fields + pagination), with a preview of the first rows. Does not save anything."
        )
    )
    async def webscout_suggest_robot(url: str) -> dict[str, Any]:
        try:
            return await suggest(url, ws.settings)
        except (PolicyError, ValueError) as e:
            return {"error": str(e)}

    return server


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    build_server().run("stdio")


if __name__ == "__main__":
    main()
