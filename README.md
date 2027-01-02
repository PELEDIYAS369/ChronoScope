# ChronoScope

[![Tests](https://github.com/PELEDIYAS369/ChronoScope/actions/workflows/tests.yml/badge.svg)](https://github.com/PELEDIYAS369/ChronoScope/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Data](https://img.shields.io/badge/data-10yr%20DSCOVR%20corpus-orange)
![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%20%2B%20Free%20Trial-orange)

**Ranks which telemetry channels a spacecraft anomaly affected, tested on real ESA mission data with each test plan fixed before the run.**

Built for small-satellite ground operations.

**Watch the 2-minute video:** what it does, how it was tested, and what doesn't work yet (1:53, with captions; the picture downloads it, 8 MB).

[![The 2-minute video: 51 of 55 anomalies with an affected channel in the top 3](https://raw.githubusercontent.com/PELEDIYAS369/ChronoScope/media/chronoscope-2min.jpg)](https://github.com/PELEDIYAS369/ChronoScope/raw/media/chronoscope-2min.mp4)

**Technical write-up:** [how the tests were set up, what passed and what failed](docs/WRITEUP.md).

**Scoreboard:** [the best result for each job, when it works and fails, and what the next version has to beat](docs/SCOREBOARD.md).

---

## The Problem

When something goes wrong in a complex mission, operations teams spend a long
time manually reconstructing what happened — digging through CSV exports,
scattered logs, shift notes, and emails — and even then, separating *cause* from
*coincidence* is hard. Was the anomaly driven by the space environment, or by
the hardware? Tools today flag *that* something deviated; they rarely explain
*why*.

ChronoScope starts with the first question an operator asks: given the time of
an anomaly, which channels were affected? It ranks them, shows the evidence for
each, and says how far each result has been tested. It does not find the cause.

---

## What's Built Today

Three parts, all running on real data. This section describes what exists and is
tested, not a roadmap.

### 1. Spacecraft anomaly triage — tested on real ESA data

Given the time of an anomaly, ChronoScope ranks which housekeeping channels were
affected and shows the evidence for each. Each test below, except EXP-008 and
EXP-009, had its plan or pass bar fixed before the run. All numbers, including the
failures, are in docs/EXPERIMENTS.md, and docs/CHECK_IT_YOURSELF.md shows how to
check them.

| Test | Result |
|---|---|
| ESA Mission 1: 55 anomalies the method was never tuned on (EXP-012) | An affected channel in the top 3 for 51 (93%), vs 32 for ESA's GlobalSTD baseline and 18.9 by chance. **PASS** |
| ESA Mission 2: 6 anomalies, same frozen method (EXP-013) | 5 of 6, vs 1 for GlobalSTD. **PASS**, on a small sample |
| ESA Mission 3: status channels turned into 0/1 (EXP-016) | 4 of 4, but the simple baseline also got 4 of 4. **FAIL** (a tie) |
| Hint: was an unusual command sent just before? (EXP-017) | Balanced accuracy 0.91 on Mission 1's later years; about 0.79 on a fair split of Mission 2. **PASS**, as a hint, not a cause |
| Does the most similar past event have the same main cause? Two ESA missions, cause classes set by ESA's engineers (EXP-036) | Mission 1: yes for 47 of 52 anomalies, vs 12 for the most common cause. Close matches were right 95% (Mission 1) and 87% (Mission 2) of the time. **PASS**; weak on causes seen only once or twice |
| Automatic detection on Mission 1's later years (EXP-015) | F0.5 0.707 vs 0.700 for a tuned GlobalSTD threshold. **FAIL** |
| Detection on pre-cut segments of ESA's OPS-SAT CubeSat (EXP-018) | AUC-PR 0.89 (95% CI 0.84 to 0.93) when trained on normal segments only, vs 0.76 for the benchmark's OCSVM trained the same way. **PASS** on its planned 0.78 bar, but that bar came from a method trained on unsorted segments; trained on unsorted segments, ours drops to 0.54 |
| Live alerts on NASA's SMAP satellite (EXP-031) | F0.5 0.13 vs 0.45 for a tuned threshold: too many false alerts. **FAIL** |
| Live alerts on CATS, a simulated system (EXP-032) | 153 of 200 faults, 58 false alerts, vs 101 and 169 for a threshold. **PASS**, simulated data only |
| Naming the root cause channel on CATS (EXP-032) | First in 55% of faults vs 69% for a plain z-score. **FAIL** |
| Ranking channels in faults lasting minutes, 28 real servers (EXP-033) | A finer rule ties a plain z-score (77% vs 79%); the shipped ranking gets 62%. **FAIL** |
| The same live alerts on those servers (EXP-033) | 45 of 327 faults found. **FAIL** |
| A simpler live alert on three new sets: a helicopter testbed, power stations, servers (EXP-034) | No false alerts, but 0 of 33, 101 of 228 and 5 of 72 faults found; mean F0.5 0.36 vs 0.46 for a tuned threshold. **FAIL** |
| A live alert on how channels move together, 34 runs of a water-pump testbed (EXP-035) | With only 400 samples of past it alerted during 95% of the fault-free time; F0.5 0.06 vs 0.71 for a threshold. **FAIL** |
| A live alert for slow faults, 73 recordings of real wind turbines (EXP-037) | 16 of 33 failures found, false alarms on 16 of 40 healthy recordings; CARE score 0.58 vs 0.59 for a threshold and 0.63 for the published detector. **FAIL** |
| Marking harmless live alerts over a year, the same wind turbines (EXP-038) | False alarms fall from 20 to 8 of 50 healthy recordings, failures found from 23 to 14 of 45. A measurement on used data, not a test |
| The live alert as shipped, 58 real heating stations (EXP-039) | 10 of 26 faults found, alerts in 4% of ordinary weeks. **PASS** by its written rule, but not counted as evidence: with equally short histories about 7 would be found by chance |
| The report pointing at the right part of those stations (EXP-039) | 4 of 7 complaints. **FAIL**, too few to judge |
| Naming the kind of fault from the most similar one on *another* machine, 19 real oil wells (EXP-040) | Right for 50 of 64 faults; close matches right 47 of 57 times. **FAIL**, narrowly: 81% vs 65% for a guess from which sensors a well has, and the lead is not certain |
| Pointing at the tampered control loop first, 50 staged attacks of minutes on a real test plant (EXP-041) | First channel right for 30 of 50, vs 25 for the ranking before and 23 for a z-score. **FAIL**, too close to call |
| The tampered loop among the first three channels, 58 newer attacks on the same plant (EXP-042) | 54 of 58, vs 35 and 23 (chance 14). **PASS**, one plant and staged faults; now used for events of at most 2 hours |
| How soon the answer is right, 51 attacks on the same plant never opened before (EXP-046) | After 2 minutes 32 had an answer, 31 of them right; the first answer was right for 41 of 51, vs 42 after 30 minutes. **PASS**, one plant and staged faults; live mode now gives this early answer |
| Slowly growing faults on a real ship engine, 13 runs (EXP-047) | As shipped: faulty part in the first three for 6 of 13, 9 were needed. **FAIL**. With the load allowed for: 13 of 13. **PASS**, one engine; now a setting that a team can use |
| Which part failed? 24 real wind turbine failures that built up over days or weeks (EXP-051) | Failed part in the first three for 11, 12 were needed; about 5 would come up on healthy turbines. **FAIL**, narrowly. As shipped, only the first day of such an event is looked at: 1 of 24, and 10 if the last day is marked, which the report now says |
| Which part kept failing? 31 problems that came back over days on 9 real wind turbines (EXP-052) | Named part in the first three for 9, 16 were needed; about 6 would come up on healthy stretches. **FAIL**: the troubles last for minutes, and 10-minute averages hide them |
| The same with all the returns compared, 19 problems in the two years after (EXP-053) | Named part in the first three for 8, 10 were needed; `pilot rank` as it is also gets 8. **FAIL**, in spite of 47 of 70 in practice |
| Which service failed, with only 6 to 12 minutes of history? 430 faults put into two running computer systems, a value every second (EXP-054) | The repaired short-event score has it in the first three for 88%, the one before for 57% (chance 16%). **PASS** for the repair, now used. A plain z-score gets 93%, so no answer is offered with so little history. **FAIL** |
| The same for 90 mistakes in the program code, with channels that never moved before held back (EXP-055) | Right service first for 69%, shipped 53%, but the lead is not certain; z-score 78%. **FAIL**, narrowly, not used |
| A first move ever counts as rare and nothing more: two newer computer systems and a real lathe's control (EXP-056) | No gain on 337 computer faults (82% in the first three, as shipped), 42 hits instead of 49 on 100 lathe faults. **FAIL**, not used. The shipped score on the 388 faults with a day of history: 78%, z-score 66%, BARO 71% |
| Which signal did not follow its command? A part-marking station with a real control, simulated sensors and valves, 54 kinds of fault (EXP-057) | The step that should have come and did not: wrong signal in the first three for 66%, the shipped score 25%, simple rules 33% and 40%. **PASS**, now a hint next to the ranking, not a cause. Not shown yet with real sensors |
| Natural troubles in a real distillation plant: is the place that its experts named among the first three? 26 troubles at 22 places (EXP-058) | 23%, 60% were needed; no better than at ordinary moments (25%). Largest z-score 47%. **FAIL**. Troubles that grow by themselves are harder than staged faults |
| The part that failed, or one that only reacts to it? 198 troubles of real drones that nobody staged, sorted by experts (EXP-059) | The system that failed is among the first three for 64%, the version before 52%, simple methods 28 to 41%, chance 41%. **PASS**, now used for events of at most 2 hours. The gain is in mechanical and electrical troubles |
| The same after a repair for GPS troubles: 60 failures of six sensors on a **simulated** drone (EXP-060) | GPS 10 of 10, as before. All six sensors 80% in the first three, the version before 25%, z-score 55%, chance 23%. **PASS** |
| A sensor that is wrong but steady: 776 faults put into 97 real sensors of a greenhouse for space missions (EXP-062) | The broken sensor is among the first three for 73%, the version before 70%, simple methods 10 to 25%. **PASS**, a small gain |
| A sensor that stands still, and 201 real sensor failures in a river (EXP-063) | Freezes put into real data: first three for 75%, the version before 17%. **PASS**. The real failures: 57%, 64% were needed. **FAIL** |
| 50 real failures in three lakes, written down by the people who run the sensors (EXP-064) | First three for 64%, the best simple method 48%, chance 7%. **PASS**. A new score that was tried there was not clearly better and is not used |
| Real sensor troubles of more than two hours in another river, 549 cases, about 25 sensors at a time (EXP-065) | First three for 52%, the version before 45%, simple methods 16 to 28%. **PASS** |
| The same river two years later: 720 longer troubles, about 82 sensors at a time (EXP-066) | First three for 36%, 52% were needed. **FAIL**. The version before has 28%, simple methods 10 to 24%, so the change is used. Beyond two days 26% |
| Another kind of place: 907 failures of soil sensors in a German forest, about 50 sensors at a time (EXP-067) | First three for 60%, version 0.3.0 has 42%, simple methods 22 to 42%, chance 7%. **PASS**. Up to two hours no gain |
| Can it say which of its answers are sure? 483 real sensor failures in two rivers in Utah (EXP-070) | Answers called "sure" are right for 77%, 90% were needed. **FAIL**, no answer is called sure. The report says instead whether the first channel has a clear lead: about 2 in 3 of those are right, about 2 in 5 of the others |
| 572 real sensor failures of at most two hours at weather and river stations, about 86 sensors at a time (EXP-071) | First three for 71%, simple methods 17 to 42%, chance 7%. **PASS**. A change that was tried got 72%, not clearly better. **FAIL**, not used |
| Readings that only looked odd to a researcher: 715 short stretches at six weather towers, about 90 sensors at a time (EXP-072) | First three for 51%, the version before 45%, simple methods at most 7%, chance 4%. **PASS**. Pressure sensors gain nothing |
| Following two real satellites live, NOAA's GOES-18 and GOES-19, 114 channels for 40 minutes (EXP-048, first part) | 95% of the 1-minute samples arrived within 4 min 5 s; reports 9 to 12 s after their data; 0 of 442,151 samples lost. **PASS** for the delay. |
| The same satellites, 48 real solar flares in the week after (EXP-048, second part) | An X-ray channel in the first three for 18 of 48, z-score 23, luck about 5. **FAIL**. Today's order gets 26, measured afterwards |
| A live alarm when several channels jump together, on Ireland's small satellite EIRSAT-1 (EXP-049) | 5 of 7 real faults found within a minute, but 3.7 alarms a week in normal flight, 1 was allowed. **FAIL** |
| The same with a repair, on 11 years of ESA Mission 1 (EXP-050) | 3 false alarms in 11 years, but only 12 of 79 anomalies found, 32 were needed. **FAIL**, not used. On the same years the repaired alert for single channels found 43 of 79 with 147 other alarms, against 43 and 446 before; a good sign on data used before, not a test |
| An automatic alert for a frozen channel, ESA Mission 2 and a metro compressor (EXP-043) | 4 of 13 incidents matched an ESA label on the same channel, half were needed; on the metro 41% of invented freezes announced. **FAIL**. A team can set its own limit per channel instead |
| A live alert that adds up weak signs, learned from technicians' marks: 1,114 sensor troubles in a river (EXP-073) | 11.0% found, today's alert 4.2%, a simple limit 6.6% but with fewer wrong messages. **FAIL** on one of three marks, not used |
| Live alerts for a whole spacecraft: 35 troubles of NASA's TESS and K2 telescopes, from the teams' notes (EXP-074) | 8 found with 1.0 wrong messages a month, today's alert 14 with 4.4, a simple limit 11 with 0.8. **FAIL**, not used |
| The same, counting how far the channels jump: 76 troubles of the X-ray satellite Suzaku (EXP-075) | 21 found with 0.7 wrong messages a month; 40% were needed. **FAIL**, not used |
| The same, learning from the team's marks: 69 troubles of the X-ray telescope NICER (EXP-076) | 15 found with 0.9 wrong messages a month, 14 without learning. **FAIL**, not used |
| The same, also listening to status signals: 44 troubles of NASA's X-ray satellite RXTE (EXP-077) | 17 found (39%) with 1.26 wrong messages a month, 8 without status signals; 40% with at most one were needed. **FAIL**, closely, not used |
| The same, also remembering the troubles the team has noted: 156 troubles of ESA's gamma-ray satellite INTEGRAL (EXP-078) | 112 found (72%), 21 by the alert of EXP-077, but 2.06 wrong messages a month; at most one was allowed. **FAIL**, not used |
| The same, making itself stricter when it is wrong too often: 476 troubles of the Hubble Space Telescope (EXP-079) | Only 0.82 wrong messages a month, 2.95 by the alert of EXP-078, but 39 found (8%); at least 40% was needed. **FAIL**, not used |
| Do geomagnetic storms make CubeSats reset more? 8 CubeSats, public SatNOGS data (EXP-009, EXP-011) | No detectable effect: rate ratio 0.96 (95% CI 0.83 to 1.11) |
| Which channel moved first, as a guide to the labelled channel (EXP-008, EXP-010) | No better than chance. **FAIL** |

What it does not show: the cause of a new kind of anomaly (it can only point to
similar past ones); detection you can rely on in a live stream; results on any
CubeSat team's own data. On the 23 Mission 1 anomalies that touched few channels,
always guessing the usual suspects did about as well (21 vs our 19).

```bash
pip install https://github.com/PELEDIYAS369/ChronoScope/archive/refs/tags/v0.5.2.zip
chronoscope pilot --help
```

To test it on your own past problems, follow [docs/FIRST_TRY.md](docs/FIRST_TRY.md).

Free for noncommercial use (universities, public research labs, government teams, personal research), and any
company can try it for up to 31 days. See [License](#license).

### 2. Causal diagnosis engine — validated on ten years of real data

This is the research side of the project. It recovers well-known space-weather physics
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

### 3. Operational platform — replay · audit · anomaly flags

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

---

## Free pilot for satellite teams

Send telemetry from around one past anomaly you already understand, and as much
history before it as you can (at least 5 days, months are better), plus the time
it happened, without telling us the cause. We send back a report: the channels
ChronoScope ranks as affected, the evidence for each, a rough time each one started
to change (indicative only), and, if you like, a check of your resets against
geomagnetic storms. You judge whether it found the right channels. It is free, with
no obligation. Your data is used only for your report, kept private, and deleted on
request or 90 days after the report.

Setup guide: [docs/PILOT_QUICKSTART.md](docs/PILOT_QUICKSTART.md). Running it day and night, with backups: [docs/OPERATIONS.md](docs/OPERATIONS.md). What changed in each release: [CHANGELOG.md](CHANGELOG.md). Contact: chronoscope.ai@gmail.com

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

What's **validated**: on real ESA mission telemetry, given the time of an anomaly,
ChronoScope puts an affected channel in its top 3 far more often than ESA's
GlobalSTD baseline (51 vs 32 of 55 anomalies on Mission 1; 5 vs 1 of 6 on Mission 2,
a very small sample). Separately, the causal engine recovers known space-weather
physics from ten years of DSCOVR data.

What's **not validated**: finding the cause of a spacecraft anomaly; live automatic
detection (EXP-015 and most tests since failed); any CubeSat team's own data; status-only telemetry
(Mission 3 was a tie).

**Licence.** ChronoScope is source-available, not open source (see [License](#license)). The default
install leaves out the GPL-3.0 (Tigramite) and AGPL-3.0 (satnogs-decoders) packages;
they are optional extras, and `scripts/check_licences.py` checks this. Terms for
paid commercial licences are still to be decided with a lawyer.

**Next**: a nonlinear model for extreme storms (the current attribution is linear and
over-predicts past the Kp ceiling). Causal questions are already served over REST
(`/api/v1/causal`, DEC-035).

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
whole suite on every push and pull request: on Linux with Python 3.11 and 3.13,
and on Windows and macOS with Python 3.12.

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
├── spacecraft/      ESA Anomalies Dataset and SatNOGS loaders, frozen channel ranking
├── pilot/           Pilot kit: chronoscope pilot try, ingest, check, rank, report, storm, watch, listen, mark, fleet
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
docs/                DECISIONS / EXPERIMENTS — full build + decision log
tests/               automated tests (unit + integration + benchmarks)
```

The full engineering log — every decision and every validation experiment — is
in `docs/DECISIONS.md` and `docs/EXPERIMENTS.md`. How to check the results
yourself: `docs/CHECK_IT_YOURSELF.md`.

---

## Data Sources

| Source | Type | Status |
|---|---|---|
| NOAA DSCOVR | Solar wind plasma + magnetic field | ✅ 10yr archive. The live feed has carried SOLAR-1 since NOAA stopped DSCOVR on 2026-06-30 |
| GFZ Potsdam | Kp / ap geomagnetic indices | ✅ Labels |
| Richardson & Cane | ICME interval catalog | ✅ Labels |
| NOAA ACE | Solar wind backup source | ✅ Ready |
| CelesTrak | Satellite TLE orbital data | ✅ Ready |
| OpenSky Network | Aircraft ADS-B telemetry | ✅ Ready |
| ESA Anomalies Dataset (ESA-AD), Missions 1 to 3 | Real spacecraft telemetry with annotated anomalies | ✅ EXP-008, EXP-010, EXP-012 to EXP-017, EXP-024, EXP-025 |
| OPSSAT-AD | Labelled telemetry segments from ESA's OPS-SAT CubeSat | ✅ EXP-018 |
| NASA SMAP and MSL telemetry (Hundman et al., KDD 2018) | Labelled telemetry from a satellite and a Mars rover | ✅ EXP-031 |
| CATS v2 (Solenix, [Zenodo 8338435](https://zenodo.org/records/8338435), CC BY 4.0) | A simulated system with 200 injected faults and their root cause channels | ✅ EXP-032 |
| Server Machine Dataset (Su et al., KDD 2019, MIT) | 28 real servers with labelled faults; not spacecraft | ✅ EXP-033 |
| QAPPD ([Zenodo 24590864](https://zenodo.org/records/24590864), CC BY-SA 4.0) | A two-axis helicopter testbed, 10 runs with labelled faults | ✅ EXP-034 |
| RCF-Power ([Zenodo 20565892](https://zenodo.org/records/20565892), CC BY 4.0) | Three electricity stations with 16 types of induced fault | ✅ EXP-034 |
| PSM (eBay, KDD 2021, CC BY 4.0) | Pooled server measurements with labelled faults | ✅ EXP-034 |
| [SKAB](https://github.com/waico/SKAB) (GPL-3.0) | A water circuit with a pump, 34 short runs with one labelled fault each | ✅ EXP-035 |
| CARE to Compare (Fraunhofer IEE, [Zenodo 15846963](https://zenodo.org/records/15846963), CC BY-SA 4.0) | 95 recordings from 36 real wind turbines, 45 of them before a real failure | ✅ EXP-037, 038, 051 |
| Kelmarsh and Penmanshiel (Cubico, [Zenodo 16807551](https://zenodo.org/records/16807551) and [8253010](https://zenodo.org/records/8253010), CC BY 4.0) | Two UK wind farms, 20 turbines, 2016 to 2024, 10-minute averages and the log of every stop | ✅ EXP-052, 053 |
| PreDist (enercity, [Zenodo 19496480](https://zenodo.org/records/19496480), CC BY 4.0) | 93 real district heating stations with dated fault reports | ✅ EXP-039 |
| 3W 2.0.0 (Petrobras, [github.com/petrobras/3W](https://github.com/petrobras/3W), CC BY 4.0) | Real faults at 39 offshore oil wells, labelled by kind | ✅ EXP-040 |
| HAI 20.07, 21.03, 22.04, 23.05 ([github.com/icsdataset/hai](https://github.com/icsdataset/hai), CC BY-SA 4.0) | A real boiler, turbine and water treatment test plant with 198 staged attacks, the tampered control loop named for each | ✅ EXP-041, EXP-042, EXP-046 |
| Marine Engine Fault Dataset ([zenodo.org/records/19857425](https://zenodo.org/records/19857425), CC BY 4.0) | A real marine diesel on a test bench, about 70 channels, faults made physically at several loads | ✅ EXP-047 |
| RCAEval ([zenodo.org/records/14590730](https://zenodo.org/records/14590730), CC BY 4.0) | 735 faults put on purpose into three running computer systems, a value every second, the faulty service named | ✅ EXP-054, 055 |
| Telemetry for self-healing ([zenodo.org/records/22942816](https://zenodo.org/records/22942816), CC BY 4.0) | Online Boutique and Sock Shop, about eight days each, a value every second, 600 faults put in on purpose, the faulty service named | ✅ EXP-056 |
| causRCA ([zenodo.org/records/15876410](https://zenodo.org/records/15876410), Apache 2.0) | Control of a real vertical lathe: 170 recordings of normal production, 100 simulated faults on the original control, the changed signals named | ✅ EXP-056 |
| DAYPSCI ([riubu.ubu.es/handle/10259/11686](https://riubu.ubu.es/handle/10259/11686), CC BY 4.0) | A part-marking station: real control, simulated sensors and valves, 14 on/off signals, faults put in on purpose | ✅ EXP-057 |
| Continuous distillation plant ([zenodo.org/records/17628963](https://zenodo.org/records/17628963), CC BY 4.0) | A real plant of the Technical University of Munich, 28 recordings, 37 troubles with the place named by its experts | ✅ EXP-058 |
| UAV-SEAD ([arxiv.org/abs/2602.13900](https://arxiv.org/abs/2602.13900), CC BY 4.0) | Flight logs of real PX4 drones, with troubles that nobody staged, sorted by the system that failed | ✅ EXP-059 |
| BASiC ([zenodo.org/records/8195068](https://zenodo.org/records/8195068), CC BY 4.0) | 70 flights of ArduCopter in its simulator, with failures of six sensors | ✅ EXP-060 |
| EDEN ISS 2020 ([zenodo.org/records/11485183](https://zenodo.org/records/11485183), CC BY 4.0) | A greenhouse for long space missions, run in Antarctica by the German Aerospace Center: 97 sensors, a value every 5 minutes for a year | ✅ EXP-062, with invented faults |
| Logan River Observatory ([github.com/AmberSJones/pyhydroqc](https://github.com/AmberSJones/pyhydroqc), BSD 3-Clause) | Six stations along a river in Utah, six sensors each, with technicians' marks of real sensor failures | ✅ EXP-063 |
| Three reservoirs in Virginia ([github.com/FLARE-forecast](https://github.com/FLARE-forecast), Environmental Data Initiative edi.271, edi.725, edi.1069) | Temperature, oxygen, conductivity and more, with the failures that their keepers wrote down | ✅ EXP-064 |
| Cache la Poudre River, Colorado ([doi 10.4211/hs.63ede02dd7da44a5a3040fd9ad14ab15](https://doi.org/10.4211/hs.63ede02dd7da44a5a3040fd9ad14ab15), CC BY 4.0) | Water sensors of Colorado State University, a value every 15 minutes, every fault marked by hand | ✅ EXP-065, EXP-066 |
| Hohes Holz, a forest in Germany ([zenodo.org/records/17531749](https://zenodo.org/records/17531749), CC BY 4.0) | 148 soil moisture sensors in 24 boxes, 2014 to 2024, with failures marked by hand | ✅ EXP-067 |
| iUTAH GAMUT network ([hydroshare.org](https://www.hydroshare.org), CC BY 4.0) | Two rivers in Utah, Red Butte Creek and Provo River, and their weather stations, 2013 to 2023, with technicians' codes for what was wrong | ✅ EXP-070 |
| Logan River Observatory, weather and canal stations ([hydroshare.org](https://www.hydroshare.org/resource/def147fa06de4c67810586d45337b413/), CC BY 4.0) | A value every 15 minutes since 2014, with technicians' reasons for every value taken out | ✅ EXP-071 |
| Oak Ridge weather towers, Tennessee ([zenodo.org/records/15171289](https://zenodo.org/records/15171289), CC BY 4.0) | Six towers, 97 sensors, 2017 to 2022, with odd-looking values marked by hand | ✅ EXP-072 |
| EIRSAT-1 telemetry ([zenodo.org/records/15256385](https://zenodo.org/records/15256385), CC BY 4.0) | Housekeeping of a real CubeSat, about 200 channels: ground tests with staged and real faults, and four months in orbit | ✅ EXP-049 |
| NOAA GOES-18 and GOES-19 ([services.swpc.noaa.gov/json/goes](https://services.swpc.noaa.gov/json/goes/), public) | 114 live channels of two weather satellites: X-rays, extreme ultraviolet, magnetic field, particles | ✅ EXP-048; `scripts/goes_feed.py` |
| Kepler, K2 and TESS engineering data ([archive.stsci.edu](https://archive.stsci.edu), public domain) | Three missions of two NASA space telescopes, with the troubles that their teams wrote down | ✅ EXP-074 |
| INTEGRAL housekeeping ([heasarc.gsfc.nasa.gov](https://heasarc.gsfc.nasa.gov), public) | Gamma-ray satellite, 2003 to 2009, with the troubles from the weekly reports of its control team | ✅ EXP-078 |
| Hubble telemetry at every exposure ([archive.stsci.edu](https://archive.stsci.edu/hst/), public) | Space telescope, 2010 to 2015, with the troubles from the daily reports of its control team | ✅ EXP-079 |
| Suzaku, NICER and RXTE housekeeping ([heasarc.gsfc.nasa.gov](https://heasarc.gsfc.nasa.gov), public) | Three X-ray observatories, 1996 to 2025, with the troubles from their teams' logs | ✅ EXP-075, 076, 077 |
| NOAA real-time solar wind ([services.swpc.noaa.gov/json/rtsw](https://services.swpc.noaa.gov/json/rtsw/), public) | The same solar wind measured by SOLAR1, ACE and IMAP, 21 channels, one value a minute | ✅ EXP-061 (failed); still being recorded, `scripts/solar_wind_feed.py` |
| NASA ISS Live (public feed) | About 300 live International Space Station channels, recorded around the clock; no anomaly labels | 🟡 Recorder in place ([DEC-037](docs/DECISIONS.md), [notes](docs/ISS_LIVE_DATA.md)); no data yet: the feed has sent nothing since recording began (EXP-028). An older 11-day recording by others (August 2025) reads in the pilot kit (EXP-030) |

### Citing the spacecraft datasets

The spacecraft results above rest on two public datasets. Please cite them if you use them or these results:

- **ESA-AD:** Kotowski et al., "European Space Agency Dataset and Benchmark for Real-World Anomaly Detection in Spacecraft Time Series", *Journal of Data-centric Machine Learning Research*, 2026 ([paper](https://data.mlr.press/assets/pdf/v03-23.pdf)). Data: [doi:10.5281/zenodo.12528695](https://doi.org/10.5281/zenodo.12528695), CC BY 3.0 IGO.
- **OPSSAT-AD:** Ruszczak et al., "The OPS-SAT benchmark for detecting anomalies in satellite telemetry", *Scientific Data* 12, 710 (2025), [doi:10.1038/s41597-025-05035-3](https://doi.org/10.1038/s41597-025-05035-3). Data: [doi:10.5281/zenodo.12588359](https://doi.org/10.5281/zenodo.12588359), CC BY 4.0.

ESA-AD is the data. ESA-ADB is the benchmark built on it (its train/test split, its metrics and baselines such as GlobalSTD), so this repository says ESA-ADB only for those parts (DEC-033).

---

## Quick Start

**See it working in two minutes** (Python 3.11 or newer):

```bash
git clone https://github.com/PELEDIYAS369/ChronoScope.git
cd ChronoScope
pip install -r requirements.txt
python -m src.chronoscope.cli pilot demo      # Windows: or double-click demo.bat
```

It replays an invented satellite live and opens the results page in your browser: watch state, channels with
their limits and charts, alerts, and a report that appears by itself after a short fault. Nothing leaves your
computer.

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

Runs fully on-premise. No cloud dependency. No API keys required for NOAA
data. Python 3.11 or newer. The pilot kit reads CSV, Excel,
Parquet, InfluxDB and Yamcs, and can be started by Grafana or Yamcs alarms. Its
readers pass tests against real InfluxDB (1.8, 2.7 and 3), Grafana and Yamcs servers in CI, but
haven't been used on a team's own server yet. It also reads raw CCSDS space packets
with the team's own XTCE file; on public NASA packets (the CTIM CubeSat and JPSS-1)
every one of 1.49 million field values matched an independent decoder (EXP-019),
but it has not been run on a team's own XTCE file yet.
PostgreSQL/TimescaleDB tables and Kafka or MQTT streams (JSON or CCSDS messages) are read
too, with optional extras; those readers are tested in CI against real TimescaleDB, Kafka
and Mosquitto servers (EXP-020), not yet against a team's own.
When a report is written, its answer (the top channels and a summary) can be sent to Slack,
e-mail, a signed webhook, a Grafana annotation or a Yamcs event; end to end, a Grafana alert
became an answer in 8.5 seconds in our test (EXP-021).
`chronoscope pilot fleet` puts several satellites on one page, each ranked against its own
history, and says when more than one stands out at the same time (a hint to check a shared
factor, not a finding). Its "stands out" levels were set on invented data (EXP-022).
A ready Grafana dashboard and an Open MCT plugin show the answers and the fleet table
(`integrations/`); both were checked against real Grafana 12.3 and Open MCT 4.3.1 (EXP-023).
`POST /dashboard/ingest/...` needs an API key (the dashboard asks for it once per tab).
The data behind the `/dashboard`, `/map` and `/globe` pages is open unless
`CHRONOSCOPE_PAGES_NEED_KEY=1` is set; then the pages ask for the key too. Without it,
run the server only on a trusted network. Cross-origin browser access is off unless
`CHRONOSCOPE_CORS_ORIGINS` lists origins.

---

## License

© 2026 Utsav. You may use ChronoScope under either of two licences, at your choice:

- [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0):
  free for any noncommercial purpose, including universities, public research organizations, charities
  and government institutions.
- [PolyForm Free Trial License 1.0.0](https://polyformproject.org/licenses/free-trial/1.0.0.txt):
  anyone, companies included, may evaluate it for less than 32 consecutive days.

Other commercial use needs a separate written licence from Utsav. See [LICENSE](LICENSE).

---

## Contact

chronoscope.ai@gmail.com

Built in Toronto, Canada.
