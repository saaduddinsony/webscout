"""Politeness and safety policy: domain allowlist, robots.txt, per-host rate limiting.

Webscout deliberately has no CAPTCHA solving, fingerprint spoofing or stealth mode.
It identifies itself with an honest User-Agent and stops when a site challenges it.
"""

from __future__ import annotations

import asyncio
import time
import urllib.robotparser
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from .config import ROBOTS_TOKEN, Settings


class PolicyError(Exception):
    """Raised when a URL may not be visited."""


class ChallengeDetected(Exception):
    """Raised when a page shows a CAPTCHA or bot challenge. Webscout never tries to solve these."""


def host_matches(host: str, domains: list[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


@dataclass
class _RobotsEntry:
    parser: urllib.robotparser.RobotFileParser | None
    allow_all: bool
    disallow_all: bool
    fetched_at: float


class RobotsCache:
    def __init__(self, settings: Settings, ttl_seconds: int = 3600) -> None:
        self.settings = settings
        self.ttl = ttl_seconds
        self._cache: dict[str, _RobotsEntry] = {}
        self._lock = asyncio.Lock()

    async def _fetch(self, origin: str) -> _RobotsEntry:
        url = origin + "/robots.txt"
        now = time.time()
        try:
            async with httpx.AsyncClient(
                timeout=10, follow_redirects=True, headers={"User-Agent": self.settings.user_agent}
            ) as client:
                resp = await client.get(url)
        except httpx.HTTPError:
            # Unreachable robots.txt: be conservative and treat it as disallow-all.
            return _RobotsEntry(None, False, True, now)
        if resp.status_code in (401, 403):
            return _RobotsEntry(None, False, True, now)
        if 400 <= resp.status_code < 500:
            return _RobotsEntry(None, True, False, now)
        if resp.status_code >= 500:
            return _RobotsEntry(None, False, True, now)
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(resp.text.splitlines())
        return _RobotsEntry(parser, False, False, now)

    async def entry(self, url: str) -> _RobotsEntry:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        async with self._lock:
            cached = self._cache.get(origin)
            if cached and time.time() - cached.fetched_at < self.ttl:
                return cached
            entry = await self._fetch(origin)
            self._cache[origin] = entry
            return entry

    async def can_fetch(self, url: str) -> bool:
        e = await self.entry(url)
        if e.allow_all:
            return True
        if e.disallow_all or e.parser is None:
            return False
        return e.parser.can_fetch(ROBOTS_TOKEN, url)

    async def crawl_delay_ms(self, url: str) -> int:
        e = await self.entry(url)
        if e.parser is None:
            return 0
        delay = e.parser.crawl_delay(ROBOTS_TOKEN)
        return int(float(delay) * 1000) if delay else 0


class RateLimiter:
    """Minimum interval between page loads, per host."""

    def __init__(self) -> None:
        self._last: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def wait(self, host: str, min_interval_ms: int) -> None:
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._last.get(host)
            if last is not None and min_interval_ms > 0:
                remaining = (min_interval_ms / 1000) - (time.monotonic() - last)
                if remaining > 0:
                    await asyncio.sleep(remaining)
            self._last[host] = time.monotonic()


class Policy:
    """Checks every main-frame navigation a robot makes."""

    def __init__(
        self,
        settings: Settings,
        allowed_domains: list[str],
        extra_delay_ms: int = 0,
        robots: RobotsCache | None = None,
        limiter: RateLimiter | None = None,
    ) -> None:
        self.settings = settings
        self.allowed_domains = [d.lower() for d in allowed_domains]
        self.extra_delay_ms = extra_delay_ms
        self.robots = robots or RobotsCache(settings)
        self.limiter = limiter or RateLimiter()

    async def check(self, url: str) -> None:
        p = urlparse(url)
        if p.scheme not in ("http", "https"):
            raise PolicyError(f"only http(s) URLs are allowed: {url}")
        host = (p.hostname or "").lower()
        if not host_matches(host, self.allowed_domains):
            raise PolicyError(f"{host} is not in this robot's allowed_domains {self.allowed_domains}")
        if self.settings.global_allowed_domains and not host_matches(host, self.settings.global_allowed_domains):
            raise PolicyError(f"{host} is not in WEBSCOUT_ALLOWED_DOMAINS")
        if self.settings.respect_robots_txt and host not in self.settings.robots_txt_exempt_hosts:
            if not await self.robots.can_fetch(url):
                raise PolicyError(f"robots.txt disallows {url} for {ROBOTS_TOKEN}")

    async def before_navigation(self, url: str) -> None:
        await self.check(url)
        host = (urlparse(url).hostname or "").lower()
        delay = max(self.settings.min_delay_ms, self.extra_delay_ms)
        if self.settings.respect_robots_txt and host not in self.settings.robots_txt_exempt_hosts:
            delay = max(delay, await self.robots.crawl_delay_ms(url))
        await self.limiter.wait(host, delay)
