# Security

- The REST API binds to `127.0.0.1` by default. If you expose it, set `WEBSCOUT_API_TOKEN` and put it behind TLS.
- Robots can only read secrets from environment variables named `WEBSCOUT_SECRET_*`. This stops a robot created
  through the API or MCP from typing other environment variables (cloud keys, tokens) into a web page.
- Secret values are redacted from run logs and never written to the database.
- Every main-frame navigation is checked against the allowlist, so a robot cannot be pointed at internal hosts
  unless they are explicitly allowed. Set `WEBSCOUT_ALLOWED_DOMAINS` on shared servers.

Report vulnerabilities privately via GitHub Security Advisories on this repository.
