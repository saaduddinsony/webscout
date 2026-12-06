"""Command line interface."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import __version__


def _inputs(pairs: list[str]) -> dict[str, str]:
    out = {}
    for p in pairs or []:
        if "=" not in p:
            raise SystemExit(f"--input expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        out[k] = v
    return out


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="webscout", description="Self-hosted web robots for AI agents.")
    ap.add_argument("--version", action="version", version=f"webscout {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run a robot JSON file or a saved robot id")
    r.add_argument("robot", help="path to robot .json or a saved robot id")
    r.add_argument("--input", "-i", action="append", default=[], help="key=value (repeatable)")
    r.add_argument("--save", action="store_true", help="save the robot file and record the run in the database")
    r.add_argument("--out", help="write data to this .json or .csv file")

    a = sub.add_parser("add", help="save a robot JSON file to the database")
    a.add_argument("file")

    sub.add_parser("list", help="list saved robots")

    s = sub.add_parser("suggest", help="headless: propose a robot for a list page")
    s.add_argument("url")
    s.add_argument("--out", help="write the draft robot JSON here")

    rec = sub.add_parser("record", help="headed: record clicks with Playwright codegen (needs a display)")
    rec.add_argument("url")
    rec.add_argument("--out", required=True)
    rec.add_argument("--id")

    cv = sub.add_parser("convert", help="convert an existing Playwright codegen script to robot JSON")
    cv.add_argument("script")
    cv.add_argument("--out")
    cv.add_argument("--id")

    sv = sub.add_parser("serve", help="start the REST API")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8787)

    sub.add_parser("mcp", help="start the MCP server on stdio")

    args = ap.parse_args(argv)

    if args.cmd == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main()
        return 0
    if args.cmd == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port)
        return 0
    if args.cmd in ("convert", "record"):
        from .recorder import codegen_to_robot, record

        if args.cmd == "convert":
            robot, warnings = codegen_to_robot(Path(args.script).read_text(), robot_id=args.id)
            if args.out:
                Path(args.out).write_text(json.dumps(robot, indent=2) + "\n")
        else:
            try:
                robot, warnings = record(args.url, Path(args.out), robot_id=args.id)
            except RuntimeError as e:
                print(f"error: {e}", file=sys.stderr)
                return 1
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
        _print(robot)
        return 0
    if args.cmd == "suggest":
        from .recorder import suggest

        res = asyncio.run(suggest(args.url))
        if args.out and res.get("robot"):
            Path(args.out).write_text(json.dumps(res["robot"], indent=2) + "\n")
        _print(res)
        return 0

    from .service import Webscout

    ws = Webscout()
    if args.cmd == "list":
        _print(ws.list_robots())
        return 0
    if args.cmd == "add":
        _print(ws.create_robot(json.loads(Path(args.file).read_text())))
        return 0
    if args.cmd == "run":
        inputs = _inputs(args.input)
        path = Path(args.robot)
        if path.suffix == ".json" and path.exists():
            definition = json.loads(path.read_text())
            if args.save:
                saved = ws.create_robot(definition)
                result = asyncio.run(ws.run(saved["id"], inputs))
            else:
                result = asyncio.run(ws.run_definition(definition, inputs))
        else:
            result = asyncio.run(ws.run(args.robot, inputs))
        if args.out:
            _write_out(result, Path(args.out))
        _print(result)
        return 0 if result["status"] == "succeeded" else 2
    return 1


def _write_out(result: dict, out: Path) -> None:
    if out.suffix == ".csv":
        import csv

        rows = next((v for v in result["data"].values() if isinstance(v, list)), [])
        keys = sorted({k for row in rows for k in row}) if rows else []
        with out.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            for row in rows:
                w.writerow({k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in row.items()})
    else:
        out.write_text(json.dumps(result["data"], indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
