"""Optional Google Sheets export using a service account you supply.

Install the extra (`pip install webscout[sheets]`, which adds google-auth, Apache-2.0) and set
WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON to the key file path (or the JSON itself). Share the target
spreadsheet with the service account's client_email. Nothing is sent to Google unless you call an export.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable
from urllib.parse import quote

import httpx

from .config import Settings
from .export import rows_to_values

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


class SheetsNotConfigured(RuntimeError):
    pass


def _service_account_info(settings: Settings) -> dict[str, Any]:
    raw = settings.google_service_account
    if not raw:
        raise SheetsNotConfigured("Google Sheets export is off: set WEBSCOUT_GOOGLE_SERVICE_ACCOUNT_JSON")
    if raw.strip().startswith("{"):
        return json.loads(raw)
    if not os.path.exists(raw):
        raise SheetsNotConfigured(f"service account file not found: {raw}")
    with open(raw) as f:
        return json.load(f)


def default_token_provider(settings: Settings) -> str:
    info = _service_account_info(settings)
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
    except ImportError as e:  # pragma: no cover - depends on optional extra
        raise SheetsNotConfigured("install the sheets extra: pip install 'webscout[sheets]'") from e
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    creds.refresh(Request())
    return creds.token


async def append_rows(
    settings: Settings,
    spreadsheet_id: str,
    sheet: str,
    rows: list[dict[str, Any]],
    header: bool = True,
    token_provider: Callable[[Settings], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    _service_account_info(settings)  # fail fast when not configured
    token = (token_provider or default_token_provider)(settings)
    values = rows_to_values(rows, header=header)
    rng = quote(f"{sheet}!A1", safe="")
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet_id, safe='')}/values/{rng}:append"
           "?valueInputOption=RAW&insertDataOption=INSERT_ROWS")
    async with httpx.AsyncClient(timeout=30, transport=transport) as client:
        resp = await client.post(url, json={"values": values}, headers={"Authorization": f"Bearer {token}"})
    if resp.status_code >= 300:
        raise RuntimeError(f"Sheets API error {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    return {"ok": True, "rows_written": len(values) - (1 if header else 0),
            "updated_range": body.get("updates", {}).get("updatedRange")}
