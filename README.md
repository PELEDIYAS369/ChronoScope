# ChronoScope

[![Tests](https://github.com/PELEDIYAS369/ChronoScope/actions/workflows/tests.yml/badge.svg)](https://github.com/PELEDIYAS369/ChronoScope/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.13-blue)
![Data](https://img.shields.io/badge/data-10yr%20DSCOVR%20corpus-orange)
![License](https://img.shields.io/badge/license-proprietary-red)

**Tell it when your satellite had a problem; it shows which telemetry channels behaved unusually.**

It finds the affected channels, not the cause. The repository also holds a study of ten years of space-weather data.

---

## The Problem

When something goes wrong in a complex mission, operations teams spend a long
time manually reconstructing what happened — digging through CSV exports,
scattered logs, shift notes, and emails — and even then, separating *cause* from
*coincidence* is hard. Was the anomaly driven by the space environment, or by
the hardware? Tools today flag *that* something deviated; they rarely explain
*why*.

ChronoScope helps with the first step: where to look. Explaining *why* is the
long-term goal and is not demonstrated on spacecraft telemetry.

---

## What's Built Today

This section describes what exists and is tested, not a roadmap.

### 1. Causal diagnosis engine — validated on ten years of real data

This is the core of the project. It recovers well-known space-weather physics
from raw data, which shows the pipeline works; it is not a new scientific
finding (published causal studies report the same solar-wind → geomagnetic
links, e.g. Johnson, Wing & Camporeale 2018).

- **Ten-year DSCOVR corpus.** 271.4M magnetometer rows + 1.38M solar-wind plasma
  rows, 2016-07-27 → 2026-06-05 (3,601 days, zero failed days), stored as
  partitioned Parquet and queried via DuckDB. Validated against ground truth:
  the September 2017 G4 storm reads back at min Bz −33.99 nT, max |B| 34.52 nT,
  matching the published DSCOVR record.
- **Three cross-validated label layers.** Geomagnetic Kp and a derived G-scale
  (GFZ Potsdam), and 619 Richardson-Cane ICME intervals. The layers agree
  independently: the May 2024 Gannon superstorm shows up as Kp 9 / G5 *and* as
  the catalog's most geoeffective ICME (Dst −406) in the same window.
- **Causal discovery (PCMCI / Tigramite).** Run on the corpus, the engine
  recovers the textbook coupling — **southward interplanetary field drives
  geomagnetic activity** (bz → Kp, lag 1 hour, correct negative sign, the
  dominant link) — and a known-physics scorecard *rejects* physically-impossible
  reverse causation (the magnetosphere cannot drive the upstream solar wind).
- **Causal attribution.** The engine explains an event by its driver. Example:
  the May 2024 Gannon superstorm (Kp 9, the strongest in the corpus) is
  attributed to **sustained extreme southward IMF — Bz down to −59 nT** over the
  preceding hours, quantified per lag.

### 2. Operational platform — replay · audit · anomaly flags

- **Replay** any past mission moment with deterministic fidelity — same input
  always produces identical output, verified via SHA-256 session fingerprinting.
- **Audit** every operator action in a SHA-256 hash chain. Set
  `CHRONOSCOPE_AUDIT_KEY` and every entry is also HMAC-signed, so editing or
  rebuilding the log without the key is detected. Logs can be saved to an
  append-only file and re-checked with
  `python -m src.chronoscope.cli audit --file <log>`. Without a key, the chain
  catches accidental edits but not a deliberate forger.
- **Detect** anomalies with a rule-based engine (configurable thresholds,
  z-score deviation) where every flag carries a mandatory human-readable
  explanation and a suggested action. *(This layer is rule-based, not a trained
  model; its confidence weights are hand-authored, not empirical success rates.)*
- **Report** investigation summaries in structured JSON and Markdown.

### 3. Spacecraft telemetry: which channels were affected

- Given the time of an anomaly, ranks the channels by how unusual they were
  compared with their own history. Tested on the public **ESA Anomalies Dataset**,
  with each test plan saved before the test ran (docs/EXPERIMENTS.md):
  - ESA-Mission1: an affected channel was in the top 3 for **51 of 55** unseen
    anomalies; 18.9 by chance, 32 for a simple method (EXP-012). On the 23 that
    touched few channels, always guessing the usual suspects did about as well.
  - ESA-Mission2: **5 of 6**; 1.4 by chance, 1 for the simple method. A very small
    sample (EXP-013).
  - ESA-Mission3, status channels: 4 of 4, but **so did the simple method** (EXP-016).
- **What failed:** detecting anomalies automatically did no better than a tuned
  threshold (EXP-015), and the order in which channels react did not point to the
  cause (EXP-008, EXP-010).
- **Not tested:** any customer's satellite.
- The [pilot kit](docs/PILOT_QUICKSTART.md) runs this on CSV, Parquet, InfluxDB, Yamcs
  or SatNOGS data.

The older event tool behind EXP-008:

```bash
python -m src.chronoscope.spacecraft.esa_adb --root <ESA-Mission1> --list
python -m src.chronoscope.spacecraft.esa_adb --root <ESA-Mission1> --event <ID> --pcmci
```

---

## Pilot program: a free report for satellite teams

Running a CubeSat or small satellite and seeing resets, power dips or attitude
glitches you can't explain? Send us **telemetry** (CSV or Parquet, months if
possible) and the **times of the problems**. We send back a free report: which
channels behaved most unusually each time. It shows where to look, not the cause.

Your data is used only for your report and is not shared. Contact:
chronoscope.ai@gmail.com

---

## Validation

Real, reproducible results — every number below comes from running the code on
the real corpus, not from estimates.

**Corpus fidelity (EXP-001):** the Sept 7–8 2017 G4 storm reconstructs at
min Bz_GSE −33.99 nT, max |B| 34.52 nT, max speed 860 km/s; a quiet day reads
max |B| 11 nT.

**Label cross-validation (EXP-003/004):** the corpus-wide Kp maximum of 9.0
lands on the May 2024 Gannon storm, independently confirmed by the ICME catalog
(Dst −406). ~12.4M magnetometer rows fall inside catalogued ICME passages.

**Causal discovery (EXP-006):** PCMCI recovers bz → Kp at lag 1 (correct
negative sign), the strongest cross-variable link, passing a known-physics
scorecard with zero reverse-causation violations at a meaningful effect-size
threshold. The simple correlation floor it improves on is r = −0.549.

**Causal attribution (EXP-007):** the five highest-Kp hours in ten years are all
the Gannon storm; the driver-attribution model assigns them to sustained
southward Bz across the preceding six hours.

```
python -m src.chronoscope.causal.discovery   --root <corpus>            # discover the causal graph
python -m src.chronoscope.causal.explanation  --root <corpus> --exogenous # attribute the top events
```

---

## Honest Scope

What's **validated**: the causal engine recovers known space-weather physics
(solar-wind drivers → geomagnetic activity) from ten years of real data, and is
graded against a falsifiable known-physics scorecard.

What's **next / not yet built**:

- **Finding causes** of spacecraft anomalies, and **detecting** them automatically:
  see section 3.
- **A pilot** with a real satellite team.
- **License review.** The default install has no GPL or AGPL packages; Tigramite
  (GPL-3.0) and satnogs-decoders (AGPL-3.0) are optional (DEC-023).
- **Nonlinear coupling.** The current attribution is linear; on extreme storms
  it over-predicts past the Kp ceiling (Kp saturates at 9). A saturating model
  is planned.
- **REST API for causal queries** and tighter coupling of the causal engine into
  the audit chain.

---

## Architecture

```
NOAA / NASA APIs (public, no API key required)
  │
  ▼
Ingestion Layer ──────── Pluggable adapters (DSCOVR, ACE, CelesTrak, OpenSky)
  │
  ▼
Corpus (Parquet + DuckDB) ─ 10yr partitioned telemetry + cross-validated labels
  │
  ▼
Causal Engine ────────── PCMCI discovery → CausalGraph → known-physics scorecard
  │                       → structural attribution of events to drivers
  ▼
Replay · Audit · Anomaly · Reporter ─ deterministic replay, SHA-256 audit chain,
  │                                    rule-based flags, JSON/Markdown reports
  ▼
CLI + REST API ───────── Unified operator interface
```

---

## Design Principles

**Immutability.** Every telemetry packet is a frozen dataclass; no packet can be
altered after ingestion.

**Determinism.** Same session + same timestamp = identical replay output,
guaranteed via SHA-256 session fingerprinting.

**Falsifiability.** Causal output is graded against a known-physics scorecard
that defines links the engine *must* find and reverse-causation links it must
*never* invent. Results are reported with effect sizes and honest caveats, not
as black-box scores.

**Tamper evidence.** Every audit entry is hash-chained to the previous one and,
when `CHRONOSCOPE_AUDIT_KEY` is set, HMAC-signed with a secret key, so the log
cannot be edited or rebuilt without the key going unnoticed. Entries cut off the
end are caught by comparing the latest hash with a copy kept elsewhere.

---

## Test Coverage

The badge at the top shows the live result from GitHub Actions, which runs the
whole suite on every push and pull request.

```
tests/unit/           — core modules (models, replay, audit, detection, SDK,
                        corpus storage, labels, causal graph/discovery/
                        evaluation/explanation)
tests/integration/    — end-to-end API and reporter pipelines
tests/benchmarks/     — performance at scale (seek latency, throughput)
```

Replay seek performance: ~0.30 ms per seek on 10,000 packets.

---

## Project Structure

```
src/chronoscope/
├── domain/          Models, enums, exceptions, constants
├── ingestion/       Data source adapters (NOAA DSCOVR, CelesTrak, ACE, OpenSky)
├── corpus/          Parquet writer + DuckDB reader, validation, training matrix
├── labels/          Geomagnetic (Kp/G-scale) and Richardson-Cane ICME labels
├── causal/          CausalGraph, PCMCI discovery, known-physics scorecard,
│                    structural attribution / explanation
├── replay/          Deterministic replay engine + cursor
├── ai/              Rule-based anomaly detection (statistical + pattern)
├── audit/           Hash-chained audit log, HMAC signing, file storage
├── api/             FastAPI REST endpoints + security
├── dashboard/       Health snapshot and status
├── reporting/       Report generation
├── observability/   Structured event logging
├── sdk/             Client SDK, webhook support
├── cli.py           Command-line interface
├── controller.py    Orchestration layer
└── reporter.py      JSON + Markdown report generation

scripts/             Corpus backfill + demo scripts (run on real data)
docs/                STATUS / DECISIONS / EXPERIMENTS — full build + decision log
tests/               automated tests (unit + integration + benchmarks)
```

The full engineering log — every decision and every validation experiment — is
in `docs/DECISIONS.md` and `docs/EXPERIMENTS.md`.

---

## Data Sources

| Source | Type | Status |
|---|---|---|
| NOAA DSCOVR | Solar wind plasma + magnetic field | ✅ Live + 10yr archive |
| GFZ Potsdam | Kp / ap geomagnetic indices | ✅ Labels |
| Richardson & Cane | ICME interval catalog | ✅ Labels |
| NOAA ACE | Solar wind backup source | ✅ Ready |
| CelesTrak | Satellite TLE orbital data | ✅ Ready |
| OpenSky Network | Aircraft ADS-B telemetry | ✅ Ready |

---

## Quick Start

To use the pilot kit on satellite telemetry, see [docs/PILOT_QUICKSTART.md](docs/PILOT_QUICKSTART.md). To work on the code:

```bash
git clone https://github.com/PELEDIYAS369/ChronoScope.git
cd ChronoScope
python -m venv .venv
source .venv/bin/activate        # macOS/Linux
# .venv\Scripts\activate          # Windows
pip install -r requirements.txt

# Run all tests
pytest tests/ -q

# Secrets come from the environment, never from the code (don't commit them).
# macOS/Linux:
export CHRONOSCOPE_API_KEYS="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export CHRONOSCOPE_AUDIT_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
# Windows PowerShell:
#   $env:CHRONOSCOPE_API_KEYS  = python -c "import secrets; print(secrets.token_urlsafe(32))"
#   $env:CHRONOSCOPE_AUDIT_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"

# Build the corpus (one-time; resumable; ~17 GB of Parquet on disk)
python scripts/build_dscovr_corpus.py --root <corpus_path>

# Narrated causal-diagnosis demo -- start here (discovered physics + Gannon attribution)
python scripts/causal_demo.py --root <corpus_path>

# Discover the causal graph and attribute the strongest events
python -m src.chronoscope.causal.discovery   --root <corpus_path> --save
python -m src.chronoscope.causal.explanation  --root <corpus_path> --top 5 --exogenous

# Operational CLI
python -m src.chronoscope.cli status
python -m src.chronoscope.cli ingest --spacecraft DSCOVR --hours 2
python -m src.chronoscope.cli audit --file <saved_audit_log.jsonl>

# REST API (endpoints under /api/v1 need an X-API-Key from CHRONOSCOPE_API_KEYS)
python -m uvicorn src.chronoscope.api.app:app --port 8000
```

---

## Deployment

Runs fully on-premise. No cloud dependency. No API keys required for NOAA DSCOVR
data. Standard Python 3.13 environment. Meant to run alongside existing ground
operations tools. The pilot kit reads from Yamcs and InfluxDB and can take Grafana
and Yamcs alarms; no integration with COSMOS or OpenMCT is built yet.
The `/dashboard`, `/map` and `/globe` pages and their data endpoints (including
`POST /dashboard/ingest/...`) are not behind the API key yet, so run the server
only on a trusted network.

---

## License

Proprietary — © 2026 Utsav Sojitra. All rights reserved.
See [LICENSE](LICENSE) for details.

---

## Contact

chronoscope.ai@gmail.com

Built in Toronto, Canada.
