"""Optional LLM helpers (off by default).

Works with any OpenAI-compatible chat endpoint: a local model (Ollama: http://localhost:11434/v1,
llama.cpp, vLLM, LM Studio) or a hosted API with your own key. Enable with:

    WEBSCOUT_LLM_ENABLED=1 WEBSCOUT_LLM_BASE_URL=... WEBSCOUT_LLM_MODEL=... [WEBSCOUT_LLM_API_KEY=...]

The LLM is never used while a robot runs. It only helps at build/repair time, and every selector it
proposes is checked against the live page before it is offered. Page HTML sent to the model is
trimmed (scripts/styles removed, size capped); with a local model nothing leaves your machine.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .config import Settings

FIELD_NAME_RE = re.compile(r"[^a-z0-9]+")


class LLMNotConfigured(RuntimeError):
    pass


def _snake(name: str) -> str:
    s = FIELD_NAME_RE.sub("_", str(name).lower()).strip("_")[:40]
    return s or "field"


def _json_from(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError(f"LLM did not return JSON: {text[:200]}")
        return json.loads(m.group(0))


class LLM:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport

    @property
    def ready(self) -> bool:
        return self.settings.llm_ready()

    async def chat_json(self, system: str, user: str) -> Any:
        if not self.ready:
            raise LLMNotConfigured(
                "LLM helpers are off. Set WEBSCOUT_LLM_ENABLED=1, WEBSCOUT_LLM_BASE_URL and WEBSCOUT_LLM_MODEL "
                "(local model or your own key)."
            )
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        body = {
            "model": self.settings.llm_model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds, transport=self.transport) as client:
            resp = await client.post(url, json=body, headers=headers)
        if resp.status_code >= 300:
            raise RuntimeError(f"LLM endpoint error {resp.status_code}: {resp.text[:300]}")
        return _json_from(resp.json()["choices"][0]["message"]["content"])

    async def name_fields(self, fields: dict[str, Any], preview: list[dict[str, Any]]) -> dict[str, str]:
        """Return {old_name: better_snake_case_name}. Selectors are untouched."""
        system = ("You name columns for a web-scraped table. Reply with JSON only: "
                  '{"names": {"<old>": "<new_snake_case>"}}. Keep names short, descriptive, unique, snake_case.')
        user = json.dumps({"fields": list(fields), "sample_rows": preview[:3]}, ensure_ascii=False, default=str)[:6000]
        out = await self.chat_json(system, user)
        names = out.get("names", out) if isinstance(out, dict) else {}
        mapping: dict[str, str] = {}
        used: set[str] = set()
        for old in fields:
            new = _snake(names.get(old, old)) if isinstance(names.get(old, old), str) else _snake(old)
            base, i = new, 2
            while new in used:
                new = f"{base}_{i}"
                i += 1
            used.add(new)
            mapping[old] = new
        return mapping

    async def propose_selectors(self, issue: dict[str, Any], html: str) -> list[str]:
        system = (
            "You repair CSS selectors for a web scraper. Given an HTML excerpt and a selector that no longer "
            "matches, propose up to 3 replacement CSS selectors. "
            + ("Field selectors are RELATIVE to one list item (the HTML is that item). " if issue.get("kind") == "field" else "")
            + 'Reply with JSON only: {"selectors": ["...", "..."]}. Prefer stable classes/attributes over positions.'
        )
        user = json.dumps({"broken_selector": issue.get("selector"), "kind": issue.get("kind"),
                           "field": issue.get("field"), "attr": issue.get("attr"),
                           "example_of_old_value": issue.get("example")}, ensure_ascii=False)
        user += "\n\nHTML:\n" + html[:6000]
        out = await self.chat_json(system, user)
        sels = out.get("selectors", []) if isinstance(out, dict) else []
        return [s for s in sels if isinstance(s, str) and s.strip()][:3]
