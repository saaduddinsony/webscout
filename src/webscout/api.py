"""REST API (M3). Binds to 127.0.0.1 by default. Set WEBSCOUT_API_TOKEN to require a bearer token."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from . import __version__
from .models import robot_json_schema
from .policy import PolicyError
from .recorder import CodegenParseError, codegen_to_robot, suggest
from .service import NotFound, Webscout


class RunRequest(BaseModel):
    inputs: dict[str, str] = Field(default_factory=dict)
    wait: bool = Field(default=True, description="Wait for the run to finish. False returns a run_id at once.")


class SuggestRequest(BaseModel):
    url: str


class CodegenRequest(BaseModel):
    script: str
    robot_id: str | None = None


def create_app(service: Webscout | None = None) -> FastAPI:
    ws = service or Webscout()
    app = FastAPI(title="Webscout", version=__version__, description="Self-hosted web robots for AI agents.")
    app.state.ws = ws

    def auth(request: Request) -> None:
        token = ws.settings.api_token
        if not token:
            return
        header = request.headers.get("authorization", "")
        if not hmac.compare_digest(header, f"Bearer {token}"):
            raise HTTPException(status_code=401, detail="missing or invalid bearer token")

    deps = [Depends(auth)]

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    @app.get("/schema/robot", dependencies=deps)
    def schema() -> dict[str, Any]:
        return robot_json_schema()

    @app.get("/robots", dependencies=deps)
    def list_robots() -> list[dict[str, Any]]:
        return ws.list_robots()

    @app.post("/robots", status_code=201, dependencies=deps)
    def create_robot(definition: dict[str, Any]) -> dict[str, Any]:
        try:
            return ws.create_robot(definition)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=e.errors(include_url=False, include_context=False))

    @app.get("/robots/{robot_id}", dependencies=deps)
    def get_robot(robot_id: str) -> dict[str, Any]:
        try:
            return ws.get_robot(robot_id)
        except NotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.delete("/robots/{robot_id}", status_code=204, dependencies=deps)
    def delete_robot(robot_id: str) -> None:
        try:
            ws.delete_robot(robot_id)
        except NotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/robots/{robot_id}/runs", dependencies=deps)
    async def run_robot(robot_id: str, body: RunRequest | None = None) -> dict[str, Any]:
        body = body or RunRequest()
        try:
            if body.wait:
                return await ws.run(robot_id, body.inputs)
            return {"run_id": ws.start_run(robot_id, body.inputs), "status": "running"}
        except NotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/robots/{robot_id}/runs", dependencies=deps)
    def list_runs(robot_id: str, limit: int = 20) -> list[dict[str, Any]]:
        try:
            return ws.list_runs(robot_id, limit)
        except NotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/robots/{robot_id}/latest", dependencies=deps)
    def latest(robot_id: str) -> dict[str, Any]:
        try:
            return ws.latest_result(robot_id)
        except NotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/runs/{run_id}", dependencies=deps)
    def get_run(run_id: str) -> dict[str, Any]:
        try:
            return ws.get_run(run_id)
        except NotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/suggest", dependencies=deps)
    async def suggest_robot(body: SuggestRequest) -> dict[str, Any]:
        try:
            return await suggest(body.url, ws.settings)
        except (PolicyError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/convert/codegen", dependencies=deps)
    def convert_codegen(body: CodegenRequest) -> dict[str, Any]:
        try:
            robot, warnings = codegen_to_robot(body.script, robot_id=body.robot_id)
        except (CodegenParseError, SyntaxError, ValidationError) as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"robot": robot, "warnings": warnings}

    return app
