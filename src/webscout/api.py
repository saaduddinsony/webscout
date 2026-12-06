"""REST API (M3). Binds to 127.0.0.1 by default. Set WEBSCOUT_API_TOKEN to require a bearer token."""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from importlib import resources
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, ValidationError

from . import __version__
from .models import robot_json_schema
from .policy import PolicyError
from .llm import LLMNotConfigured
from .recorder import CodegenParseError, codegen_to_robot
from .service import NotFound, Webscout
from .sheets import SheetsNotConfigured


class RunRequest(BaseModel):
    inputs: dict[str, str] = Field(default_factory=dict)
    wait: bool = Field(default=True, description="Wait for the run to finish. False returns a run_id at once.")


class SuggestRequest(BaseModel):
    url: str
    llm_names: bool = False


class BulkRequest(BaseModel):
    rows: list[dict[str, str]] | None = None
    csv: str | None = Field(default=None, description="CSV text with a header row; a 'url' column feeds start_url.")
    wait: bool = True


class WaitRequest(BaseModel):
    wait: bool = True


class InputsRequest(BaseModel):
    inputs: dict[str, str] = Field(default_factory=dict)


class RepairRequest(BaseModel):
    inputs: dict[str, str] = Field(default_factory=dict)
    apply: bool = False


class SheetsRequest(BaseModel):
    spreadsheet_id: str
    sheet: str = "Sheet1"
    dataset: str | None = None
    header: bool = True


class CodegenRequest(BaseModel):
    script: str
    robot_id: str | None = None


UI_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
          "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
UI_ASSETS = {
    "app.css": "text/css; charset=utf-8",
    "theme.js": "text/javascript; charset=utf-8",
    "fonts/inter-latin-wght.woff2": "font/woff2",
    **{n + ".js": "text/javascript; charset=utf-8" for n in
       ("app", "lib", "icons", "datatable", "view-home", "view-robots", "view-new", "view-monitors", "view-ops")},
}


