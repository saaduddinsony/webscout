# Webscout

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![tests](https://github.com/saaduddinsony/webscout/actions/workflows/tests.yml/badge.svg)](https://github.com/saaduddinsony/webscout/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

**Self-hosted web robots for AI agents.** Describe a robot once in JSON (or record or suggest it),
then run it in a real headless browser to get clean structured data. Use it from the CLI, a REST API,
or any MCP client (Claude, Cursor, and similar agent hosts).

- **Deterministic.** Robots are plain steps and selectors. No LLM at run time, so runs are fast and repeatable, with no token bill.
- **Agent-native.** A stdio MCP server exposes 23 tools: robots, runs, monitors, bulk runs, workflows, export, and repair.
- **Watches for you.** Scheduled monitors diff each run row by row and send signed webhooks (or email, if you configure SMTP).
- **Scales out.** Bulk runs from a CSV, list-to-detail workflows, and CSV, JSON, or Google Sheets export.
- **LLM optional.** Bring a local model or your own key to name fields and repair broken selectors. Off by default, and every proposal is checked against the live page.
- **Local web UI** at `/ui`: a dashboard with light and dark themes for running robots, building them from a URL, and managing monitors (with change diffs), bulk runs, and workflows.
- **Polite by default.** Domain allowlist, robots.txt, per-host rate limiting, and an honest User-Agent. No CAPTCHA solving, no stealth.
- **Yours.** Runs on your machine with SQLite storage. Apache-2.0 licensed, with Apache, MIT, and BSD dependencies only.

## Quick start

```bash
git clone https://github.com/saaduddinsony/webscout && cd webscout
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
python -m playwright install chromium        # once; skip if Playwright's Chromium is already cached

webscout run examples/robots/books-toscrape.json --out books.csv
```

The command prints the run as JSON (`status: "succeeded"`, 2 pages, 40 books in about 3 s) and writes `books.csv`:

```text
availability,image,price,price_value,rating,title,url
In stock,https://books.toscrape.com/media/cache/2c/da/…jpg,£51.77,51.77,star-rating Three,A Light in the Attic,https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html
```

## Three ways to build a robot

| | Command | Needs |
|---|---|---|
| **Write JSON** | see [docs/robot-format.md](docs/robot-format.md) | an editor |
| **Suggest (headless)** | `webscout suggest https://site/list --out robot.json` | nothing. Finds the main repeating list (product-like cards over a large nav/sidebar), proposes fields and pagination, and previews rows. No LLM |
| **Record (headed)** | `webscout record https://site --out robot.json` | a desktop display. Opens Playwright codegen; your clicks and typing become steps |

You already have a Playwright codegen script? Run `webscout convert script.py --out robot.json`.
Recorded password fields are replaced with `WEBSCOUT_SECRET_*` environment variables automatically.

## A robot

```json
{
  "id": "books-toscrape",
  "name": "Books to Scrape catalogue",
  "allowed_domains": ["books.toscrape.com"],
  "inputs": {"start_url": "https://books.toscrape.com/catalogue/page-1.html"},
  "steps": [
    {"action": "goto", "url": "{{start_url}}"},
    {"action": "extract_list", "name": "books", "item_selector": "article.product_pod",
     "fields": {
       "title": {"selector": "h3 a", "attr": "title"},
       "url":   {"selector": "h3 a", "attr": "href", "type": "url"},
       "price": {"selector": ".price_color", "type": "number"}
     },
     "paginate": {"next_selector": "li.next > a", "max_pages": 2}}
  ]
}
```

Steps: `goto`, `click`, `fill`, `press`, `select`, `wait`, `scroll`, `extract_list`, `extract_fields`, `screenshot`.
Selectors accept a list of fallbacks. Pagination follows "next" links or clicks a **Load more** button (`"mode": "load_more"`). Full reference: [docs/robot-format.md](docs/robot-format.md).

## Monitors (M4)

A monitor runs a robot on a schedule, compares the rows with the previous run, and alerts you when something changes.

```json
{"id": "books-prices", "robot_id": "books-toscrape", "interval": "1d",
 "key_fields": ["url"], "ignore_fields": ["image"],
 "webhook_url": "https://hooks.example/webscout", "notify_on": "changes"}
```

- **Row-level diff.** With `key_fields`, rows are matched by key and reported as added, removed, or changed (with before and after values per field). Without keys, whole rows are compared.
- **Intervals** like `"15m"`, `"2h"`, or `"1d"`, or plain seconds. The minimum is `WEBSCOUT_MIN_MONITOR_INTERVAL_SECONDS` (60).
- The **first check stores a baseline** and sends nothing. `notify_on` is `changes` (the default), `always`, or `never`.
- **Webhooks** POST JSON (`event`, `monitor_id`, `summary`, `counts`, `changes`, `run_id`, `detected_at`). When `WEBSCOUT_WEBHOOK_SECRET` is set, the body is signed with `X-Webscout-Signature: sha256=<HMAC-SHA256 of the raw body>`.
- **Email** is off by default. It only sends when `WEBSCOUT_EMAIL_ALERTS=true` and the SMTP variables are set.
- **The scheduler** runs inside `webscout serve` (disable it with `--no-scheduler` or `WEBSCOUT_SCHEDULER=false`) or on its own with `webscout scheduler`. A failed run is recorded and retried at the next interval; it never counts as "everything was removed".

```bash
webscout check books-prices        # run one check now
```

## Bulk runs, workflows, and export (M5)

**Bulk runs** take a CSV with one row per run. Columns become robot inputs, and a `url` column fills `start_url`.
Rows from every run are merged, and each row gets an `_input_row` index. Rows share the global concurrency limit (`WEBSCOUT_MAX_CONCURRENCY`) and the per-host rate limiter, so a bulk run never hits a host faster than a single robot would.

```bash
webscout bulk books-toscrape examples/bulk/books-pages.csv --out all-books.csv
```

**Workflows** feed a list robot into a detail robot: each `url` from the list becomes the detail robot's `start_url`, and the detail fields are merged into the list row.

```json
{"id": "books-list-to-detail", "source_robot": "books-toscrape", "source_dataset": "books",
 "url_field": "url", "detail_robot": "books-toscrape-detail", "detail_input": "start_url", "limit": 5}
```

```bash
webscout workflow books-list-to-detail --out books-with-upc.csv
```

**Export** any run or batch as CSV or JSON (`GET /runs/{id}/export?format=csv`). For **Google Sheets**, install `pip install -e ".[sheets]"`,
set `WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON` to the key file path (or its JSON), and share the spreadsheet with the service account's email.
Rows are appended with the Sheets API.

## LLM helpers and repair (M6, optional)

Off unless you set `WEBSCOUT_LLM_ENABLED=true`, `WEBSCOUT_LLM_BASE_URL`, and `WEBSCOUT_LLM_MODEL`. It works with any OpenAI-compatible
`/chat/completions` endpoint: Ollama (`http://localhost:11434/v1`), llama.cpp, vLLM, LM Studio, or a hosted API with your own `WEBSCOUT_LLM_API_KEY`.
Runs never use the LLM.

- `suggest` with `llm_names` renames generic fields (`text_1`, `link`) to meaningful snake_case names.
- `diagnose` checks every selector of a robot against the live page. No LLM needed.
- `repair` proposes new selectors for broken ones, using the built-in heuristics and, if enabled, the LLM. **Every candidate is verified on the page**, and a list selector must match at least 2 items. A fix is prepended, so the old selectors stay as fallbacks. With `apply`, the patched robot is saved.

```bash
webscout diagnose books-toscrape
webscout repair books-toscrape --apply
```

## Web UI

`webscout serve` serves a local dashboard at <http://127.0.0.1:8787/ui>. The first time, paste your API token (it stays in your browser).

![Overview](docs/img/ui-overview-light.png)

- **Overview**: robots, runs today, rows extracted, active monitors, recent runs, and a 7-day chart.
- **Robots**: table or card view with status, last run, rows and a quick **Run** button. A robot opens to a data table (sticky header, sort, filter, column toggles, pagination, CSV/JSON download), its steps, run history and definition. **Diagnose** and **Repair** live there too.
- **New robot**: paste a URL, **Suggest**, review the detected fields (rename or remove them), then save. The JSON is still editable.
- **Monitors**: human intervals ("Every 1 hour"), last check in your local time, and a change view with added (green), removed (red) and changed (amber) rows.
- **Runs, Bulk, Workflows, Settings** for everything else. Light and dark themes (follows your system, toggle in the top bar).
- Keyboard: `Ctrl/⌘ K` or `/` opens search, `Esc` closes dialogs, everything is reachable with Tab. Layout works down to phone width.

![Monitor changes, dark](docs/img/ui-monitor-diff-dark.png)

It is plain ES modules with no build step and no runtime network requests: Inter and the icons are bundled
(see `src/webscout/static/LICENSES.md`), and a strict Content-Security-Policy applies (`script-src 'self'`).

## MCP (for AI agents)

```json
{
  "mcpServers": {
    "webscout": {
      "command": "/path/to/webscout/.venv/bin/webscout",
      "args": ["mcp"],
      "env": {
        "WEBSCOUT_HOME": "/path/to/webscout-data",
        "WEBSCOUT_ALLOWED_DOMAINS": "books.toscrape.com"
      }
    }
  }
}
```

| Group | Tools |
|---|---|
| Robots and runs | `webscout_list_robots`, `webscout_get_robot`, `webscout_create_robot`, `webscout_robot_schema`, `webscout_run_robot`, `webscout_get_results`, `webscout_list_runs`, `webscout_suggest_robot` |
| Monitors | `webscout_create_monitor`, `webscout_list_monitors`, `webscout_update_monitor`, `webscout_delete_monitor`, `webscout_check_monitor`, `webscout_monitor_changes` |
| Bulk and workflows | `webscout_bulk_run`, `webscout_get_batch`, `webscout_create_workflow`, `webscout_list_workflows`, `webscout_run_workflow` |
| Export | `webscout_export` (writes CSV or JSON under `$WEBSCOUT_HOME/exports/`), `webscout_export_to_sheets` |
| Repair | `webscout_diagnose_robot`, `webscout_repair_robot` |

Typical agent flow: `suggest_robot(url)`, review the draft, `create_robot`, `run_robot`, then `get_results`.
The MCP server does not run the scheduler. Run `webscout serve` or `webscout scheduler` for that, or call `check_monitor` on demand.

## REST API

```bash
WEBSCOUT_API_TOKEN=change-me webscout serve            # http://127.0.0.1:8787, docs at /docs
```

| Method | Path | |
|---|---|---|
| GET | `/health` | no auth |
| GET / POST | `/robots` | list / create or replace |
| GET / DELETE | `/robots/{id}` | |
| POST | `/robots/{id}/runs` | body `{"inputs": {...}, "wait": true}`; `wait:false` returns a `run_id` immediately |
| GET | `/robots/{id}/runs` | recent runs, without data |
| GET | `/robots/{id}/latest` | latest successful run with data |
| GET | `/runs/{run_id}` | |
| POST | `/suggest` | `{"url": ...}` returns a draft robot and preview |
| POST | `/convert/codegen` | `{"script": ...}` returns robot JSON |
| GET | `/schema/robot` | JSON Schema |
| GET | `/runs/{id}/export` | `?format=csv\|json&dataset=` |
| POST | `/runs/{id}/sheets` | `{"spreadsheet_id", "sheet", "dataset", "header"}` |
| GET / POST | `/monitors` | list / create |
| GET / PATCH / DELETE | `/monitors/{id}` | PATCH e.g. `{"enabled": false}` |
| POST | `/monitors/{id}/check` | check now |
| GET | `/monitors/{id}/changes` | change history |
| POST | `/robots/{id}/bulk` | `{"csv": "url\n…"}` or `{"rows": [...]}`, plus `"wait"` |
| GET | `/batches/{id}` and `/batches/{id}/export` | bulk or workflow results |
| POST | `/batches/{id}/sheets` | |
| GET / POST | `/workflows` | list / create |
| GET / DELETE | `/workflows/{id}` | |
| POST | `/workflows/{id}/runs` | `{"wait": true}` |
| POST | `/robots/{id}/diagnose` | `{"inputs": {...}}` |
| POST | `/robots/{id}/repair` | `{"inputs": {...}, "apply": false}` |
| GET | `/status` | what is enabled |
| GET | `/overview` | dashboard numbers: stats, 7-day counts, recent runs (`?since=`, `?tz_offset=`) |
| GET | `/runs` | recent runs across robots (`?limit=&robot_id=&status=`) |
| GET | `/ui` | web UI |

Features that are not configured (LLM, Sheets) return `409` with the variable you need to set.

When `WEBSCOUT_API_TOKEN` is set, every route except `/health` needs `Authorization: Bearer <token>`.

## Policy (built in, not optional)

| Rule | How |
|---|---|
| Domain allowlist | Every main-frame navigation (goto, clicks, redirects, pagination) is checked against the robot's `allowed_domains`, and against `WEBSCOUT_ALLOWED_DOMAINS` if set |
| robots.txt | Fetched and cached per origin with the `WebscoutBot` token. `Disallow` blocks the page; `Crawl-delay` is honoured. If robots.txt is unreachable, returns 5xx, or returns 401/403, the site is treated as disallowed |
| Rate limiting | Per-host minimum gap between page loads: the maximum of `WEBSCOUT_MIN_DELAY_MS` (default 1000), the robot's `rate_limit_ms`, and `Crawl-delay` |
| Limits | `WEBSCOUT_MAX_PAGES` (50) page loads and `WEBSCOUT_MAX_RUN_SECONDS` (300) per run, with `WEBSCOUT_MAX_CONCURRENCY` (2) runs at a time |
| Secrets | Only from `WEBSCOUT_SECRET_*` environment variables via `fill.value_env`. Never stored in robots, results, or logs |
| Challenges | reCAPTCHA, hCaptcha, Turnstile, and "Just a moment…" pages stop the run with `status: "blocked"`. Webscout will not solve or evade them |
| Identity | Honest User-Agent `WebscoutBot/0.1 (+https://github.com/saaduddinsony/webscout)`. No fingerprint spoofing |

Webscout is a tool. You are responsible for following each site's terms of service and applicable law.
Only automate sites and accounts you are allowed to.

## Configuration

| Variable | Default | |
|---|---|---|
| `WEBSCOUT_HOME` | `~/.webscout` | database, screenshots, and MCP exports |
| `WEBSCOUT_DB` | `$WEBSCOUT_HOME/webscout.db` | |
| `WEBSCOUT_ALLOWED_DOMAINS` | (none) | comma-separated global allowlist |
| `WEBSCOUT_MIN_DELAY_MS` | `1000` | |
| `WEBSCOUT_MAX_PAGES` | `50` | |
| `WEBSCOUT_MAX_RUN_SECONDS` | `300` | |
| `WEBSCOUT_STEP_TIMEOUT_MS` | `15000` | |
| `WEBSCOUT_MAX_CONCURRENCY` | `2` | |
| `WEBSCOUT_HEADLESS` | `true` | |
| `WEBSCOUT_API_TOKEN` | (none) | bearer token for the REST API |
| `WEBSCOUT_USER_AGENT` | `WebscoutBot/0.1 (+…)` | keep it honest |
| `WEBSCOUT_SECRET_*` | | values for `fill.value_env` |
| `WEBSCOUT_SCHEDULER` | `true` | run monitors inside `webscout serve` |
| `WEBSCOUT_SCHEDULER_TICK_SECONDS` | `15` | |
| `WEBSCOUT_MIN_MONITOR_INTERVAL_SECONDS` | `60` | |
| `WEBSCOUT_WEBHOOK_SECRET` | (none) | HMAC key for `X-Webscout-Signature` |
| `WEBSCOUT_EMAIL_ALERTS` | `false` | email needs this **and** the SMTP settings |
| `WEBSCOUT_SMTP_HOST` / `_PORT` / `_USER` / `_PASSWORD` / `_FROM` / `_STARTTLS` | – / `587` / – / – / – / `true` | |
| `WEBSCOUT_MAX_BULK_ROWS` | `1000` | |
| `WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON` | (none) | path to (or contents of) a service-account key; needs the `sheets` extra |
| `WEBSCOUT_LLM_ENABLED` | `false` | |
| `WEBSCOUT_LLM_BASE_URL` / `_MODEL` / `_API_KEY` / `_TIMEOUT_SECONDS` | – / – / – / `60` | OpenAI-compatible endpoint |

## Tests

```bash
pip install -e ".[dev]"
python -m pytest -q                         # local fixture site only
WEBSCOUT_LIVE_TESTS=1 python -m pytest -q   # adds books.toscrape.com (a scraping sandbox)
```

## Roadmap

- [x] **M0** Repo, license, policy
- [x] **M1** Deterministic runner, JSON robots, SQLite
- [x] **M2** Recorder (codegen conversion) and headless suggest
- [x] **M3** REST API and MCP server
- [x] **M4** Scheduled monitors, row-level diffs, webhook and email alerts
- [x] **M5** Bulk runs from CSV, deep-scrape workflows (list robot feeds detail robot), CSV/JSON/Google Sheets export, "load more" pagination
- [x] **M6** Optional LLM helpers (local model or your own key) for field naming and selector repair, plus a small web UI
- [ ] Next: infinite-scroll detection, per-field diff thresholds, multi-user auth for the UI, Docker image

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
Copyright 2026 S M Saad Uddin / Makerspace.
