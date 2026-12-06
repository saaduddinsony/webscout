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
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS runs_robot_idx ON runs(robot_id, started_at);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_run_id() -> str:
    return "run_" + uuid.uuid4().hex[:16]


class Storage:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        with self._conn() as c:
            c.executescript(SCHEMA)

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
    def create_run(self, run_id: str, robot_id: str, inputs: dict[str, str]) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO runs (id, robot_id, status, inputs, started_at) VALUES (?,?,?,?,?)",
                (run_id, robot_id, "running", json.dumps(inputs), now_iso()),
            )

    def finish_run(self, run_id: str, result: dict[str, Any]) -> None:
        with self._conn() as c:
            c.execute(
                """UPDATE runs SET status=?, data=?, error=?, pages_visited=?, log=?, finished_at=?
                   WHERE id=?""",
                (
                    result["status"],
                    json.dumps(result.get("data", {})),
                    result.get("error"),
                    result.get("pages_visited", 0),
                    json.dumps(result.get("log", [])),
                    result.get("finished_at") or now_iso(),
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
        if include_data:
            out["data"] = json.loads(row["data"]) if row["data"] else {}
            out["log"] = json.loads(row["log"]) if row["log"] else []
        return out