def _err(e: Exception) -> HTTPException:
    if isinstance(e, NotFound):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, ValidationError):
        return HTTPException(status_code=422, detail=e.errors(include_url=False, include_context=False))
    if isinstance(e, (LLMNotConfigured, SheetsNotConfigured)):
        return HTTPException(status_code=409, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


EXPECTED = (NotFound, ValidationError, ValueError, KeyError, PolicyError, LLMNotConfigured, SheetsNotConfigured)


def create_app(service: Webscout | None = None, scheduler: bool | None = None) -> FastAPI:
    ws = service or Webscout()
    run_scheduler = ws.settings.scheduler_enabled if scheduler is None else scheduler

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if run_scheduler:
            ws.start_scheduler()
        yield
        await ws.stop_scheduler()

    app = FastAPI(title="Webscout", version=__version__, description="Self-hosted web robots for AI agents.",
                  lifespan=lifespan)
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
            return await ws.suggest(body.url, body.llm_names)
        except EXPECTED as e:
            raise _err(e)

    # exports
    def _file(content: str, media: str, name: str) -> Response:
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/runs/{run_id}/export", dependencies=deps)
    def export_run(run_id: str, format: str = "csv", dataset: str | None = None) -> Response:
        try:
            content, media = ws.export_run(run_id, format, dataset)
        except EXPECTED as e:
            raise _err(e)
        return _file(content, media, f"{run_id}.{format}")

    @app.post("/runs/{run_id}/sheets", dependencies=deps)
    async def run_to_sheets(run_id: str, body: SheetsRequest) -> dict[str, Any]:
        try:
            return await ws.export_to_sheets(body.spreadsheet_id, body.sheet, run_id=run_id, dataset=body.dataset, header=body.header)
        except EXPECTED as e:
            raise _err(e)

    # monitors (M4)
    @app.get("/monitors", dependencies=deps)
    def list_monitors() -> list[dict[str, Any]]:
        return ws.list_monitors()

    @app.post("/monitors", status_code=201, dependencies=deps)
    def create_monitor(spec: dict[str, Any]) -> dict[str, Any]:
        try:
            return ws.create_monitor(spec)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/monitors/{monitor_id}", dependencies=deps)
    def get_monitor(monitor_id: str) -> dict[str, Any]:
        try:
            return ws.get_monitor(monitor_id)
        except EXPECTED as e:
            raise _err(e)

    @app.patch("/monitors/{monitor_id}", dependencies=deps)
    def update_monitor(monitor_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        try:
            return ws.update_monitor(monitor_id, changes)
        except EXPECTED as e:
            raise _err(e)

    @app.delete("/monitors/{monitor_id}", status_code=204, dependencies=deps)
    def delete_monitor(monitor_id: str) -> None:
        try:
            ws.delete_monitor(monitor_id)
        except EXPECTED as e:
            raise _err(e)

    @app.post("/monitors/{monitor_id}/check", dependencies=deps)
    async def check_monitor(monitor_id: str) -> dict[str, Any]:
        try:
            return await ws.check_monitor(monitor_id)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/monitors/{monitor_id}/changes", dependencies=deps)
    def monitor_changes(monitor_id: str, limit: int = 20) -> list[dict[str, Any]]:
        try:
            return ws.list_changes(monitor_id, limit)
        except EXPECTED as e:
            raise _err(e)

    # bulk runs and workflows (M5)
    @app.post("/robots/{robot_id}/bulk", dependencies=deps)
    async def bulk(robot_id: str, body: BulkRequest) -> dict[str, Any]:
        try:
            return await ws.bulk_run(robot_id, body.rows, body.csv, body.wait)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/batches/{batch_id}", dependencies=deps)
    def get_batch(batch_id: str, results: bool = True) -> dict[str, Any]:
        try:
            return ws.get_batch(batch_id, results)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/batches/{batch_id}/export", dependencies=deps)
    def export_batch(batch_id: str, format: str = "csv", dataset: str | None = None) -> Response:
        try:
            content, media = ws.export_batch(batch_id, format, dataset)
        except EXPECTED as e:
            raise _err(e)
        return _file(content, media, f"{batch_id}.{format}")

    @app.post("/batches/{batch_id}/sheets", dependencies=deps)
    async def batch_to_sheets(batch_id: str, body: SheetsRequest) -> dict[str, Any]:
        try:
            return await ws.export_to_sheets(body.spreadsheet_id, body.sheet, batch_id=batch_id, dataset=body.dataset, header=body.header)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/workflows", dependencies=deps)
    def list_workflows() -> list[dict[str, Any]]:
        return ws.list_workflows()

    @app.post("/workflows", status_code=201, dependencies=deps)
    def create_workflow(definition: dict[str, Any]) -> dict[str, Any]:
        try:
            return ws.create_workflow(definition)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/workflows/{wid}", dependencies=deps)
    def get_workflow(wid: str) -> dict[str, Any]:
        try:
            return ws.get_workflow(wid)
        except EXPECTED as e:
            raise _err(e)

    @app.delete("/workflows/{wid}", status_code=204, dependencies=deps)
    def delete_workflow(wid: str) -> None:
        try:
            ws.delete_workflow(wid)
        except EXPECTED as e:
            raise _err(e)

    @app.post("/workflows/{wid}/runs", dependencies=deps)
    async def run_workflow(wid: str, body: WaitRequest | None = None) -> dict[str, Any]:
        try:
            return await ws.run_workflow(wid, (body or WaitRequest()).wait)
        except EXPECTED as e:
            raise _err(e)

    # diagnose / repair (M6)
    @app.post("/robots/{robot_id}/diagnose", dependencies=deps)
    async def diagnose_robot(robot_id: str, body: InputsRequest | None = None) -> dict[str, Any]:
        try:
            return await ws.diagnose_robot(robot_id, (body or InputsRequest()).inputs)
        except EXPECTED as e:
            raise _err(e)

    @app.post("/robots/{robot_id}/repair", dependencies=deps)
    async def repair_robot(robot_id: str, body: RepairRequest | None = None) -> dict[str, Any]:
        body = body or RepairRequest()
        try:
            return await ws.repair_robot(robot_id, body.inputs, body.apply)
        except EXPECTED as e:
            raise _err(e)

    @app.get("/status", dependencies=deps)
    def status() -> dict[str, Any]:
        st = ws.settings
        return {"version": __version__, "scheduler": run_scheduler, "email_alerts": st.email_ready(),
                "llm": st.llm_ready(), "llm_model": st.llm_model if st.llm_ready() else None,
                "sheets": bool(st.google_service_account), "robots_txt": st.respect_robots_txt,
                "min_delay_ms": st.min_delay_ms, "global_allowed_domains": st.global_allowed_domains}

    @app.get("/overview", dependencies=deps)
    def overview(since: str | None = None, tz_offset: int = 0) -> dict[str, Any]:
        """`since` = start of the user's day (ISO); `tz_offset` = minutes east of UTC, so the 7-day chart buckets by local day."""
        return ws.overview(since, tz_offset_minutes=max(-14 * 60, min(14 * 60, tz_offset)))

    @app.get("/runs", dependencies=deps)
    def recent_runs(limit: int = 30, robot_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        return ws.recent_runs(limit, robot_id, status)

    # local web UI. The pages carry no data; they call this API with your token. No third-party requests.
    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/ui")

    @app.get("/ui", include_in_schema=False)
    @app.get("/ui/", include_in_schema=False)
    def ui() -> HTMLResponse:
        html = resources.files("webscout").joinpath("static/index.html").read_text(encoding="utf-8")
        return HTMLResponse(html, headers={"Cache-Control": "no-store", "Content-Security-Policy": UI_CSP,
                                           "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})

    @app.get("/ui/assets/{name:path}", include_in_schema=False)
    def ui_asset(name: str) -> Response:
        if name not in UI_ASSETS:
            raise HTTPException(status_code=404, detail="not found")
        data = resources.files("webscout").joinpath("static/" + name).read_bytes()
        return Response(data, media_type=UI_ASSETS[name],
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.post("/convert/codegen", dependencies=deps)
    def convert_codegen(body: CodegenRequest) -> dict[str, Any]:
        try:
            robot, warnings = codegen_to_robot(body.script, robot_id=body.robot_id)
        except (CodegenParseError, SyntaxError, ValidationError) as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"robot": robot, "warnings": warnings}

    return app
