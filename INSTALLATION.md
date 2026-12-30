# Installation & Setup Guide

Every command below was checked against the current code on 2026-12-07.

## System Requirements

- **Python 3.11 or newer** (CI tests 3.11 and 3.13 on Linux, 3.12 on Windows and macOS)
- **Operating system:** Windows, macOS or Linux
- **Disk:** a few hundred MB for the code and packages, plus ~17 GB if you build
  the 10-year DSCOVR corpus
- **Network:** needed for live NOAA data, the corpus build and the demos; not
  needed for the tests

## 1. Clone and create a virtual environment

```bash
git clone https://github.com/PELEDIYAS369/ChronoScope.git
cd ChronoScope
python -m venv .venv
source .venv/bin/activate        # macOS/Linux
# .venv\Scripts\activate         # Windows
```

## 2. Install dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
pip check                        # should print: No broken requirements found.
```

## 3. Run the tests

```bash
pytest tests/ -q
```

All tests should pass. They need no network and no secrets. The same suite runs
on GitHub Actions on every push and pull request (see the badge in the README).

## 4. Set your secrets as environment variables

No secret is stored in the code.

| Variable | Used for | If it is not set |
|---|---|---|
| `CHRONOSCOPE_API_KEYS` | Comma-separated keys accepted in the `X-API-Key` header of the `/api/v1` endpoints | Those endpoints answer 503 (fail closed) |
| `CHRONOSCOPE_AUDIT_KEY` | Secret key that HMAC-signs every audit entry | Entries are hash-chained but not signed |
| `CHRONOSCOPE_CORS_ORIGINS` | Comma-separated web origins allowed to call the server from a browser on another site | No cross-origin browser access (the built-in dashboard pages do not need it) |

macOS/Linux:

```bash
export CHRONOSCOPE_API_KEYS="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export CHRONOSCOPE_AUDIT_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
```

Windows PowerShell:

```powershell
$env:CHRONOSCOPE_API_KEYS  = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:CHRONOSCOPE_AUDIT_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Keep the audit key safe: anyone who holds it can sign entries.

## Command-line tool

```bash
python -m src.chronoscope.cli status                                  # system status
python -m src.chronoscope.cli ingest --spacecraft DSCOVR --hours 2    # needs internet
python -m src.chronoscope.cli audit --file audit.jsonl                # check a saved audit log
python -m src.chronoscope.cli audit --file audit.jsonl --expect-latest <hash>
```

`audit --file` re-checks every hash, and every signature when
`CHRONOSCOPE_AUDIT_KEY` is set. Pass the latest hash you kept somewhere else
with `--expect-latest` to also catch entries cut off the end of the file.

To save an audit log to a file from Python:

```python
from src.chronoscope.audit.log import AuditLog, AuditEventType

log = AuditLog(path="audit.jsonl")   # signs entries if CHRONOSCOPE_AUDIT_KEY is set
log.record(AuditEventType.SESSION_CREATED, "operator", {"note": "start"})
print(log.latest_hash)               # keep a copy of this somewhere else
```

Use one writer per file.

## REST API

```bash
python -m uvicorn src.chronoscope.api.app:app --port 8000
```

- Interactive docs: http://localhost:8000/docs
- Health check (no key): `curl http://localhost:8000/api/v1/health`
- Status (key needed): `curl -H "X-API-Key: <one of your keys>" http://localhost:8000/api/v1/status`

Anyone who can reach the server can read the `/dashboard`, `/map` and `/globe`
pages and their data, unless you set `CHRONOSCOPE_PAGES_NEED_KEY=1`: then the data
need the API key too. Starting an ingest always needs it. Set it, or run the server
only on a trusted network.

## Demos (need internet)

```bash
python scripts/sale_demo.py    # live NOAA solar wind -> replay -> rule-based flags -> audit -> report
python scripts/full_demo.py    # a longer walk-through of the same pipeline
```

The anomaly flags in these demos come from hand-written threshold rules, not a
trained model; each flag carries a written reason.

## Causal pipeline (needs the corpus)

```bash
python scripts/build_dscovr_corpus.py --root <corpus_path>    # one-time, resumable, ~17 GB
python scripts/causal_demo.py --root <corpus_path>
```

## Dependency security scan

```bash
pip-audit -r requirements.txt
```

On 2026-12-30 this reported no known vulnerabilities, but it does not know them all: use pyarrow 26.0.1 or newer,
because older ones have a serious flaw in reading Brotli-compressed files (CVE-2026-111497). For the pilot kit as it is installed, see the offline
bundle's security pack (`scripts/make_offline_bundle.py`, docs/PILOT_QUICKSTART.md): its pip-audit report of
2026-12-11 found no known vulnerabilities in the 34 packages installed, and the CycloneDX bill of materials
is in `docs/security/snapshot-2026-12-11/`.

## Troubleshooting

**`ModuleNotFoundError: No module named 'src'`**: run commands from the
repository root (the folder that contains `src/`) with the virtual environment
active.

**The API answers 503**: `CHRONOSCOPE_API_KEYS` is not set in the shell that
started the server.

**The API answers 401**: the `X-API-Key` header is missing, or it is not one of
the keys in `CHRONOSCOPE_API_KEYS`.

**`audit --file` says BROKEN**: the file was changed after it was written, a
line is damaged, or (for a signed log) the key differs from the one used to
write it.

## Support

- Email: chronoscope.ai@gmail.com
