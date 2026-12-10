# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in ChronoScope, please report it responsibly.

**Email:** chronoscope.ai@gmail.com

**Please include:**
- Description of the vulnerability
- Steps to reproduce
- Potential impact

We will acknowledge receipt within 48 hours and provide an initial assessment within 7 days.

## Scope

ChronoScope's security-relevant components include:

- **Audit log** — SHA-256 hash chain of all audit entries; HMAC-SHA256
  signatures when `CHRONOSCOPE_AUDIT_KEY` is set; optional append-only file
  storage that is re-verified on load
- **API authentication** — `X-API-Key` header checked against keys in
  `CHRONOSCOPE_API_KEYS` (no keys in the code; unset means every protected
  endpoint refuses requests)
- **Data integrity** — Immutable telemetry packet design
- **Input validation** — All ingested data validated against domain contracts

Known gap: the `/dashboard`, `/map` and `/globe` pages and their data endpoints
are not behind the API key yet, so run the server only on a trusted network.
Cross-origin browser access is off unless `CHRONOSCOPE_CORS_ORIGINS` lists
origins, so other web sites cannot call these endpoints from a visitor's browser.

## Supported Versions

| Version | Supported |
|---|---|
| 0.1.x (current) | ✅ Yes |

## Disclosure Policy

We ask that you do not publicly disclose a vulnerability until we have had a reasonable opportunity to address it.
