# ChronoScope — Current Status

## Roadmap: toward a tool operators can rely on (set 2026-12-07)

1. **More missions:** test until results hold across spacecraft. *In progress:* ESA
   Missions 1 and 2 passed (2 is a small sample); Mission3 was a tie: too easy to
   separate us from a simple method (EXP-016).
2. **Detection:** find anomalies automatically, cut false alarms, test fairly again.
   *First try failed* (EXP-015): no better than a tuned simple threshold. A second
   method passed on pre-cut segments (EXP-018); not yet tried on a live stream.
3. **Pilot:** a real CubeSat team, live telemetry. *Kit built* (DEC-021,
   docs/PILOT_QUICKSTART.md, docs/PILOT_RUNBOOK.md); a team is the missing part.
4. **Paper** and outside review.
5. **Product:** reliability, security, docs, easy interface.

Every test: commit a dated plan first, run once, report failures too.

## Waiting on Utsav (do these at your PC, then tell Claude in the chat)

Updated 2026-12-07. Big picture: docs/ROADMAP.md.

1. **Merge** the `claude/project-thread-r11cte` branch again: it has the fixes from the final check.
2. **Read and send the mini-reports** in `E:\ChronoScope-outreach`.
3. **Check the results yourself** when you like: docs/CHECK_IT_YOURSELF.md (about 30 minutes).
4. *No rush (see docs/ROADMAP.md):* ask a lawyer about the GPL/AGPL licenses,
   plan the company registration, start looking for a co-founder.

Done 2026-12-07: install, trust fixes, EXP-012 result, pull requests 24-28 merged,
`tests.yml` added, ESA-Mission2 and ESA-Mission3 downloaded.

When done, say in the chat: "read STATUS.md and let's continue."

---

