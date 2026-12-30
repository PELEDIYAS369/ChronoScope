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

By default anyone who can reach the server can read the data behind `/dashboard`,
`/map` and `/globe`. `CHRONOSCOPE_PAGES_NEED_KEY=1` puts them behind the API key;
without it, run the server only on a trusted network. Starting an ingest always
needs the key.
Cross-origin browser access is off unless `CHRONOSCOPE_CORS_ORIGINS` lists
origins, so other web sites cannot call these endpoints from a visitor's browser.

## Threat model and security pack

[docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md) lists what ChronoScope protects against and
what it leaves to the operator. Each offline bundle (`scripts/make_offline_bundle.py`) carries a CycloneDX
software bill of materials, a pip-audit report and a licence report made from a test install of that bundle.
A dated copy is in [docs/security/snapshot-2026-12-11](docs/security/snapshot-2026-12-11). This is the
developer's own description, not an outside audit or certification.

## Supported Versions

| Version | Supported |
|---|---|
| Newest release (0.5.x) | ✅ Yes |
| Older | ❌ No, please update |

## Disclosure Policy

We ask that you do not publicly disclose a vulnerability until we have had a reasonable opportunity to address it.
