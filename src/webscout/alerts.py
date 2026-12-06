"""Alert delivery: webhooks (signed when WEBSCOUT_WEBHOOK_SECRET is set) and SMTP email (off by default)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

from .config import Settings


async def send_webhook(url: str, payload: dict[str, Any], settings: Settings,
                       transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False, default=str).encode()
    headers = {"Content-Type": "application/json", "User-Agent": settings.user_agent}
    if settings.webhook_secret:
        sig = hmac.new(settings.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        headers["X-Webscout-Signature"] = f"sha256={sig}"
    try:
        async with httpx.AsyncClient(timeout=15, transport=transport) as client:
            resp = await client.post(url, content=body, headers=headers)
        return {"channel": "webhook", "ok": 200 <= resp.status_code < 300, "status": resp.status_code}
    except httpx.HTTPError as e:
        return {"channel": "webhook", "ok": False, "error": f"{type(e).__name__}: {e}"}


def _send_email_sync(to: list[str], subject: str, body: str, settings: Settings) -> None:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from or settings.smtp_user or ""
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_user and settings.smtp_password:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


async def send_email(to: list[str], subject: str, body: str, settings: Settings) -> dict[str, Any]:
    if not settings.email_ready():
        return {"channel": "email", "ok": False, "skipped": "email alerts are off (set WEBSCOUT_EMAIL_ALERTS=1 and WEBSCOUT_SMTP_*)"}
    try:
        await asyncio.to_thread(_send_email_sync, to, subject, body, settings)
        return {"channel": "email", "ok": True, "to": to}
    except (smtplib.SMTPException, OSError) as e:
        return {"channel": "email", "ok": False, "error": f"{type(e).__name__}: {e}"}


def email_body(monitor: dict[str, Any], summary: str, d: dict[str, Any], run_id: str) -> str:
    lines = [f"Webscout monitor '{monitor['name']}' ({monitor['id']}) on robot {monitor['robot_id']}", "",
             f"Summary: {summary}", f"Run: {run_id}", ""]
    for name, ch in d.get("datasets", {}).items():
        lines.append(f"[{name}]")
        for r in ch["added"][:20]:
            lines.append(f"  + {json.dumps(r, ensure_ascii=False, default=str)}")
        for r in ch["removed"][:20]:
            lines.append(f"  - {json.dumps(r, ensure_ascii=False, default=str)}")
        for c in ch["changed"][:20]:
            lines.append(f"  ~ {c['key']}: {json.dumps(c['before'], ensure_ascii=False)} -> {json.dumps(c['after'], ensure_ascii=False)}")
        lines.append("")
    return "\n".join(lines)
