# Robot format

A robot is a JSON document. It is validated with Pydantic; unknown keys are rejected.
Get the full JSON Schema from `GET /schema/robot` or the `webscout_robot_schema` MCP tool.

```json
{
  "id": "books-toscrape",
  "name": "Books to Scrape catalogue",
  "description": "optional",
  "allowed_domains": ["books.toscrape.com"],
  "inputs": {"start_url": "https://books.toscrape.com/catalogue/page-1.html"},
  "rate_limit_ms": 1000,
  "steps": [ ... ]
}
```

| Key | Meaning |
|---|---|
| `id` | lowercase letters, digits, `-`, `_`; max 64 chars |
| `allowed_domains` | hosts the robot may load (subdomains included). If omitted, the host of `inputs.start_url` / the first `goto` is used |
| `inputs` | default values for `{{placeholders}}` used in `goto.url`, `fill.value`, `select.value`. Callers override them per run |
| `rate_limit_ms` | extra minimum gap between page loads on top of `WEBSCOUT_MIN_DELAY_MS` and robots.txt `Crawl-delay` |

## Selectors

Any [Playwright selector](https://playwright.dev/docs/other-locators): CSS (`article.product_pod`),
`text=`, `:has-text()`, `internal:role=button[name="Search"i]`, chains with `>>`, `nth=0`.
Pass a **list** to give fallbacks; the first that matches wins. That keeps robots working through small redesigns.

## Steps

| action | fields | notes |
|---|---|---|
| `goto` | `url` | checked against allowlist + robots.txt before loading |
| `click` | `selector`, `wait_for_navigation` | navigations triggered by clicks are policy-checked too |
| `fill` | `selector`, `value` **or** `value_env` | `value_env` must be a `WEBSCOUT_SECRET_*` env var; the value is never logged or stored |
| `press` | `selector`, `key` | e.g. `Enter` |
| `select` | `selector`, `value` | `<select>` option value |
| `wait` | `selector` + `state`, `ms` (≤30000), `load_state` | any combination |
| `scroll` | `times`, `delay_ms` | for lazy-loaded content |
| `extract_list` | `name`, `item_selector`, `fields`, `paginate`, `limit` | one row per item; rows from every page are concatenated |
| `extract_fields` | `name`, `fields` | one object from the page |
| `screenshot` | `name`, `full_page` | saved under `$WEBSCOUT_HOME/screenshots/` |

### Field spec

```json
{"selector": "h3 a", "attr": "href", "type": "url", "multiple": false, "required": false}
```

- `selector`: omit inside `extract_list` to read the item element itself.
- `attr`: read an attribute instead of text.
- `type`: `string` (default, whitespace-normalised), `number` (first number, commas removed: `£1,150.00` → `1150.0`), `url` (made absolute), `html`.
- `multiple`: return every match as a list.
- `required`: fail the run if missing (otherwise `null`).

### Pagination

```json
"paginate": {"next_selector": "li.next > a", "max_pages": 5, "mode": "auto"}
```

`auto` follows the link's `href` when it has one (policy-checked like a `goto`), otherwise clicks it.
The run also stops at `WEBSCOUT_MAX_PAGES` page loads.

## Run result

```json
{
  "run_id": "run_…", "robot_id": "…", "status": "succeeded | failed | blocked",
  "error": null, "inputs": {…}, "data": {"books": [ … ]},
  "pages_visited": 2, "started_at": "…Z", "finished_at": "…Z", "duration_ms": 2773,
  "log": [{"t_ms": 401, "step": 0, "action": "goto", "info": "…"}]
}
```

`blocked` means the policy stopped the run (allowlist, robots.txt, page limit) or the site showed a CAPTCHA / bot challenge.
