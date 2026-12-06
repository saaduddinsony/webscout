# Contributing

Thanks for helping. Ground rules:

1. **License.** Contributions are accepted under the Apache License 2.0 (see section 5 of the license).
2. **Dependencies.** Runtime and dev dependencies must be Apache-2.0, MIT, BSD, or similarly permissive.
   No GPL, AGPL, SSPL, or BSL code or dependencies. Do not copy code from copyleft scraping projects.
3. **Policy features stay on.** Pull requests that add CAPTCHA solving, fingerprint spoofing, stealth plugins,
   residential-proxy rotation for evasion, or ways to skip robots.txt for real sites will be declined.
4. **Tests.** Run `python -m pytest -q`. New features need a test against the local fixture site
   (`tests/fixtures/site`). Do not add tests that hit third-party sites, other than the opt-in `live` tests on
   books.toscrape.com.
5. **Secrets.** Never commit credentials. Use `WEBSCOUT_SECRET_*` environment variables.
