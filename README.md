# Webscout

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![tests](https://github.com/saaduddinsony/webscout/actions/workflows/tests.yml/badge.svg)](https://github.com/saaduddinsony/webscout/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

**Self-hosted web robots for AI agents.** Describe a robot once in JSON (or record or suggest it),
then run it in a real headless browser to get clean structured data. Use it from the CLI, a REST API,
or any MCP client (Claude, Cursor, and similar agent hosts).

- **Deterministic.** Robots are plain steps and selectors. No LLM at run time, so runs are fast and repeatable, with no token bill.
- **Agent-native.** A stdio MCP server exposes list, create, run, results, and suggest as tools.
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
| **Suggest (headless)** | `webscout suggest https://site/list --out robot.json` | nothing. Finds the main repeating list, proposes fields and pagination, and previews rows. No LLM |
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
Selectors accept a list of fallbacks. Full reference: [docs/robot-format.md](docs/robot-format.md).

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

Tools: `webscout_list_robots`, `webscout_get_robot`, `webscout_create_robot`, `webscout_robot_schema`,
`webscout_run_robot`, `webscout_get_results`, `webscout_list_runs`, `webscout_suggest_robot`.
Typical agent flow: `suggest_robot(url)`, review the draft, `create_robot`, `run_robot`, then `get_results`.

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
| `WEBSCOUT_HOME` | `~/.webscout` | database and screenshots |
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
- [ ] **M4** Scheduled monitors, row-level diffs, webhook and email alerts
- [ ] **M5** Bulk runs from CSV, deep-scrape workflows (list robot feeds detail robot), CSV/JSON/Google Sheets export
- [ ] **M6** Optional LLM helpers (local model or your own key) for schema naming and selector repair, plus a small web UI

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
Copyright 2026 S M Saad Uddin / Makerspace.