**Last updated:** 2026-12-07
**Final check before outreach (2026-12-07):** seven bugs fixed (worst: live mode re-read a whole day from the team's server every minute); the README was out of date and is rewritten to match EXP-011 to EXP-018 (wording rules: DEC-024). Storm results in the mini-reports matched a recount with separate code; their wording about reset counts and scheduled reboots was corrected, and UWE-4's is now "cannot tell". Fit for a free pilot, not yet for paid work: no customer test, licence or contract. 716 tests passing; CI was green on main (6429c28). The live Yamcs job failed on the pull-request run of a3a441a because the Yamcs test server answered with an internal error; other runs pass. Outreach: contact addresses checked on public pages, nothing sent; waiting for Utsav's approval.

**Growth kit (2026-12-07, DEC-023):** focus is now on paying pilots. One-command install without GPL/AGPL packages, Dockerfile, Grafana and Yamcs alarms start a report, one-screen report summary, runbook. GitHub Actions tests the install on three systems and the readers on real InfluxDB, Grafana and Yamcs servers. Not tested: a real team's data or server. Seven mini-reports for outreach are on Utsav's PC in `E:\ChronoScope-outreach` (not in git). 709 tests passing.

**EXP-017 COMPLETE (2026-12-07): PASS, with a catch.** "An unusual command came just before" separates Rare Events from Anomalies: balanced accuracy 0.912 on Mission1's unseen years and 0.914 on Mission2 (0.5 = no information). The Mission2 number is too favourable: the fair later half gives 0.794 with 6 anomalies, and it needs a list of past events. A hint, not a cause (DEC-022); now in pilot reports.

**EXP-018 COMPLETE (2026-12-07): PASS, with a catch.** Spotting abnormal one-channel segments on ESA's OPS-SAT CubeSat (new to us): AUC-PR 0.890 (CI 0.843 to 0.931) against 0.779 for the paper's best unsupervised method; 91 of 113 found, 20 false alarms in 416 normal segments. But ours learns from known-normal data; without that it drops to 0.541. Supervised methods reach 0.979. Pre-cut segments, not live detection: EXP-015 still stands. Next step: a new plan for a continuous stream, on data not used before. Status channels: Missions 1 and 2 have no labelled ones, so no better test without a pilot.

**Comparing with others:** the project file research/competitor-comparison-2026-12.md (not in this repo) covers competitors. Our 51/55 is not comparable with the channel scores in the ESA-ADB paper: those methods also had to detect the event themselves. The fair comparison is GlobalSTD given the event time.

**Pilot kit v1 (2026-12-07, DEC-021):** `python -m src.chronoscope.cli pilot` imports CSV, Parquet, SatNOGS, InfluxDB and Yamcs telemetry, checks it, ranks affected channels with the frozen method, writes reports and has a live mode. Tried on real GRBAlpha data (import, check, storm, ranking at 15 random times: no channel flagged). InfluxDB and Yamcs not tested on a live server. 676 tests passing.

**EXP-016 COMPLETE (2026-12-07): FAIL, could not separate from GlobalSTD.** Mission3 status words as 0/1: an affected channel in the top 3 for 4 of 4 test anomalies (chance 1.3), but GlobalSTD also got 4 of 4. Rare events 15 of 15 vs 13, not conclusive. Very small, easy sample. 603 tests passing.

**EXP-014 (2026-12-07): NO VERDICT.** All 24 ESA-Mission3 target channels hold status words, not numbers, so neither our method nor GlobalSTD applies. Nothing was scored. EXP-016 then tried the words as 0/1.

**EXP-015 COMPLETE (2026-12-07): FAIL.** Automatic detection on ESA-Mission1's unseen 7 years: 34 of 55 anomalies and 19 of 36 rare events found, 18 false alarms in 84 months (0.21 a month). Two of three goals met, but F0.5 0.707 only ties a tuned GlobalSTD threshold (0.700; difference 95% CI -0.120 to +0.146), and on ESA-Mission2 it loses (0.946 vs 0.990). See DEC-020: no retuning on these data. 599 tests passing.

**EXP-013 COMPLETE (2026-12-07): PASS, small sample.** The frozen EXP-012 method, not retuned, on a second spacecraft (ESA-Mission2): an affected channel in the top 3 for 5 of 6 test anomalies, vs 1.4 by chance and 1 for GlobalSTD. Weaker on a larger secondary sample: 19 of 25 vs 14 for GlobalSTD (17 when run ESA's way), not conclusive. Next: write-up and pilots (docs/ROADMAP.md).

**EXP-012 COMPLETE (2026-12-07): PASS.** On 55 unseen ESA-Mission1 anomalies, ChronoScope put an affected channel in its top 3 for 51 (93%), vs 18.9 by chance and 32 for GlobalSTD (+34.5 points, 95% CI +21.8 to +47.3). Method frozen and pushed before the single test run (DEC-019). Limits: needs the event time; affected channel, not root cause; one mission; on few-channel events a "usual suspects" guess does as well (21 vs 19 of 23). 589 tests passing. 

**Earlier session (2026-12-07):** Outside review + trust fixes (DEC-018): clean install (safety dropped, filelock 4.3.3, pip-audit clean), GitHub Actions CI, API keys from CHRONOSCOPE_API_KEYS (fail closed), HMAC-signed and file-saved audit log with `cli audit --file`, honest demo/README/INSTALLATION/CONTRIBUTING wording. **575 tests passing.** Review verdict: strong engineering and honesty, but root-cause finding on real spacecraft telemetry is unproven (EXP-008/010) and GPL/AGPL dependencies block a closed-source sale. Full review, scorecard and dated plan: **docs/ROADMAP.md** (visual copy on a private claude.ai Whiteboard).

**Next session (new list):** (1) Utsav: the "Waiting on Utsav" list at the top of this file. (2) License decision with a lawyer: Tigramite GPL-3.0, satnogs-decoders AGPL-3.0 (options: sell reports you run yourself; open-source the engine and sell support; replace those parts). (3) ~~EXP-012~~ DONE: PASS, and EXP-013 (ESA-Mission2) PASS. (4) Put /dashboard, /map, /globe behind the API key. (5) ~~Finish EXP-011~~ DONE: null result.

**Previous session:** (1) Wrote the job / sales / scale plan (DEC-013). (2) Built the first real-spacecraft-telemetry path: src/chronoscope/spacecraft/esa_adb.py reads the ESA Anomalies Dataset and diagnoses each labelled event (which channel deviated first, telecommands just before it, optional PCMCI) -- DEC-014. 11 new tests, 522 passing. Finding: ESA anonymised the timelines, so ESA data cannot be joined with space weather (EXP-008).

**EXP-011 COMPLETE (2026-12-07): null result.** 8 CubeSats pooled: storms (Kp >= 5) do not detectably change reset rates, ratio 0.96 (95% CI 0.83-1.11); Kp >= 6: 0.99 (0.78-1.24). Increases above ~11% are ruled out by the planned analysis; a stricter unplanned check (gaps <= 3 h) only rules out above ~1.6x. The crude ratio (1.18) was confounding. Next, if pursued: solar protons / South Atlantic Anomaly instead of Kp. GreenCube and UmKA-1 exports can be added later. 577 tests pass in the working folder (including not-yet-committed DEC-018 work).

**Update 2026-12-06:** EXP-008 COMPLETE on real ESA-Mission1 telemetry (E:\ESA-AD). Labelled-only run: deviation in 180/196, median first onset -14.5 min, telecommand just before in 54/74 Rare Events vs 19/106 Anomalies (corrected). All-channel rerun (new --all-channels flag, 544 tests now): first deviating channel is a labelled one in only 37/196 = chance level (~38.5); the -30 min 'lead' is an artefact of the search window. => the plain z>4 onset rule is NOT a root-cause finder on 76 channels; EXP-010 tried exactly that (calibration, evidence ranking, 60 quiet windows): **FAIL** -- 20/196 (evidence) and 44/196 (time) vs 41 by chance; short events look like quiet windows (19 vs 18 channels). Next: learn normal behaviour from weeks of data, tune on early mission, test once on the rest. EXP-009 (SatNOGS GRBAlpha, full export 2021-03 -> 2025-06): COMPLETE, **null result** -- 5 resets in 1,503 storm hours vs 256 in 33,204 quiet hours, ratio 0.43 (0.14-1.02), and ~1.1 once the mission-long decline in resets is controlled for. No reset during Gannon. Next: solar protons / South Atlantic Anomaly instead of Kp, and more satellites for power.

**Next session (old list):** (1) Utsav: download ESA-Mission1 from https://doi.org/10.5281/zenodo.12528696 (3.5 GB, put it on E:), then run `python -m src.chronoscope.spacecraft.esa_adb --root E:\ESA-AD\ESA-Mission1 --all --json exp008.json` and share the JSON -> fill EXP-008. (2) Claude: SatNOGS adapter for CubeSat telemetry with REAL dates -> space-weather cross-check. (3) README "Pilot" section + pilot email + CubeSat team list. (4) ~~requirements.txt does not install cleanly~~ DONE 2026-12-07 (DEC-018): safety dropped, filelock 4.3.3.

---

## Where We Are Right Now

**Phase:** Phase 3 (production integration). Phase 1 (foundation) and Phase 2 (causal engine) complete; explanation generator + performance optimization done; audit-chain and REST API remaining.

**Codebase health:**
- 676 tests passing (2026-12-07); GitHub Actions workflow on main
- HAPI ingester column mapping verified (DEC-005)
- Corpus storage layer implemented, unit-tested, AND populated with real data (DEC-004 fully executed)
- **Historical DSCOVR corpus built: 271.4M MAG rows + 1.38M plasma rows across 3,601 days (2016-07-27 -> 2026-06-05), zero failed days**
- Corpus validated against ground truth (Sept 2017 G4 storm) — see EXPERIMENTS.md EXP-001
- `pyarrow==24.0.0` and `duckdb==1.5.3` added to `requirements.txt`

**Strategic direction unchanged** — automated causal root-cause diagnosis (DEC-003).

---

## What's Working

- Telemetry ingestion: live DSCOVR (SWPC), archive DSCOVR (HAPI), ACE, CelesTrak, OpenSky
- HAPI archive ingester with verified column mapping (DEC-005)
- **NEW: Corpus persistence layer** (`src/chronoscope/corpus/storage.py`):
  - `write_partitioned_parquet(packets, root, ...)` — writes year/month-partitioned Parquet files with zstd compression
  - `CorpusReader(root)` — DuckDB-backed SQL query helper; exposes `mag` and `plasma` views, plus `count()` and `time_range()` convenience methods
  - HAPI fill-value filtering (`-1.0E31` and NaN) — on by default, can be disabled
  - Plasma DQF gate (drop rows with `data_quality_flag != 0`) — on by default
  - Honest `WriteReport` per instrument with `rows_seen / rows_written / rows_dropped_fill / rows_dropped_dqf`
  - Idempotent writes (re-writing the same data overwrites cleanly, no duplicates)
  - Empty-corpus reads return zero rows (no crash on fresh trees)
- Deterministic replay, audit chain, anomaly detection, REST API, CLI, reporter — unchanged

## What's NOT Working / Missing

- ~~Storage layer not yet exercised against real DSCOVR data.~~ DONE 2026-06-03: smoke-tested against real CDAWeb data for 2018-03-15. MAG 86,378 rows written (22 fill-dropped), plasma 1,440 rows written (0 dropped), both round-trip cleanly via CorpusReader. This surfaced and fixed the plasma nanosecond-timestamp bug (see below).
- ~~No bulk-backfill script.~~ DONE 2026-06-06: `scripts/build_dscovr_corpus.py` (commit 9d773a2), daily chunking, resumable per-day checkpoint. Ran the full window clean: 3,601 days, 0 failures.
- **No post-2019 plasma source** — `DSCOVR_H1_FC` ends 2019-06-27; corpus plasma stops there. Now formalized in DEC-006 (deferred to NOAA NCEI).
- ~~No packaged corpus sanity checks.~~ DONE 2026-06-06: `src/chronoscope/corpus/validation.py` runs coverage / |B|-consistency / physical-range checks over the whole corpus (console + JSON, CI exit code). It found 647 implausible plasma density rows; fixed via DEC-007 gate + in-place cleanup. Corpus now passes ALL checks.
- No causal inference, no ML models, no web UI.

---

## Next Up

### Phase 1: Foundation for ML work (current focus)

- [x] Build historical DSCOVR archive ingester (HAPI path)
- [x] Validate ingester against live CDAWeb HAPI (DEC-005)
- [x] Add `pyarrow` and `duckdb` to `requirements.txt`
- [x] Corpus persistence layer (Parquet writer + DuckDB query helper + filtering)
- [x] **Smoke-test storage against real data** (DONE 2026-06-03):
  - Pulled 2018-03-15 (inside H1_FC window), piped into `write_partitioned_parquet`
  - MAG: 86,400 seen / 86,378 written / 22 fill-dropped / 0.0% drop. File 5.7 MB.
  - Plasma: 1,440 seen / 1,440 written / 0 dropped / 0.0% drop. File 81 KB.
  - **Found + fixed plasma nanosecond-timestamp bug** (commit fec9770): CDAWeb emits 9-digit fractional seconds; strptime %f caps at 6, so every plasma row was silently dropped. Rewrote `_parse_hapi_time` via fromisoformat + truncation. 4 regression tests added.
- [x] **Bulk-backfill script** — `scripts/build_dscovr_corpus.py` (DONE 2026-06-06, commit 9d773a2):
  - Walks the date range ONE DAY at a time (month-sized requests time out at CDAWeb)
  - Per-day JSON checkpoint; resumes on restart; retry-then-skip with --retry-failed
  - Honors exact --start/--end (fixed a month-flooring bug from the first draft)
  - FULL RUN COMPLETE: 3,601 days, 271.4M MAG + 1.38M plasma rows, 0 failures.
    cumulative_mag_dropped_fill=7,871,567 (real data gaps); plasma_dropped_dqf=60,315.
  - Tail (~last 2 weeks) writes zero rows: definitive data lags real-time, HAPI
    returns a 1201 'no data' status. Cosmetic TODO: skip that status quietly
    instead of emitting magnetic_parse_failed warnings on the header lines.
- [x] **Corpus sanity-check helpers** — `src/chronoscope/corpus/validation.py` (DONE 2026-06-06):
  - coverage (per-day rows vs theoretical max), b_field_consistency (|B| vs
    components, whole corpus), physical_ranges (DEC-007 bounds), optional
    precise cadence on one day. Console summary + JSON report + CI exit code.
  - Found 647 implausible plasma density rows (EXP-002); fixed via DEC-007
    storage gate + scripts/clean_corpus_plausibility.py (in-place, no re-fetch).
  - Corpus now PASSES all checks. Plasma 1,382,215 -> 1,381,568 after cleanup.
  - Run: python src/chronoscope/corpus/validation.py --root E:\chronoscope_corpus --report corpus_validation.json
- [x] **Validate corpus against ground truth (EXP-001, 2026-06-06):** queried the
  Sept 7-8 2017 G4 storm. Measured min Bz_GSE -33.99 nT, max |B| 34.52 nT, max
  speed 860 km/s vs published DSCOVR record (Bz ~-32.9 GSM, |B| ~34 nT, speed
  ~700+ km/s). Quiet day 2017-09-01 showed max |B| 11 nT. Corpus is faithful.
- [x] Cross-reference NOAA event catalogs (G-storm, Kp/Ap, Richardson & Cane ICME):
  - [x] **Kp/ap geomagnetic labels** (DONE 2026-06-06, DEC-008/EXP-003):
    src/chronoscope/labels/geomagnetic.py fetches GFZ Kp+ap, derives G-scale,
    writes labels/geomagnetic/kp_ap.parquet. CorpusReader registers a `kp` view;
    join via ASOF. Validated: Sept 2017 -> G4, corpus-max Kp 9.0 = May 2024 G5.
    G-storm scale is derived from Kp (not a separate source).
  - [x] **Richardson & Cane ICME labels** (DONE 2026-06-06, DEC-008/EXP-004):
    src/chronoscope/labels/icme.py fetches + parses the R&C HTML table -> 619
    ICME intervals in labels/icme/richardson_cane.parquet. CorpusReader
    registers an `icme` view; interval-join (timestamp BETWEEN icme_start AND
    icme_end). Validated: top-3 Dst events are real superstorms (Nov 2003,
    Gannon May 2024, Mar 2001); ICME + Kp agree on Gannon (Dst -406, Kp 9/G5).
    ~12.4M MAG rows fall inside ICME passages (labeled subset).
  - NOTE: requires lxml (pandas.read_html backend); pinned in requirements.txt.
- [x] **Create labeled training dataset** (DONE 2026-06-10, DEC-009/EXP-005):
  src/chronoscope/corpus/training.py resamples telemetry to a complete hourly
  spine and materializes Kp/g_scale (ASOF) + in_icme/mc_flag/dst (interval join)
  onto it -> derived/hourly_features.parquet. Real run: 84,960 hourly buckets
  2016-07-27..2026-04-05, MAG 90.7%, Kp 100%, plasma 23,672 (pre-2019), 3,837
  in-ICME. corr(bz_min, kp) = -0.549 (negative, as physics predicts; the
  correlational floor PCMCI will improve on). Doubles as the Phase-3 perf item
  (join paid once on ~85k buckets, not 271M rows; build ~45 s).
- [x] **Set up evaluation framework for causal diagnosis accuracy** (DONE 2026-06-10, DEC-010): src/chronoscope/causal/evaluation.py -- known-physics scorecard (gating bz_min->kp must appear; reverse kp->solar-wind forbidden; effect-size floor).

### Phase 2: Initial causal inference

- [x] **Integrate PCMCI (Tigramite)** (DONE 2026-06-10, DEC-010): src/chronoscope/causal/discovery.py runs PCMCI/ParCorr over the feature matrix -> CausalGraph; tigramite pinned.
- [x] **Run initial causal discovery on the corpus** (DONE 2026-06-10, EXP-006): 84,960-row matrix, [bz_min,bt_max,kp], tau_max 6.
- [x] **Validate against known space weather physics** (DONE 2026-06-10, EXP-006): bz_min->kp recovered (lag 1, val -0.181, correct sign, dominant); scorecard PASS at 0.1 effect-size floor. Weak reverse-causation artifacts understood (autocorrelation/common-mode) -- source-level fix is future work.
- [x] **Causal graphs as first-class domain objects** (DONE 2026-06-10, DEC-010): src/chronoscope/causal/graph.py -- CausalGraph (directed lagged edges, serialize, query).

### Phase 3: Production integration

- [ ] Causal engine → audit chain
- [x] **Causal explanation generator** (DONE 2026-06-13, DEC-011/EXP-007): src/chronoscope/causal/explanation.py -- structural model on discovered parents; full + driver-attribution modes; attributes the Gannon Kp-9 to sustained southward Bz.
- [ ] REST API for causal queries
- [x] **Performance optimization** (DONE 2026-06-10, DEC-009): the materialized hourly feature matrix does the expensive interval-join once (~85k rows, ~45 s) instead of recomputing over 271M rows.

**Showcase:** `scripts/causal_demo.py` (DONE 2026-06-13) narrates the full causal pipeline on the corpus -- discovered Bz->Kp + scorecard PASS + Gannon attribution; the README Quick Start leads with it. A public technical write-up is drafted, not yet published.

---

## How to Smoke-Test the Storage Layer (Utsav-side, this/next session)

Quick script you can run from PowerShell once you've pulled this session's changes:

```powershell
# from repo root
.venv\Scripts\activate
pip install -r requirements.txt   # picks up new pyarrow + duckdb

python -c @"
from datetime import datetime, timezone
from pathlib import Path
from src.chronoscope.ingestion.noaa_dscovr_archive import NOAADscovrArchiveIngester
from src.chronoscope.corpus.storage import write_partitioned_parquet, CorpusReader

# One day from inside the H1_FC coverage window (so we get both MAG and plasma)
start = datetime(2018, 3, 15, 0, 0, 0, tzinfo=timezone.utc)
end   = datetime(2018, 3, 16, 0, 0, 0, tzinfo=timezone.utc)

ingester = NOAADscovrArchiveIngester()
packets = ingester.fetch_packets('DSCOVR', start, end)

root = Path('data/corpus_smoke')
reports = write_partitioned_parquet(packets, root)

for inst, r in reports.items():
    print(f'{inst}: seen={r.rows_seen} written={r.rows_written} '
          f'fill_dropped={r.rows_dropped_fill} dqf_dropped={r.rows_dropped_dqf} '
          f'drop_rate={r.drop_rate:.1%}')

with CorpusReader(root) as reader:
    print('mag count :', reader.count('mag'))
    print('plasma count:', reader.count('plasma'))
    print('mag time range:', reader.time_range('mag'))
"@
```

What "sensible" looks like:
- **MAG**: 86,400 rows seen (one per second), most written, a small fraction dropped to fill values during data gaps. File size ~1–3 MB per day under zstd.
- **Plasma**: ~1,440 rows seen (one per minute), most written. File size ~50 KB per day.
- **Drop rate**: anything under ~10% is plausible. Higher than 50% means there's a major data gap that day, which is real but worth knowing about.

If anything looks weird, paste the output back to me and we debug before building the backfill script on top.

---

## Open Questions / Blockers

- ~~Storage strategy.~~ Resolved by DEC-004.
- ~~HAPI column verification.~~ Resolved by DEC-005.
- ~~Post-2019 definitive plasma data.~~ Formalized in DEC-006: deferred to NOAA NCEI; corpus plasma intentionally stops at 2019-06-27 for now. MAG runs to present.
- **ML cofounder timeline.** Same as last session.
- **Pilot customer pipeline.** Plan in DEC-013: university CubeSat teams (free pilots) -> small-sat startups (paid) -> insurers (year 2).

---

## Notes for Repo Maintenance

- GitHub "About" blurb still says "246 tests" — drop the number; the CI badge is now the source of truth.
- Corpus is local only, NOT committed (~17 GB of Parquet). Moved off the full C: drive on 2026-06-06; now lives at `E:\chronoscope_corpus` on Utsav's machine. All backfill/query commands must pass `--root E:\chronoscope_corpus`. The per-day checkpoint moved with it, so re-running resumes (shows already_completed=3601, days_to_process=0). Rebuild from scratch on any machine with `python scripts/build_dscovr_corpus.py --root <path>`.
- `raw.githubusercontent.com` caches aggressively; fresh `git clone` is the source of truth.

---

## How To Use This File

**START of every session:** "read STATUS.md and let's continue." For the big picture (scorecard, plan, targets), read docs/ROADMAP.md.
**END of every session:** Claude updates STATUS.md, DECISIONS.md, EXPERIMENTS.md as needed. Utsav commits and pushes.
