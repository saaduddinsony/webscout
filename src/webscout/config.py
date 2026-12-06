"""Runtime settings. Everything comes from environment variables, never from robot files."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_USER_AGENT = "WebscoutBot/0.1 (+https://github.com/saaduddinsony/webscout)"
ROBOTS_TOKEN = "WebscoutBot"
SECRET_ENV_PREFIX = "WEBSCOUT_SECRET_"


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [p.strip().lower() for p in raw.split(",") if p.strip()]


@dataclass
class Settings:
    home: Path = field(default_factory=lambda: Path(os.environ.get("WEBSCOUT_HOME", Path.home() / ".webscout")))
    db_path: Path | None = None
    user_agent: str = DEFAULT_USER_AGENT
    # Optional global allowlist. When set, a robot may only visit hosts that are on BOTH
    # its own allowed_domains list and this list.
    global_allowed_domains: list[str] = field(default_factory=list)
    respect_robots_txt: bool = True
    min_delay_ms: int = 1000
    max_pages_per_run: int = 50
    max_run_seconds: int = 300
    step_timeout_ms: int = 15000
    max_concurrency: int = 2
    headless: bool = True
    api_token: str | None = None
    # Hosts that skip robots.txt fetching (local fixtures only). Never set this for real sites.
    robots_txt_exempt_hosts: list[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Settings":
        home = Path(os.environ.get("WEBSCOUT_HOME", Path.home() / ".webscout"))
        db = os.environ.get("WEBSCOUT_DB")
        return cls(
            home=home,
            db_path=Path(db) if db else home / "webscout.db",
            user_agent=os.environ.get("WEBSCOUT_USER_AGENT", DEFAULT_USER_AGENT),
            global_allowed_domains=_list("WEBSCOUT_ALLOWED_DOMAINS"),
            respect_robots_txt=_bool("WEBSCOUT_RESPECT_ROBOTS_TXT", True),
            min_delay_ms=_int("WEBSCOUT_MIN_DELAY_MS", 1000),
            max_pages_per_run=_int("WEBSCOUT_MAX_PAGES", 50),
            max_run_seconds=_int("WEBSCOUT_MAX_RUN_SECONDS", 300),
            step_timeout_ms=_int("WEBSCOUT_STEP_TIMEOUT_MS", 15000),
            max_concurrency=_int("WEBSCOUT_MAX_CONCURRENCY", 2),
            headless=_bool("WEBSCOUT_HEADLESS", True),
            api_token=os.environ.get("WEBSCOUT_API_TOKEN") or None,
            robots_txt_exempt_hosts=_list("WEBSCOUT_ROBOTS_TXT_EXEMPT_HOSTS"),
        )

    def resolved_db_path(self) -> Path:
        path = self.db_path or (self.home / "webscout.db")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def screenshots_dir(self) -> Path:
        path = self.home / "screenshots"
        path.mkdir(parents=True, exist_ok=True)
        return path
