"""Shared service used by the CLI, REST API and MCP server."""

from __future__ import annotations

import asyncio
from typing import Any

from .config import Settings
from .models import Robot
from .policy import RateLimiter, RobotsCache
from .runner import run_robot
from .storage import Storage, new_run_id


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
    async def run(self, robot_id: str, inputs: dict[str, str] | None = None, run_id: str | None = None) -> dict[str, Any]:
        robot = Robot.model_validate(self.get_robot(robot_id)["definition"])
        run_id = run_id or new_run_id()
        self.storage.create_run(run_id, robot.id, {**robot.inputs, **(inputs or {})})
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

    def latest_result(self, robot_id: str) -> dict[str, Any]:
        self.get_robot(robot_id)
        r = self.storage.latest_successful_run(robot_id)
        if not r:
            raise NotFound(f"robot '{robot_id}' has no successful runs yet")
        return r
