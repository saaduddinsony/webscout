"""MCP server (stdio) so AI agents can list, create and run robots and read results."""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from pydantic import ValidationError

from . import __version__
import re

from .llm import LLMNotConfigured
from .models import robot_json_schema
from .policy import PolicyError
from .service import NotFound, Webscout
from .sheets import SheetsNotConfigured

EXPECTED = (NotFound, ValidationError, ValueError, KeyError, PolicyError, LLMNotConfigured, SheetsNotConfigured)

MAX_ROWS = 200

INSTRUCTIONS = """Webscout runs deterministic web robots in a real (headless) browser.
Workflow: webscout_list_robots -> webscout_run_robot -> webscout_get_results.
To make a new robot: webscout_suggest_robot(url) proposes one for a list page; review it, then webscout_create_robot.
Watch for changes: webscout_create_monitor (checks run on the server's schedule; webscout_check_monitor runs one now).
Many URLs: webscout_bulk_run (CSV or rows). List -> detail pages: webscout_create_workflow + webscout_run_workflow.
Broken robot: webscout_diagnose_robot, then webscout_repair_robot (verified selector fixes; LLM optional).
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


def _trim_batch(b: dict[str, Any], max_rows: int = MAX_ROWS) -> dict[str, Any]:
    out = dict(b)
    res = dict(out.get("results") or {})
    if res.get("datasets"):
        res = {**res, **_trim({"data": res["datasets"]}, max_rows)}
        res["datasets"] = res.pop("data")
    out["results"] = res or None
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
            "(fields + pagination), with a preview of the first rows. Does not save anything. "
            "llm_names=true asks the configured LLM (if enabled) for better field names."
        )
    )
    async def webscout_suggest_robot(url: str, llm_names: bool = False) -> dict[str, Any]:
        try:
            return await ws.suggest(url, llm_names)
        except EXPECTED as e:
            return {"error": str(e)}

    # monitors
    @server.tool(
        description=(
            "Create or replace a monitor: run a robot on a schedule and alert on row-level changes. "
            "Fields: robot_id (required), id, name, interval ('15m', '1h', '1d' or seconds; min 60s), inputs, "
            "key_fields (e.g. ['url'] so edits show as 'changed'), datasets, ignore_fields, webhook_url, "
            "email_to (needs server SMTP config), notify_on ('changes'|'always'|'never'), enabled. "
            "The first check saves a baseline."
        )
    )
    def webscout_create_monitor(monitor: dict[str, Any] | str) -> dict[str, Any]:
        try:
            return ws.create_monitor(json.loads(monitor) if isinstance(monitor, str) else monitor)
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(description="List monitors with schedule and last check status.")
    def webscout_list_monitors() -> list[dict[str, Any]]:
        return ws.list_monitors()

    @server.tool(description="Update a monitor (e.g. {\"enabled\": false} to pause, or a new interval/webhook).")
    def webscout_update_monitor(monitor_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        try:
            return ws.update_monitor(monitor_id, changes)
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(description="Delete a monitor and its change history (robots and runs are kept).")
    def webscout_delete_monitor(monitor_id: str) -> dict[str, Any]:
        try:
            ws.delete_monitor(monitor_id)
            return {"deleted": monitor_id}
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(description="Run a monitor's check now: run the robot, diff against the last snapshot, send alerts if configured.")
    async def webscout_check_monitor(monitor_id: str) -> dict[str, Any]:
        try:
            return await ws.check_monitor(monitor_id)
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(description="Recorded changes for a monitor (newest first): added / removed / changed rows.")
    def webscout_monitor_changes(monitor_id: str, limit: int = 10) -> list[dict[str, Any]] | dict[str, Any]:
        try:
            return ws.list_changes(monitor_id, limit)
        except EXPECTED as e:
            return {"error": str(e)}

    # bulk + workflows
    @server.tool(
        description=(
            "Run a robot once per input row. Pass rows (list of {input: value}) or csv text with a header "
            "(a 'url' column feeds start_url). wait=false returns a batch_id at once; poll webscout_get_batch."
        )
    )
    async def webscout_bulk_run(robot_id: str, rows: list[dict[str, str]] | None = None, csv: str | None = None,
                                wait: bool = False) -> dict[str, Any]:
        try:
            res = await ws.bulk_run(robot_id, rows, csv, wait)
            return _trim_batch(res) if wait else res
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(description="Status and merged results of a bulk run or workflow run (lists capped at 200 rows).")
    def webscout_get_batch(batch_id: str) -> dict[str, Any]:
        try:
            return _trim_batch(ws.get_batch(batch_id))
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(
        description=(
            "Create or replace a list-to-detail workflow: {id, name, source_robot, source_inputs, source_dataset, "
            "url_field (default 'url'), detail_robot, detail_input (default 'start_url'), limit}. Each source row "
            "is merged with what the detail robot extracts from its URL."
        )
    )
    def webscout_create_workflow(workflow: dict[str, Any] | str) -> dict[str, Any]:
        try:
            return ws.create_workflow(json.loads(workflow) if isinstance(workflow, str) else workflow)
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(description="List saved workflows.")
    def webscout_list_workflows() -> list[dict[str, Any]]:
        return ws.list_workflows()

    @server.tool(description="Run a workflow. wait=false returns a batch_id; poll webscout_get_batch.")
    async def webscout_run_workflow(workflow_id: str, wait: bool = True) -> dict[str, Any]:
        try:
            res = await ws.run_workflow(workflow_id, wait)
            return _trim_batch(res) if wait else res
        except EXPECTED as e:
            return {"error": str(e)}

    # exports
    @server.tool(
        description=(
            "Export a run (run_id) or batch (batch_id) to CSV or JSON. Writes the file under "
            "$WEBSCOUT_HOME/exports/ and returns its path plus the first lines."
        )
    )
    def webscout_export(run_id: str | None = None, batch_id: str | None = None, format: str = "csv",
                        dataset: str | None = None) -> dict[str, Any]:
        try:
            if run_id:
                content, _ = ws.export_run(run_id, format, dataset)
                ref = run_id
            elif batch_id:
                content, _ = ws.export_batch(batch_id, format, dataset)
                ref = batch_id
            else:
                return {"error": "pass run_id or batch_id"}
        except EXPECTED as e:
            return {"error": str(e)}
        out_dir = ws.settings.home / "exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{ref}{'-' + dataset if dataset else ''}.{format}")
        path = out_dir / name
        path.write_text(content, encoding="utf-8")
        return {"path": str(path), "bytes": len(content.encode()), "preview": "\n".join(content.splitlines()[:6])}

    @server.tool(
        description=(
            "Append a run's or batch's rows to a Google Sheet. Requires the server to have "
            "WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON set and the sheet shared with that service account."
        )
    )
    async def webscout_export_to_sheets(spreadsheet_id: str, sheet: str = "Sheet1", run_id: str | None = None,
                                        batch_id: str | None = None, dataset: str | None = None) -> dict[str, Any]:
        try:
            return await ws.export_to_sheets(spreadsheet_id, sheet, run_id=run_id, batch_id=batch_id, dataset=dataset)
        except (*EXPECTED, RuntimeError) as e:
            return {"error": str(e)}

    # diagnose / repair
    @server.tool(description="Replay a robot's navigation and check every extract selector on the live page. No LLM needed.")
    async def webscout_diagnose_robot(robot_id: str, inputs: dict[str, str] | None = None) -> dict[str, Any]:
        try:
            return await ws.diagnose_robot(robot_id, inputs or {})
        except EXPECTED as e:
            return {"error": str(e)}

    @server.tool(
        description=(
            "Find replacement selectors for broken ones and verify them on the live page. Uses the configured "
            "LLM when enabled (local model or your key); broken list selectors can be repaired without it. "
            "apply=true saves the patched robot (old selectors stay as fallbacks)."
        )
    )
    async def webscout_repair_robot(robot_id: str, inputs: dict[str, str] | None = None, apply: bool = False) -> dict[str, Any]:
        try:
            return await ws.repair_robot(robot_id, inputs or {}, apply)
        except EXPECTED as e:
            return {"error": str(e)}

    return server


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    build_server().run("stdio")


if __name__ == "__main__":
    main()
