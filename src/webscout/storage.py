"""SQLite storage for robots and runs (stdlib only)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS robots (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    definition TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    robot_id TEXT NOT NULL,
    status TEXT NOT NULL,
    inputs TEXT NOT NULL,
    data TEXT,
    error TEXT,
    pages_visited INTEGER DEFAULT 0,
    log TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER
);
CREATE INDEX IF NOT EXISTS runs_robot_idx ON runs(robot_id, started_at);
CREATE TABLE IF NOT EXISTS monitors (
    id TEXT PRIMARY KEY,
    robot_id TEXT NOT NULL,
    name TEXT NOT NULL,
    config TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    interval_seconds INTEGER NOT NULL,
    next_run_at REAL NOT NULL,
    last_run_at TEXT,
    last_run_id TEXT,
    last_status TEXT,
    last_error TEXT,
    snapshot TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    summary TEXT NOT NULL,
    diff TEXT NOT NULL,
    alerts TEXT
);
CREATE INDEX IF NOT EXISTS changes_monitor_idx ON changes(monitor_id, id);
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    status TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    results TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    definition TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def count_rows(data: Any) -> int:
    """Total rows across all list datasets of a run (single-object datasets count as 1)."""
    if not isinstance(data, dict):
        return 0
    n = 0
    for k, v in data.items():
        if k.startswith("_"):
            continue
        n += len(v) if isinstance(v, list) else (1 if v else 0)
    return n


def _duration_ms(started: str | None, finished: str | None) -> int | None:
    if not started or not finished:
        return None
    try:
        a, b = datetime.fromisoformat(started), datetime.fromisoformat(finished)
    except ValueError:
        return None
    return max(0, int((b - a).total_seconds() * 1000))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_run_id() -> str:
    return "run_" + uuid.uuid4().hex[:16]


class Storage:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(runs)").fetchall()}
            if "batch_id" not in cols:
                c.execute("ALTER TABLE runs ADD COLUMN batch_id TEXT")
            if "duration_ms" not in cols:
                c.execute("ALTER TABLE runs ADD COLUMN duration_ms INTEGER")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    # robots
    def save_robot(self, robot_id: str, name: str, definition: dict[str, Any]) -> None:
        ts = now_iso()
        with self._conn() as c:
            c.execute(
                """INSERT INTO robots (id, name, definition, created_at, updated_at) VALUES (?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, definition=excluded.definition,
                   updated_at=excluded.updated_at""",
                (robot_id, name, json.dumps(definition), ts, ts),
            )

    def get_robot(self, robot_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM robots WHERE id=?", (robot_id,)).fetchone()
        return self._robot_row(row) if row else None

    def list_robots(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM robots ORDER BY id").fetchall()
        return [self._robot_row(r) for r in rows]

    def delete_robot(self, robot_id: str) -> bool:
        with self._conn() as c:
            cur = c.execute("DELETE FROM robots WHERE id=?", (robot_id,))
        return cur.rowcount > 0

    @staticmethod
    def _robot_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "definition": json.loads(row["definition"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # runs
    def create_run(self, run_id: str, robot_id: str, inputs: dict[str, str], batch_id: str | None = None) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO runs (id, robot_id, status, inputs, started_at, batch_id) VALUES (?,?,?,?,?,?)",
                (run_id, robot_id, "running", json.dumps(inputs), now_iso(), batch_id),
            )

    def finish_run(self, run_id: str, result: dict[str, Any]) -> None:
        with self._conn() as c:
            c.execute(
                """UPDATE runs SET status=?, data=?, error=?, pages_visited=?, log=?, finished_at=?, duration_ms=?
                   WHERE id=?""",
                (
                    result["status"],
                    json.dumps(result.get("data", {})),
                    result.get("error"),
                    result.get("pages_visited", 0),
                    json.dumps(result.get("log", [])),
                    result.get("finished_at") or now_iso(),
                    result.get("duration_ms"),
                    run_id,
                ),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._run_row(row) if row else None

    def list_runs(self, robot_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM runs WHERE robot_id=? ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (robot_id, limit),
            ).fetchall()
        return [self._run_row(r, include_data=False) for r in rows]

    def latest_successful_run(self, robot_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM runs WHERE robot_id=? AND status='succeeded' ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (robot_id,),
            ).fetchone()
        return self._run_row(row) if row else None

    @staticmethod
    def _run_row(row: sqlite3.Row, include_data: bool = True) -> dict[str, Any]:
        out = {
            "run_id": row["id"],
            "robot_id": row["robot_id"],
            "status": row["status"],
            "inputs": json.loads(row["inputs"]),
            "error": row["error"],
            "pages_visited": row["pages_visited"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }
        out["duration_ms"] = row["duration_ms"] if row["duration_ms"] is not None else _duration_ms(row["started_at"], row["finished_at"])
        data = json.loads(row["data"]) if row["data"] else {}
        out["rows"] = count_rows(data)
        if include_data:
            out["data"] = data
            out["log"] = json.loads(row["log"]) if row["log"] else []
        return out

    def recent_runs(self, limit: int = 20, robot_id: str | None = None, status: str | None = None,
                    since: str | None = None) -> list[dict[str, Any]]:
        where, args = [], []
        if robot_id:
            where.append("robot_id=?"); args.append(robot_id)
        if status:
            where.append("status=?"); args.append(status)
        if since:
            where.append("started_at>=?"); args.append(since)
        sql = "SELECT * FROM runs" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY started_at DESC, rowid DESC LIMIT ?"
        with self._conn() as c:
            rows = c.execute(sql, (*args, limit)).fetchall()
        return [self._run_row(r, include_data=False) for r in rows]

    def run_counts_by_day(self, since: str, tz_offset_minutes: int = 0) -> list[dict[str, Any]]:
        """Runs per (local) day and status. `since` is an ISO instant; days are bucketed in the caller's UTC offset."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT substr(datetime(started_at, ?),1,10) AS day, status, COUNT(*) AS n FROM runs WHERE started_at>=? GROUP BY day, status",
                (f"{int(tz_offset_minutes):+d} minutes", since),
            ).fetchall()
        return [{"day": r["day"], "status": r["status"], "n": r["n"]} for r in rows]

    def last_run_by_robot(self) -> dict[str, dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                """SELECT r.* FROM runs r JOIN (
                       SELECT g.robot_id, (SELECT x.rowid FROM runs x WHERE x.robot_id=g.robot_id
                                           ORDER BY x.started_at DESC, x.rowid DESC LIMIT 1) AS mid
                       FROM (SELECT DISTINCT robot_id FROM runs) g) m
                   ON r.rowid=m.mid"""
            ).fetchall()
            counts = {r["robot_id"]: r["n"] for r in c.execute("SELECT robot_id, COUNT(*) AS n FROM runs GROUP BY robot_id")}
        out = {}
        for r in rows:
            item = self._run_row(r, include_data=False)
            item["total_runs"] = counts.get(r["robot_id"], 0)
            out[r["robot_id"]] = item
        return out


    # monitors
    def save_monitor(self, m: dict[str, Any]) -> None:
        ts = now_iso()
        with self._conn() as c:
            c.execute(
                """INSERT INTO monitors (id, robot_id, name, config, enabled, interval_seconds, next_run_at,
                   created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET robot_id=excluded.robot_id, name=excluded.name,
                   config=excluded.config, enabled=excluded.enabled, interval_seconds=excluded.interval_seconds,
                   next_run_at=excluded.next_run_at, updated_at=excluded.updated_at""",
                (m["id"], m["robot_id"], m["name"], json.dumps(m["config"]), int(m["enabled"]),
                 m["interval_seconds"], m["next_run_at"], ts, ts),
            )

    def get_monitor(self, monitor_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM monitors WHERE id=?", (monitor_id,)).fetchone()
        return self._monitor_row(row) if row else None

    def list_monitors(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM monitors ORDER BY id").fetchall()
        return [self._monitor_row(r) for r in rows]

    def delete_monitor(self, monitor_id: str) -> bool:
        with self._conn() as c:
            cur = c.execute("DELETE FROM monitors WHERE id=?", (monitor_id,))
            c.execute("DELETE FROM changes WHERE monitor_id=?", (monitor_id,))
        return cur.rowcount > 0

    def claim_due_monitors(self, now: float) -> list[str]:
        """Atomically push next_run_at forward for due monitors; returns the ids this caller claimed."""
        claimed = []
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, next_run_at, interval_seconds FROM monitors WHERE enabled=1 AND next_run_at<=?", (now,)
            ).fetchall()
            for r in rows:
                cur = c.execute(
                    "UPDATE monitors SET next_run_at=? WHERE id=? AND next_run_at=?",
                    (now + r["interval_seconds"], r["id"], r["next_run_at"]),
                )
                if cur.rowcount == 1:
                    claimed.append(r["id"])
        return claimed

    def update_monitor_after_check(self, monitor_id: str, run_id: str, status: str, error: str | None,
                                   snapshot: dict[str, Any] | None) -> None:
        with self._conn() as c:
            if snapshot is None:
                c.execute(
                    "UPDATE monitors SET last_run_at=?, last_run_id=?, last_status=?, last_error=? WHERE id=?",
                    (now_iso(), run_id, status, error, monitor_id),
                )
            else:
                c.execute(
                    """UPDATE monitors SET last_run_at=?, last_run_id=?, last_status=?, last_error=?, snapshot=?
                       WHERE id=?""",
                    (now_iso(), run_id, status, error, json.dumps(snapshot), monitor_id),
                )

    @staticmethod
    def _monitor_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "robot_id": row["robot_id"],
            "name": row["name"],
            "config": json.loads(row["config"]),
            "enabled": bool(row["enabled"]),
            "interval_seconds": row["interval_seconds"],
            "next_run_at": row["next_run_at"],
            "last_run_at": row["last_run_at"],
            "last_run_id": row["last_run_id"],
            "last_status": row["last_status"],
            "last_error": row["last_error"],
            "has_baseline": row["snapshot"] is not None,
            "_snapshot": json.loads(row["snapshot"]) if row["snapshot"] else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_change(self, monitor_id: str, run_id: str, summary: str, diff: dict[str, Any]) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO changes (monitor_id, run_id, detected_at, summary, diff) VALUES (?,?,?,?,?)",
                (monitor_id, run_id, now_iso(), summary, json.dumps(diff)),
            )
            return int(cur.lastrowid)

    def set_change_alerts(self, change_id: int, alerts: list[dict[str, Any]]) -> None:
        with self._conn() as c:
            c.execute("UPDATE changes SET alerts=? WHERE id=?", (json.dumps(alerts), change_id))

    def list_changes(self, monitor_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM changes WHERE monitor_id=? ORDER BY id DESC LIMIT ?", (monitor_id, limit)
            ).fetchall()
        return [
            {
                "change_id": r["id"],
                "monitor_id": r["monitor_id"],
                "run_id": r["run_id"],
                "detected_at": r["detected_at"],
                "summary": r["summary"],
                "diff": json.loads(r["diff"]),
                "alerts": json.loads(r["alerts"]) if r["alerts"] else [],
            }
            for r in rows
        ]

    # batches (bulk runs and workflow runs)
    def create_batch(self, batch_id: str, kind: str, ref_id: str, total: int) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO batches (id, kind, ref_id, status, total, created_at) VALUES (?,?,?,?,?,?)",
                (batch_id, kind, ref_id, "running", total, now_iso()),
            )

    def update_batch(self, batch_id: str, **fields: Any) -> None:
        if not fields:
            return
        if "results" in fields:
            fields["results"] = json.dumps(fields["results"])
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._conn() as c:
            c.execute(f"UPDATE batches SET {cols} WHERE id=?", (*fields.values(), batch_id))

    def get_batch(self, batch_id: str, include_results: bool = True) -> dict[str, Any] | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
        if not r:
            return None
        out = {k: r[k] for k in ("id", "kind", "ref_id", "status", "total", "done", "failed", "error",
                                 "created_at", "finished_at")}
        out["batch_id"] = out.pop("id")
        if include_results:
            out["results"] = json.loads(r["results"]) if r["results"] else None
        return out

    # workflows
    def save_workflow(self, wid: str, name: str, definition: dict[str, Any]) -> None:
        ts = now_iso()
        with self._conn() as c:
            c.execute(
                """INSERT INTO workflows (id, name, definition, created_at, updated_at) VALUES (?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, definition=excluded.definition,
                   updated_at=excluded.updated_at""",
                (wid, name, json.dumps(definition), ts, ts),
            )

    def get_workflow(self, wid: str) -> dict[str, Any] | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM workflows WHERE id=?", (wid,)).fetchone()
        return self._robot_row(r) if r else None

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM workflows ORDER BY id").fetchall()
        return [self._robot_row(r) for r in rows]

    def delete_workflow(self, wid: str) -> bool:
        with self._conn() as c:
            cur = c.execute("DELETE FROM workflows WHERE id=?", (wid,))
        return cur.rowcount > 0
