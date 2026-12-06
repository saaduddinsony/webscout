"""Shared service used by the CLI, REST API and MCP server."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

from . import alerts, export, sheets
from .config import Settings
from .diff import diff as diff_snapshots
from .diff import snapshot as make_snapshot
from .diff import summarize
from .llm import LLM
from .models import MonitorSpec, Robot, Workflow
from .policy import RateLimiter, RobotsCache
from .recorder import suggest as suggest_robot
from .repair import diagnose, repair
from .runner import run_robot
from .storage import Storage, new_run_id, now_iso

log = logging.getLogger("webscout")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class NotFound(Exception):
    pass


class Webscout:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings.from_env()
        self.storage = Storage(self.settings.resolved_db_path())
        self.robots_cache = RobotsCache(self.settings)
        self.limiter = RateLimiter()
        self._sem = asyncio.Semaphore(max(1, self.settings.max_concurrency))
        self._tasks: set[asyncio.Task] = set()
        self._scheduler: asyncio.Task | None = None
        self._monitor_locks: dict[str, asyncio.Lock] = {}
        self.llm = LLM(self.settings)

    # robots
    def create_robot(self, definition: dict[str, Any]) -> dict[str, Any]:
        robot = Robot.model_validate(definition)
        self.storage.save_robot(robot.id, robot.name, robot.model_dump(mode="json", exclude_none=True))
        return self.storage.get_robot(robot.id)  # type: ignore[return-value]

    def list_robots(self) -> list[dict[str, Any]]:
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "description": r["definition"].get("description", ""),
                "allowed_domains": r["definition"].get("allowed_domains", []),
                "inputs": r["definition"].get("inputs", {}),
                "updated_at": r["updated_at"],
            }
            for r in self.storage.list_robots()
        ]

    def get_robot(self, robot_id: str) -> dict[str, Any]:
        r = self.storage.get_robot(robot_id)
        if not r:
            raise NotFound(f"robot '{robot_id}' not found")
        return r

    def delete_robot(self, robot_id: str) -> None:
        if not self.storage.delete_robot(robot_id):
            raise NotFound(f"robot '{robot_id}' not found")

    # runs
    def _robot(self, robot_id: str) -> Robot:
        return Robot.model_validate(self.get_robot(robot_id)["definition"])

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def run(self, robot_id: str, inputs: dict[str, str] | None = None, run_id: str | None = None,
                  batch_id: str | None = None) -> dict[str, Any]:
        robot = self._robot(robot_id)
        run_id = run_id or new_run_id()
        self.storage.create_run(run_id, robot.id, {**robot.inputs, **(inputs or {})}, batch_id)
        async with self._sem:
            result = await run_robot(robot, inputs, self.settings, run_id, self.robots_cache, self.limiter)
        self.storage.finish_run(run_id, result)
        return result

    def start_run(self, robot_id: str, inputs: dict[str, str] | None = None) -> str:
        """Start a run in the background and return its id immediately."""
        self.get_robot(robot_id)
        run_id = new_run_id()
        task = asyncio.create_task(self.run(robot_id, inputs, run_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return run_id

    async def run_definition(self, definition: dict[str, Any], inputs: dict[str, str] | None = None) -> dict[str, Any]:
        """Run an unsaved robot (CLI / one-off)."""
        robot = Robot.model_validate(definition)
        async with self._sem:
            return await run_robot(robot, inputs, self.settings, None, self.robots_cache, self.limiter)

    def get_run(self, run_id: str) -> dict[str, Any]:
        r = self.storage.get_run(run_id)
        if not r:
            raise NotFound(f"run '{run_id}' not found")
        return r

    def list_runs(self, robot_id: str, limit: int = 20) -> list[dict[str, Any]]:
        self.get_robot(robot_id)
        return self.storage.list_runs(robot_id, limit)

    def recent_runs(self, limit: int = 30, robot_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        names = {r["id"]: r["name"] for r in self.storage.list_robots()}
        out = self.storage.recent_runs(max(1, min(limit, 200)), robot_id, status)
        for r in out:
            r["robot_name"] = names.get(r["robot_id"], r["robot_id"])
        return out

    def overview(self, since: str | None = None, days: int = 7, tz_offset_minutes: int = 0) -> dict[str, Any]:
        """Everything the dashboard's first screen needs in one call."""
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        since = since or now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        robots = self.storage.list_robots()
        monitors = self.storage.list_monitors()
        today = self.storage.recent_runs(1000, since=since)
        tz = timezone(timedelta(minutes=tz_offset_minutes))
        local_midnight = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        week = self.storage.run_counts_by_day((local_midnight - timedelta(days=days - 1)).astimezone(timezone.utc).isoformat(), tz_offset_minutes)
        last = self.storage.last_run_by_robot()
        names = {r["id"]: r["name"] for r in robots}
        recent = self.storage.recent_runs(8)
        for r in recent:
            r["robot_name"] = names.get(r["robot_id"], r["robot_id"])
        return {
            "stats": {
                "robots": len(robots),
                "runs_today": len(today),
                "runs_today_failed": sum(1 for r in today if r["status"] in ("failed", "blocked")),
                "rows_today": sum(r["rows"] for r in today),
                "monitors_active": sum(1 for m in monitors if m["enabled"]),
                "monitors_total": len(monitors),
            },
            "by_day": week,
            "recent_runs": recent,
            "last_run_by_robot": last,
        }

    def latest_result(self, robot_id: str) -> dict[str, Any]:
        self.get_robot(robot_id)
        r = self.storage.latest_successful_run(robot_id)
        if not r:
            raise NotFound(f"robot '{robot_id}' has no successful runs yet")
        return r

    # exports
    def export_run(self, run_id: str, fmt: str = "csv", dataset: str | None = None) -> tuple[str, str]:
        run = self.get_run(run_id)
        return self._export(run.get("data") or {}, fmt, dataset)

    def export_batch(self, batch_id: str, fmt: str = "csv", dataset: str | None = None) -> tuple[str, str]:
        b = self.get_batch(batch_id)
        return self._export((b.get("results") or {}).get("datasets", {}), fmt, dataset)

    @staticmethod
    def _export(data: dict[str, Any], fmt: str, dataset: str | None) -> tuple[str, str]:
        if fmt == "json":
            if dataset:
                return export.to_json(export.pick_rows(data, dataset)[1]), "application/json"
            return export.to_json({k: v for k, v in data.items() if not k.startswith("_")}), "application/json"
        if fmt == "csv":
            return export.rows_to_csv(export.pick_rows(data, dataset)[1]), "text/csv"
        raise ValueError("format must be csv or json")

    async def export_to_sheets(self, spreadsheet_id: str, sheet: str = "Sheet1", run_id: str | None = None,
                               batch_id: str | None = None, dataset: str | None = None, header: bool = True,
                               **kw: Any) -> dict[str, Any]:
        if run_id:
            data = self.get_run(run_id).get("data") or {}
        elif batch_id:
            data = (self.get_batch(batch_id).get("results") or {}).get("datasets", {})
        else:
            raise ValueError("pass run_id or batch_id")
        name, rows = export.pick_rows(data, dataset)
        res = await sheets.append_rows(self.settings, spreadsheet_id, sheet, rows, header=header, **kw)
        return {**res, "dataset": name}

    # monitors (M4)
    def create_monitor(self, spec: dict[str, Any]) -> dict[str, Any]:
        m = MonitorSpec.model_validate(spec)
        self.get_robot(m.robot_id)
        interval = m.interval_seconds()
        if interval < self.settings.min_monitor_interval_seconds:
            raise ValueError(f"interval must be at least {self.settings.min_monitor_interval_seconds}s")
        mid = m.id or _new_id("mon")
        existing = self.storage.get_monitor(mid)
        config = m.model_dump(mode="json", exclude={"id"})
        self.storage.save_monitor({
            "id": mid, "robot_id": m.robot_id, "name": m.name or f"{m.robot_id} monitor", "config": config,
            "enabled": m.enabled, "interval_seconds": interval,
            "next_run_at": existing["next_run_at"] if existing else time.time(),
        })
        return self.get_monitor(mid)

    def get_monitor(self, monitor_id: str) -> dict[str, Any]:
        m = self.storage.get_monitor(monitor_id)
        if not m:
            raise NotFound(f"monitor '{monitor_id}' not found")
        m.pop("_snapshot", None)
        return m

    def list_monitors(self) -> list[dict[str, Any]]:
        out = []
        for m in self.storage.list_monitors():
            m.pop("_snapshot", None)
            out.append(m)
        return out

    def update_monitor(self, monitor_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        m = self.get_monitor(monitor_id)
        spec = {**m["config"], **changes, "id": monitor_id}
        return self.create_monitor(spec)

    def delete_monitor(self, monitor_id: str) -> None:
        if not self.storage.delete_monitor(monitor_id):
            raise NotFound(f"monitor '{monitor_id}' not found")

    def list_changes(self, monitor_id: str, limit: int = 20) -> list[dict[str, Any]]:
        self.get_monitor(monitor_id)
        return self.storage.list_changes(monitor_id, limit)

    async def check_monitor(self, monitor_id: str) -> dict[str, Any]:
        """Run the monitor's robot now, diff against the last snapshot, and alert on changes.

        Checks of the same monitor are serialised, so a manual check and a scheduled one never race on the snapshot.
        """
        async with self._monitor_locks.setdefault(monitor_id, asyncio.Lock()):
            return await self._check_monitor(monitor_id)

    async def _check_monitor(self, monitor_id: str) -> dict[str, Any]:
        m = self.storage.get_monitor(monitor_id)
        if not m:
            raise NotFound(f"monitor '{monitor_id}' not found")
        cfg = MonitorSpec.model_validate({**m["config"], "id": monitor_id})
        result = await self.run(m["robot_id"], cfg.inputs)
        out: dict[str, Any] = {"monitor_id": monitor_id, "run_id": result["run_id"], "status": result["status"],
                               "error": result["error"], "baseline": False, "changes": None, "alerts": []}
        if result["status"] != "succeeded":
            self.storage.update_monitor_after_check(monitor_id, result["run_id"], result["status"], result["error"], None)
            return out
        new_snap = make_snapshot(result["data"], cfg.datasets, cfg.ignore_fields)
        old_snap = m["_snapshot"]
        self.storage.update_monitor_after_check(monitor_id, result["run_id"], "succeeded", None, new_snap)
        if old_snap is None:
            out["baseline"] = True
            out["summary"] = "baseline saved"
            return out
        d = diff_snapshots(old_snap, new_snap, cfg.key_fields)
        summary = summarize(d)
        out["summary"] = summary
        out["changes"] = d
        if d["has_changes"]:
            out["change_id"] = self.storage.add_change(monitor_id, result["run_id"], summary, d)
        should_alert = cfg.notify_on == "always" or (cfg.notify_on == "changes" and d["has_changes"])
        if should_alert:
            out["alerts"] = await self._alert(m, cfg, summary, d, result["run_id"])
            if out.get("change_id"):
                self.storage.set_change_alerts(out["change_id"], out["alerts"])
        return out

    async def _alert(self, m: dict[str, Any], cfg: MonitorSpec, summary: str, d: dict[str, Any], run_id: str) -> list[dict[str, Any]]:
        sent = []
        payload = {"event": "monitor.changed" if d["has_changes"] else "monitor.checked", "monitor_id": m["id"],
                   "monitor_name": m["name"], "robot_id": m["robot_id"], "run_id": run_id, "summary": summary,
                   "counts": d["counts"], "changes": d["datasets"], "detected_at": now_iso()}
        if cfg.webhook_url:
            sent.append(await alerts.send_webhook(cfg.webhook_url, payload, self.settings,
                                                  transport=getattr(self, "webhook_transport", None)))
        if cfg.email_to:
            sent.append(await alerts.send_email(cfg.email_to, f"[Webscout] {m['name']}: {summary}",
                                                alerts.email_body(m, summary, d, run_id), self.settings))
        return sent

    async def scheduler_tick(self) -> list[str]:
        due = self.storage.claim_due_monitors(time.time())
        for mid in due:
            self._spawn(self._safe_check(mid))
        return due

    async def _safe_check(self, monitor_id: str) -> None:
        try:
            await self.check_monitor(monitor_id)
        except Exception:  # keep the scheduler alive
            log.exception("monitor %s failed", monitor_id)

    async def _scheduler_loop(self) -> None:
        while True:
            try:
                await self.scheduler_tick()
            except Exception:
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.settings.scheduler_tick_seconds)

    def start_scheduler(self) -> None:
        if self._scheduler is None or self._scheduler.done():
            self._scheduler = asyncio.create_task(self._scheduler_loop())

    async def stop_scheduler(self) -> None:
        if self._scheduler:
            self._scheduler.cancel()
            try:
                await self._scheduler
            except asyncio.CancelledError:
                pass
            self._scheduler = None

    # bulk runs (M5)
    def _bulk_rows(self, robot: Robot, rows: list[dict[str, str]] | None, csv_text: str | None) -> list[dict[str, str]]:
        if csv_text:
            rows = export.parse_csv_inputs(csv_text)
        rows = [{str(k): str(v) for k, v in r.items()} for r in (rows or [])]
        if not rows:
            raise ValueError("no input rows")
        if len(rows) > self.settings.max_bulk_rows:
            raise ValueError(f"too many rows ({len(rows)}); limit is WEBSCOUT_MAX_BULK_ROWS={self.settings.max_bulk_rows}")
        for r in rows:  # a plain "url" column feeds start_url
            if "url" in r and "start_url" not in r and "start_url" in robot.inputs:
                r["start_url"] = r.pop("url")
        return rows

    async def bulk_run(self, robot_id: str, rows: list[dict[str, str]] | None = None, csv_text: str | None = None,
                       wait: bool = True) -> dict[str, Any]:
        robot = self._robot(robot_id)
        rows = self._bulk_rows(robot, rows, csv_text)
        batch_id = _new_id("bulk")
        self.storage.create_batch(batch_id, "bulk", robot_id, len(rows))
        task = self._spawn(self._run_batch(batch_id, robot_id, rows))
        if wait:
            await task
            return self.get_batch(batch_id)
        return {"batch_id": batch_id, "status": "running", "total": len(rows)}

    async def _run_batch(self, batch_id: str, robot_id: str, rows: list[dict[str, str]],
                         base_rows: list[dict[str, Any]] | None = None, extra: dict[str, Any] | None = None) -> None:
        done = failed = 0
        runs: list[dict[str, Any]] = [None] * len(rows)  # type: ignore[list-item]
        merged: dict[str, list[dict[str, Any]]] = {}
        lock = asyncio.Lock()

        async def one(i: int, inputs: dict[str, str]) -> None:
            nonlocal done, failed
            res = await self.run(robot_id, inputs, batch_id=batch_id)
            async with lock:
                runs[i] = {"index": i, "run_id": res["run_id"], "status": res["status"], "error": res["error"], "inputs": inputs}
                if res["status"] == "succeeded":
                    done += 1
                else:
                    failed += 1
                self.storage.update_batch(batch_id, done=done, failed=failed)
            res["_index"] = i
            results[i] = res

        results: list[dict[str, Any] | None] = [None] * len(rows)
        try:
            await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
            for i, res in enumerate(results):
                if not res or res["status"] != "succeeded":
                    continue
                if base_rows is not None:  # workflow: merge detail data into the source row
                    row = dict(base_rows[i])
                    for name, value in res["data"].items():
                        if name.startswith("_"):
                            continue
                        if isinstance(value, dict):
                            for k, v in value.items():
                                row[k if k not in row else f"detail_{k}"] = v
                        else:
                            row[name] = value
                    merged.setdefault("items", []).append(row)
                    continue
                for name, value in res["data"].items():
                    if name.startswith("_"):
                        continue
                    vals = value if isinstance(value, list) else [value]
                    for v in vals:
                        merged.setdefault(name, []).append({**(v if isinstance(v, dict) else {"value": v}),
                                                            "_input_row": i})
            status = "succeeded" if failed == 0 else ("failed" if done == 0 else "partial")
            self.storage.update_batch(batch_id, status=status, finished_at=now_iso(),
                                      results={"datasets": merged, "runs": runs, **(extra or {})})
        except Exception as e:
            self.storage.update_batch(batch_id, status="failed", error=f"{type(e).__name__}: {e}", finished_at=now_iso(),
                                      results={"datasets": merged, "runs": [r for r in runs if r], **(extra or {})})

    def get_batch(self, batch_id: str, include_results: bool = True) -> dict[str, Any]:
        b = self.storage.get_batch(batch_id, include_results)
        if not b:
            raise NotFound(f"batch '{batch_id}' not found")
        return b

    # workflows (M5)
    def create_workflow(self, definition: dict[str, Any]) -> dict[str, Any]:
        wf = Workflow.model_validate(definition)
        self.get_robot(wf.source_robot)
        self.get_robot(wf.detail_robot)
        self.storage.save_workflow(wf.id, wf.name, wf.model_dump(mode="json", exclude_none=True))
        return self.get_workflow(wf.id)

    def get_workflow(self, wid: str) -> dict[str, Any]:
        w = self.storage.get_workflow(wid)
        if not w:
            raise NotFound(f"workflow '{wid}' not found")
        return w

    def list_workflows(self) -> list[dict[str, Any]]:
        return self.storage.list_workflows()

    def delete_workflow(self, wid: str) -> None:
        if not self.storage.delete_workflow(wid):
            raise NotFound(f"workflow '{wid}' not found")

    async def run_workflow(self, wid: str, wait: bool = True) -> dict[str, Any]:
        wf = Workflow.model_validate(self.get_workflow(wid)["definition"])
        batch_id = _new_id("wf")
        self.storage.create_batch(batch_id, "workflow", wid, 0)
        task = self._spawn(self._run_workflow(batch_id, wf))
        if wait:
            await task
            return self.get_batch(batch_id)
        return {"batch_id": batch_id, "status": "running"}

    async def _run_workflow(self, batch_id: str, wf: Workflow) -> None:
        src = await self.run(wf.source_robot, wf.source_inputs, batch_id=batch_id)
        if src["status"] != "succeeded":
            self.storage.update_batch(batch_id, status="failed", error=f"source robot {src['status']}: {src['error']}",
                                      finished_at=now_iso(), results={"source_run_id": src["run_id"], "datasets": {}})
            return
        try:
            _, rows = export.pick_rows(src["data"], wf.source_dataset)
        except KeyError as e:
            self.storage.update_batch(batch_id, status="failed", error=str(e), finished_at=now_iso())
            return
        rows = [r for r in rows if isinstance(r, dict) and r.get(wf.url_field)][: wf.limit]
        self.storage.update_batch(batch_id, total=len(rows))
        inputs = [{wf.detail_input: str(r[wf.url_field])} for r in rows]
        if not inputs:
            self.storage.update_batch(batch_id, status="succeeded", finished_at=now_iso(),
                                      results={"source_run_id": src["run_id"], "datasets": {"items": []}, "runs": []})
            return
        await self._run_batch(batch_id, wf.detail_robot, inputs, base_rows=rows, extra={"source_run_id": src["run_id"]})

    # LLM-assisted helpers (M6)
    async def suggest(self, url: str, llm_names: bool = False) -> dict[str, Any]:
        res = await suggest_robot(url, self.settings)
        if not llm_names or not res.get("robot"):
            return res
        if not self.llm.ready:
            res["llm_note"] = "llm_names requested but LLM helpers are off (WEBSCOUT_LLM_*); kept heuristic names"
            return res
        step = res["robot"]["steps"][1]
        mapping = await self.llm.name_fields(step["fields"], res["preview"])
        step["fields"] = {mapping[k]: v for k, v in step["fields"].items()}
        res["preview"] = [{mapping.get(k, k): v for k, v in row.items()} for row in res["preview"]]
        res["llm_renamed"] = {k: v for k, v in mapping.items() if k != v}
        return res

    async def diagnose_robot(self, robot_id: str, inputs: dict[str, str] | None = None) -> dict[str, Any]:
        return await diagnose(self._robot(robot_id), self.settings, inputs, self.robots_cache, self.limiter)

    async def repair_robot(self, robot_id: str, inputs: dict[str, str] | None = None, apply: bool = False,
                           llm: LLM | None = None) -> dict[str, Any]:
        examples: dict[str, Any] = {}
        last = self.storage.latest_successful_run(robot_id)
        if last:
            for v in (last.get("data") or {}).values():
                row = v[0] if isinstance(v, list) and v else v
                if isinstance(row, dict):
                    examples.update({k: val for k, val in row.items() if k not in examples})
        res = await repair(self._robot(robot_id), self.settings, inputs, examples, llm or self.llm,
                           self.robots_cache, self.limiter)
        res["applied"] = False
        if apply and res.get("patched_robot"):
            self.create_robot(res["patched_robot"])
            res["applied"] = True
        return res
