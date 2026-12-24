# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — API Security
API key authentication and rate limiting.

Valid keys are read from the CHRONOSCOPE_API_KEYS environment variable
(comma-separated). No key is written in the code. If the variable is unset
or empty, every protected endpoint refuses requests (fail closed) instead of
falling back to a default key.

Make a key with:
    python -c "import secrets; print(secrets.token_urlsafe(32))"
"""

from __future__ import annotations
import os
import secrets
from datetime import datetime, timezone
from collections import defaultdict
from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader
import structlog

logger = structlog.get_logger(__name__)

API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)

# Environment variable that holds the comma-separated list of valid keys.
API_KEYS_ENV = "CHRONOSCOPE_API_KEYS"

# Rate limiting — requests per minute per API key
RATE_LIMIT_RPM = 60
_request_counts: dict[str, list[datetime]] = defaultdict(list)


def configured_api_keys() -> frozenset[str]:
    """
    Return the valid API keys from the environment.

    Read on every call, so keys can be rotated by changing the environment
    and restarting workers, and tests can set them per test.
    """
    raw = os.environ.get(API_KEYS_ENV, "")
    return frozenset(key.strip() for key in raw.split(",") if key.strip())


def _matches_any(candidate: str, keys: frozenset[str]) -> bool:
    """Compare against every key in constant time, so timing leaks nothing."""
    found = False
    for key in keys:
        if secrets.compare_digest(candidate.encode(), key.encode()):
            found = True
    return found


def verify_api_key(api_key: str | None = Security(API_KEY_HEADER)) -> str:
    """
    Verify API key is present and valid.
    Returns the key if valid; raises 503 if the server has no keys
    configured, 401 if the key is missing or wrong, 429 if rate limited.
    """
    keys = configured_api_keys()
    if not keys:
        logger.error("no_api_keys_configured", env_var=API_KEYS_ENV)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"No API keys are configured on this server. Set {API_KEYS_ENV}.",
        )

    if api_key is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required. Provide X-API-Key header.",
        )

    if not _matches_any(api_key, keys):
        # No part of the rejected key is logged.
        logger.warning("invalid_api_key_attempt")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )

    # Rate limiting check
    now = datetime.now(timezone.utc)
    window_start = now.timestamp() - 60  # 1 minute window

    # Clean old requests
    _request_counts[api_key] = [
        ts for ts in _request_counts[api_key]
        if ts.timestamp() > window_start
    ]

    if len(_request_counts[api_key]) >= RATE_LIMIT_RPM:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Max {RATE_LIMIT_RPM} requests/minute.",
        )

    _request_counts[api_key].append(now)
    return api_key


PAGES_NEED_KEY_ENV = "CHRONOSCOPE_PAGES_NEED_KEY"


def pages_need_key() -> bool:
    """True when the data behind /dashboard, /map and /globe should need an API key too."""
    return os.environ.get(PAGES_NEED_KEY_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def verify_page_key(api_key: str | None = Security(API_KEY_HEADER)) -> str | None:
    """Check the API key for page data, but only when CHRONOSCOPE_PAGES_NEED_KEY is on."""
    if not pages_need_key():
        return None
    return verify_api_key(api_key)


# Pages put this in their script: it sends the key kept for the tab, and on a 401 asks
# for the key once and tries again. Only the person at the page can type it.
KEY_FETCH_JS = """
// Names from outside (callsigns, satellites, parameters) go into the page as text, never as HTML
function plain(x) {
  if (typeof x === 'string') return x.replace(/[&<>"'`]/g, c => '&#' + c.charCodeAt(0) + ';');
  if (Array.isArray(x)) return x.map(plain);
  if (x && typeof x === 'object') return Object.fromEntries(Object.entries(x).map(([k, v]) => [plain(k), plain(v)]));
  return x;
}
async function keyFetch(url, opts = {}) {
  const send = () => {
    const key = sessionStorage.getItem('chronoscopeKey');
    const headers = Object.assign({}, opts.headers || {}, key ? { 'X-API-Key': key } : {});
    return fetch(url, Object.assign({}, opts, { headers }));
  };
  let res = await send();
  if (res.status === 401) {
    sessionStorage.removeItem('chronoscopeKey');
    const key = (window.prompt('API key for this server (from CHRONOSCOPE_API_KEYS):') || '').trim();
    if (key) { sessionStorage.setItem('chronoscopeKey', key); res = await send(); }
  }
  return res;
}
"""
