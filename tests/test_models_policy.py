import asyncio
import time

import pytest
from pydantic import ValidationError

from webscout.models import Robot
from webscout.policy import Policy, PolicyError, RateLimiter, host_matches


def test_allowed_domains_derived_from_start_url():
    r = Robot.model_validate(
        {"id": "a", "name": "a", "inputs": {"start_url": "https://Books.ToScrape.com/x"}, "steps": [{"action": "goto", "url": "{{start_url}}"}]}
    )
    assert r.allowed_domains == ["books.toscrape.com"]


def test_secret_env_must_use_prefix():
    with pytest.raises(ValidationError):
        Robot.model_validate(
            {"id": "a", "name": "a", "allowed_domains": ["x.com"], "steps": [{"action": "fill", "selector": "#p", "value_env": "GITHUB_TOKEN"}]}
        )
    Robot.model_validate(
        {"id": "a", "name": "a", "allowed_domains": ["x.com"], "steps": [{"action": "fill", "selector": "#p", "value_env": "WEBSCOUT_SECRET_PW"}]}
    )


def test_bad_robot_id_and_unknown_action():
    with pytest.raises(ValidationError):
        Robot.model_validate({"id": "Bad Id", "name": "x", "allowed_domains": ["x.com"], "steps": [{"action": "goto", "url": "https://x.com"}]})
    with pytest.raises(ValidationError):
        Robot.model_validate({"id": "ok", "name": "x", "allowed_domains": ["x.com"], "steps": [{"action": "solve_captcha"}]})


def test_host_matches_subdomains_only():
    assert host_matches("shop.example.com", ["example.com"])
    assert host_matches("example.com", ["example.com"])
    assert not host_matches("badexample.com", ["example.com"])
    assert not host_matches("example.com.evil.io", ["example.com"])


def test_policy_allowlist_and_robots_txt(site, settings):
    policy = Policy(settings, ["127.0.0.1"])
    asyncio.run(policy.check(f"{site}/products.html"))
    with pytest.raises(PolicyError, match="robots.txt"):
        asyncio.run(policy.check(f"{site}/private/secret.html"))
    with pytest.raises(PolicyError, match="allowed_domains"):
        asyncio.run(policy.check("https://example.org/"))
    with pytest.raises(PolicyError, match="http"):
        asyncio.run(policy.check("file:///etc/passwd"))


def test_global_allowlist(site, settings):
    settings.global_allowed_domains = ["books.toscrape.com"]
    with pytest.raises(PolicyError, match="WEBSCOUT_ALLOWED_DOMAINS"):
        asyncio.run(Policy(settings, ["127.0.0.1"]).check(f"{site}/products.html"))


def test_rate_limiter_spaces_requests():
    async def go():
        rl = RateLimiter()
        t0 = time.monotonic()
        for _ in range(3):
            await rl.wait("h", 200)
        return time.monotonic() - t0

    assert asyncio.run(go()) >= 0.38
