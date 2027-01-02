# ChronoScope status

Read this first in every session. Update it at the end. The detailed record is in
[DECISIONS.md](DECISIONS.md) and [EXPERIMENTS.md](EXPERIMENTS.md).

**Last updated:** 2027-01-01

## Where we are

- **Proven:** ranking which channels an anomaly affected. ESA Mission 1: an affected channel in the top 3 for
  51 of 55 anomalies never tuned on (EXP-012), vs 32 for ESA's GlobalSTD; Mission 2: 5 of 6 (EXP-013).
- **Operator pipeline on real data (EXP-024):** files -> `pilot ingest` -> `pilot rank` with only 60 days of
  history: 52 of 55 (Mission 1) and 4 of 6 (Mission 2) ESA anomalies had a labelled channel in the top 3; the
  signed answer loop worked on 6 real events. Same events as EXP-012/013, so a software check, not a new score.
- **Failed or not shown:** live automatic detection (EXP-015 failed; EXP-025's heads-up feed tied a tuned threshold
  on fresh Mission3, 32 of 32 events each, after a tuned development gain of 35 vs 17 anomalies; EXP-031 failed on
  NASA's SMAP, 311 false alerts against a threshold's 34); cause of an anomaly; any result on a team's own data. Mission 3 was a tie (EXP-016).
- **One live-alert pass, on simulated data only (EXP-032):** a change rule found 153 of 200 CATS faults with 58 false
  alerts, against 101 and 169 for a threshold. On 28 real servers (EXP-033) the same rule found only 45 of 327: it needs
  about a million past samples.
- **A simpler live alert (EXP-034), not passed:** "beyond everything seen before", run once on a helicopter testbed, power
  stations and servers: no false alert, 106 of 333 faults found, below a tuned threshold (mean F0.5 0.36 vs 0.46). Most
  missed faults stay inside each channel's usual range. It replaces the rule above as the optional live alert (DEC-043).
- **A team can test the ranking on its own past anomalies** without sharing data: `pilot blind`, then `pilot score`
  (DEC-042). `pilot start` does the whole first try with one command (DEC-058, [FIRST_TRY.md](FIRST_TRY.md)). Not used by a team yet. A practice trial on an empty computer with
  untidy real data found a defect that gave all channels of a satellite the same score, and several dead ends; all repaired (DEC-069).
- **Short faults, one pass on a test plant:** the 5-minute method was weak on faults of minutes outside ESA's data (EXP-032, EXP-033).
  `pilot rank` now orders events of at most 2 hours by a finer score (DEC-046). On staged attacks at a real plant (HAI) the tampered loop was among its
  first three for 54 of 58 (EXP-042), against 35 for the old order and 23 for a z-score. The stricter test before it, first channel only, failed
  (30 of 50, EXP-041). On ESA Mission 1 it keeps 46 of 46, on data used before.
- **Less delay (EXP-046, DEC-048), passed on the same plant's newer attacks:** 2 minutes after the start 32 of 51 attacks had an answer and 31 of them were right. Live mode now writes this early answer and
  the full report after 30 minutes as before. The other 19 attacks were hard at any time: 10 right at 30 minutes.
- **Slow faults on a second kind of machine (EXP-047), a ship engine:** the shipped score failed, 6 of 13. With the load allowed for it was right for 13 of 13, and a team can now name its load channels
  (`channels.operating`, DEC-049). One engine, faults made on purpose.
- **Failures that build up over weeks (EXP-051), failed narrowly:** on 24 real wind turbine failures the failed part was among the first three for 11, 12 were needed. `pilot rank` got 1, since it looks at the first day of a long
  event only; on the last day it gets 10. The report now warns about that, and the guide says what to mark.
- **Trouble that comes back over days (EXP-052), failed:** on 31 problems of a wind farm not used before, the named part was among the first three for 9, no better than chance; 16 were needed. Most of these troubles last for minutes and
  10-minute averages hide them. Comparing all the returns of a trouble (EXP-053) failed too: 8 of 19 in the two years after, 10 were needed, and `pilot rank` also gets 8. In practice it had been 47 of 70. Nothing changed in the
  product. This question now waits for data with a sample every minute or faster and real repair reports.
- **Only minutes of history (EXP-054), one pass and one fail:** 430 faults put into two running computer systems, a value every second. A defect was found: in a short history the short-event score could depend on a channel's unit. The
  repaired score has the right service among the first three for 88% instead of 57% and is now used (DEC-052); older tests keep their results. But a plain z-score gets 93%, so `pilot rank` still asks for about four days of history.
  A second repair, for channels that never moved before (EXP-055), failed narrowly on 90 other faults and is not used. A stricter form of it failed too (EXP-056: no gain on 337 computer faults, fewer hits on a lathe).
  Signals that do not follow their command (EXP-057), passed: on a part-marking station with a real control and simulated sensors and valves, the wrong signal is among the first three for 66% of 54 kinds of fault; the shipped score has 25%,
  simple rules 33% and 40%. It is now a hint next to the ranking, with the reason in words (DEC-053). Not shown yet on real sensors and valves or on a spacecraft.
  **Natural troubles in a real plant (EXP-058), failed:** on 26 troubles of a distillation plant that mostly happened by themselves, the place named by its experts is among the first three for 23%; 60% were needed and a simple largest z-score has
  47%. The good results so far come mostly from faults that were put there. Heaters and valves that react crowd the list; that explains part of it.
  On those newer computer systems, with a day of history, the shipped score has the right service in the first three for 78%, a z-score for 66% and BARO for 71%.
- **Cause or reaction (EXP-059, DEC-057), passed on real drones:** the order of short events now goes by what the other channels do not explain. On 198 troubles that nobody staged, the system that failed is among the first three for 64%,
  the version before has 52%, simple methods 28 to 41%, chance 41%. The gain is in mechanical and electrical troubles only. No loss on the test plant or on computer faults.
  GPS troubles got worse at first. Now the old order stays where no channel stands out, and GPS is level with it (80% of 40, used data). Tested on 60 sensor failures of a **simulated** drone (EXP-060), passed: GPS 10 of 10 like before, all six sensors 80% instead of 25%.
- **A sensor that is wrong but steady (EXP-062, DEC-060), passed:** channels are now also compared with those that measure nearly the same. On 776 faults put into 97 real sensors of a greenhouse for space missions the broken one is among the first three for 73%,
  the version before has 70%, simple methods 10 to 25%. A small gain, on drifting and stuck sensors; the faults were staged.
- **A sensor that stands still (EXP-063, DEC-061), one pass and one fail:** a frozen sensor is among the first three for 75% instead of 17% (175 freezes put into real river sensors). On 201 real sensor failures that technicians had marked the result is 57%, as before;
  64% were needed. Failures that show a jump are found for 86%, small ones for 34%. This is the first test on real sensor failures with the failed sensor known.
- **Real sensor failures in three lakes (EXP-064, DEC-062), one pass and one fail:** 50 failures that the people who run the sensors had written down, about 58 sensors. The named sensor is among the first three for 66% with a new score and 64% without it; the best simple
  method has 48%, chance 7%. The new score is not clearly better, so `pilot rank` stays as it is. Troubles of up to two hours are right for 82%, longer ones for about a third.
- **Troubles of hours or days (EXP-065, DEC-063), passed:** `pilot rank` now looks at the whole event, not only at its first day. On 549 real sensor troubles in a river not used before the marked sensor is among the first three for 52%, before 45%, simple methods 16 to 28%,
  chance 13%. Nothing is lost on long ESA anomalies (64 of 68, before 63). Beyond two days it is right for 35% only.
- **Troubles of more than two days (EXP-066, DEC-064), the marks failed, the repair passed:** restlessness is now compared with the day before the event. On 720 troubles of the same river in 2024 and 2025, with about 82 sensors to choose from, the marked sensor is among the first three for 36%, the version
  before has 28%, simple methods 10 to 24%, chance 4%. 52% were needed. Beyond two days it is 26%, and on turbidity BARO is ahead (35% against 28%).
- **A different place (EXP-067), passed:** soil sensors in a German forest, 907 failures marked by hand, nothing changed for them. The failed sensor is among the first three for 60%, version 0.3.0 has 42%, the best simple method 42%, chance 7%; beyond two days 57%. All of the gain is in troubles longer than two hours.
- **Saying when an answer can be trusted (EXP-070), failed:** a label "sure" was right for 93% on the data it was made on, but for 77% (24 of 31) on 483 sensor failures of two rivers not used before, and only 6% of the answers got it. 90% and 10% were needed. The label is not in the product, and nobody is told "nine out of ten" (DEC-066). With a clear lead of the first channel 68% are right, without it 42%; the report now says which of the two it is, for events of more than two hours. For live alerts the same idea stayed below 70% in practice.
- **Short sensor failures (EXP-071), good as it is, the change failed:** 572 real failures of at most two hours at weather and river stations not used before, about 86 sensors to choose from. Version 0.4.0 has the failed sensor among the first three for 71%, the best simple method 42%, chance 7%. Mixing a channel's own score back in gave 72%, not clearly better, so nothing changes (DEC-067).
- **Readings that only look odd (EXP-072, DEC-068), passed:** 715 stretches of at most two hours that a researcher marked by hand at six weather towers not used before, about 90 sensors to choose from. With three weak hints added the marked sensor is among the first three for 51%, version 0.4.0 has 45%, simple methods at most 7%, chance 4%. Pressure sensors gain nothing. In the short order since version 0.5.0, only with enough history.
- **Three spacecraft, one solar wind (EXP-061), failed:** on live data recorded after the plan was written, one channel of SOLAR1, ACE or IMAP was broken 336 times. It is among the first three for 43%, 64% were needed; a vote of two against one gets 52%.
  Noise is found (86%), a slow drift in a moving wind mostly not (37%). ChronoScope is not told which channels measure the same; letting a team name them is the next thing to try. The recording goes on.
- **Real data as they arrive (EXP-048), delay passed:** two NOAA satellites followed live for 40 minutes, 114 channels. Samples were 2 to 5 minutes old on arrival (5-minute channels up to 9), reports followed their
  data after 9 to 12 seconds, no sample was lost. Late data no longer repeat a message (DEC-050).
- **Real solar flares as they happened (EXP-048, second part), failed:** an X-ray channel among the first three for 18 of 48 flares, z-score 23. Today's order gets 26, looked at afterwards, so not a proof.
  23 of 100 ordinary moments would have brought an early answer on these satellites, 3 on the test plant.
- **"Seen before?" (EXP-036, DEC-044), passed on one satellite's own past events:** the most similar one had the same main cause for 47 of 52 (Mission 1) and
  226 of 261 (Mission 2). Between machines it narrowly failed (oil wells, 50 of 64 faults, EXP-040), so it stays within one satellite.
- **Live alert on real machines, not shown to work:** a cross-channel rule (EXP-035) and a slow-fault rule (EXP-037) failed and are not used. The shipped
  one found 10 of 26 faults at heating stations with alerts in 4% of ordinary weeks, but about 7 by chance (EXP-039). It needs about a year of history:
  `pilot rehearse` counts on a team's own data how often it would have gone off. An alert can be marked harmless (DEC-045):
  fewer false alarms, but also fewer faults found (EXP-038).
- **Live alert on real satellites (EXP-049, EXP-050):** an alarm for several channels that jump together failed twice: too many alarms in flight on EIRSAT-1, too few anomalies found on ESA Mission 1 (12 of 79). It is not in live mode.
  The shipped alert was repaired for coarse sensors and counters (DEC-051): on 11 years of Mission 1 it found the same 43 of 79 anomalies with 147 instead of 446 other alarms. A good sign on data used before, not a pass.
- **A live alert learned from people's marks (EXP-073, DEC-073), two passes and one fail, not in the product:** on four years of river sensors not used before it found 11.0% of 1,114 marked troubles, today's alert 4.2%, with 74% instead of 67% of the messages right. A simple limit found 6.6% with fewer wrong messages, so one of three marks was missed.
  At a weather station it was of no use, it went off when it rained. About nine of ten marked troubles stay unseen.
- **A live alert for a whole spacecraft (EXP-074, DEC-074), failed, not in the product:** on NASA's TESS and on Kepler's second mission, neither used before, it found 8 of 35 troubles from the teams' notes with 1.0 wrong messages a month. Today's alert found 14 with 4.4, a simple limit 11 with 0.8.
  In practice it had been well ahead. Most resets it missed moved several channels very far at once, which the rule does not count.
- **A live alert that counts jumps (EXP-075, DEC-075), failed, not in the product:** on nine years of the X-ray satellite Suzaku, not used before, it found 21 of 76 troubles from the team's logs with 0.7 wrong messages a month. Today's alert found 29 with 4.8, a simple limit 10 with 0.5. The mark was 40% found.
  Its level sets itself, and that kept the wrong messages below one a month on a spacecraft it had never seen.
- **A live alert that learns from the team's marks (EXP-076, DEC-076), failed, not in the product:** on eight years of the X-ray telescope NICER, not used before, it found 15 of 69 troubles from the team's log with 0.9 wrong messages a month; the same alert without learning found 14 with 0.5, a simple limit 6.
  Resets and detector boxes that went off are found (11 of 13), a stuck star tracker (22 times) leaves no trace in the readings used. The next try needs better signs, not more learning.
- **A live alert that also listens to status signals (EXP-077, DEC-077), failed closely, not in the product:** on sixteen years of the X-ray satellite RXTE, not used before, it found 17 of 44 troubles from the team's pages (39%) with 1.26 wrong messages a month; the marks were 40% and one. Without status signals 8 were found, by a simple limit 5.
  Status signals doubled what was found and sent only a third of the wrong messages. The next try gives them most of the allowance.
- **A live alert that makes itself stricter (EXP-079, DEC-079), failed because it finds too little, not in the product:** on five years of the Hubble Space Telescope, not used before, it kept to 0.82 wrong messages a month, where the alert before it sent 2.95. But it found only 39 of 476 troubles from the control team's reports (8%).
  Most of these troubles hardly show in the public readings, which exist only at exposures, and one level for all signals silences the good ones too. The next try gives every signal its own level.
- **A live alert that remembers the troubles a team has noted (EXP-078, DEC-078), failed on wrong messages, not in the product:** on six years of the gamma-ray satellite INTEGRAL, not used before, it found 112 of 156 troubles from the control team's reports (72%), the best alert before 21. But it sent 2.06 wrong messages a month; one was the mark.
  Nearly half of the troubles are one that keeps returning; without it 45 of 88 are found. Most wrong messages rest on one or two signals, by coincidence. The next try lets the memory set its own level.
- **A frozen sensor (EXP-043), automatic alert failed:** on ESA Mission 2, 4 of 13 incidents matched an ESA label on the same channel, and half were needed. Not in live mode. A team can set
  the longest time a channel may keep one value (`channels.unchanged`, DEC-047), and `pilot rehearse` names limits that would have stayed quiet.
- **Version 0.2.0, the first numbered one:** [published](https://github.com/PELEDIYAS369/ChronoScope/releases/tag/v0.2.0) on 2026-12-23, meant for trials. What it does and does not do is in [CHANGELOG.md](../CHANGELOG.md).
- **Version 0.5.2** (2026-12-28, [changes](../CHANGELOG.md)): nine published files and folders of real satellites now load with the first command, before 2 of 9 did; less memory; one wrong date no longer spoils a ranking (DEC-070).
- **Live mode with bad data (DEC-071), in 0.5.2:** given 36 kinds of bad data and live problems, live mode told everything it had to in 56 of 102 runs, now in all. One future date had hidden that data stopped, one 1e30 had switched a channel's alerts off,
  one broken line had stopped the import. Replayed satellite data give the same answers as one import, 13 of 13. The live alerts themselves are still not validated.
- **Restarts, power cuts and updates (DEC-072), in 0.5.2:** whole virtual computers were restarted, lost their power, were updated and went back to 0.5.1. Version 0.5.1 comes back by itself, but a power cut lost a time marked seconds before in 17 of 32 cuts (Linux, Docker, Windows) and once damaged the store on Windows; now none of 38 did either. Updating is one command with a backup first.
- **Version 0.5.1** (2026-12-28, [changes](../CHANGELOG.md)): repairs only, after a practice trial (DEC-069).
- **Version 0.5.0** (2026-12-27, [changes](../CHANGELOG.md)): the note on how far to trust an answer (DEC-066, its numbers counted again) and the weak hints in short events (DEC-068). Updating a 0.4.0 store with work still open was tried, nothing was lost.
- **Version 0.4.0** (2026-12-26, [changes](../CHANGELOG.md)): the four changes to the order of the channels (DEC-060, DEC-061, DEC-063, DEC-064). Updating a running 0.3.0 was tried: the store, tokens, open marks, waiting messages and sealed answers keep working.
- **Version 0.3.0** (2026-12-24, [releases](https://github.com/PELEDIYAS369/ChronoScope/releases)): the new order for short events, the one-command first try and the repairs from a security check of the code by the developer (DEC-059). No review from outside yet.
- **Users:** none yet. No pilot, no operator data.

## Integrations (what an operator can plug in today)

| Source | State |
|---|---|
| CSV, Parquet | Works; CI runs it on Linux, Windows and macOS. A growing CSV is read from where the last round stopped (EXP-029) |
| InfluxDB 1.8, 2.7 and 3 Core, Yamcs 5.14 | CI-tested against real servers (not a real team's), with logins on; InfluxDB 3 through its version 1 query API (DEC-040); a wrong Yamcs name gets the closest real one suggested; InfluxDB 2 over HTTPS with a certificate from the team's own authority (DEC-039) |
| SatNOGS frames | Works; needs the AGPL extra |
| **Raw CCSDS packets + XTCE** | **New (DEC-026).** Matches an independent decoder on 1.49M NASA field values (EXP-019). Not run on a team's own XTCE file yet |
| **PostgreSQL / TimescaleDB, Kafka, MQTT** | **New (DEC-027).** CI-tested against real TimescaleDB 2.17, Kafka 3.9, Mosquitto 2.0 (EXP-020). JSON or CCSDS messages. TLS with passwords (SCRAM for Kafka) and with client certificates, tested on those servers (DEC-039) |
| **Offline (air-gapped) bundle** | **New (DEC-028).** Installs and runs with networking off (CI, Linux). SBOM, pip-audit (clean, 2026-12-11), licence report, threat model. Not signed |
| Grafana webhook, Yamcs alarms, `POST /alarm` | Start a report automatically; tested with Grafana 11.2 and Yamcs 5.14 |
| **Answers out: Slack, e-mail, webhook, Grafana annotation, Yamcs event, `GET /answers`** | **New (DEC-029).** Alarm to answer in 8.5 s end to end with 10 s rounds (EXP-021). Grafana, Yamcs and e-mail (Mailpit: STARTTLS and a login) tested on real servers; Slack with a stand-in only |
| **Fleet view (`pilot fleet`)** | **New (DEC-030).** One page and JSON for several satellites; shared-factor hint when 2+ stand out. "Stands out" levels set on invented data (EXP-022), not on a real fleet |
| **Grafana dashboard, Open MCT plugin** | **New (DEC-031).** Latest answers + fleet table; read-only token. CI-checked on Grafana 12.3.0 + Infinity 4.1.9 and Open MCT 4.3.1 in Chromium (EXP-023). Not in a team's own Grafana/Open MCT yet |
| **Sealed incident package, free checker** | **New (DEC-036).** One zip per anomaly (report, ranking, evidence, input fingerprints), manifest signed with Ed25519; the checker is one file, standard library only (tested on Python 3.11 to 3.13). No trusted timestamp; not used by a team yet |
| **Setup check (`pilot try`)** | **New.** Reads a sample without storing it, names channel settings that match no channel, checks the alert targets and with `--send-test` sends each a test message. Run against every real server in CI |
| Live mode (`pilot watch`) | Keeps going when its own files are damaged; one writer per store; chunked store (DEC-038): one round with 1,000 channels about 7 s, a year of 20 channels at 10 s 0.25 s (EXP-029); alerts check every stored sample; `pilot status` and `GET /health` say whether it is running |
| **Running day and night** | **New (DEC-054).** Ready setups for Docker, Linux (systemd) and Windows; backup while live mode runs, restore, `keep_data` for how long samples stay. CI kills, backs up, loses and restores each one on fresh machines; no team has run it. See [OPERATIONS.md](OPERATIONS.md) |
| **People and https** | **New (DEC-055).** A token for each person, a log of who did what, the team's own certificate on the web page. No sign-in with company accounts |
| **Messages about alerts and problems** | **New (DEC-056).** Off until a target asks with `send`. Also told: live mode that is down, a nearly full disk, backups that fail, a certificate about to expire. Nothing comes if the whole computer is down |
| **Pilot web page (`pilot listen`)** | **New.** Channels with charts, reports, recent alerts, a mark-a-problem form and evidence packages to download, all behind the token. `pilot demo` (or `demo.bat`) shows it on invented data with one command |
| Research dashboard, map and globe | Starting an ingest needs the API key; `CHRONOSCOPE_PAGES_NEED_KEY=1` puts their data behind it too (off by default) |
| Docker | Image builds in CI |

## Space weather and cause engine (research side)

- **Historic solar wind (DEC-034, EXP-026):** CDAWeb stays the default (field to now, plasma to 2019-06-27). NOAA's own
  daily files, read from NASA's mirrors, add plasma after 2019-06-27 (`--post-2019-plasma ncei`) or give both
  instruments (`--source ncei`), July 2016 to January 2026. Nothing definitive after January 2026 is published yet.
- **Live solar wind:** SWPC stopped processing DSCOVR on 2026-06-30 and its old 7-day files are gone. The live feed
  now reads SWPC's real-time files (SOLAR-1, with ACE and IMAP as backups); its id is still "dscovr" (DEC-034).
- **Orbits:** CelesTrak element sets can be joined to the Kp known at each epoch (`corpus/orbits.py`, research tool).
- **Cause engine (DEC-035, EXP-027):** Kp is now joined only after its 3-hour interval ends; that removed EXP-006's
  reverse edges on 9.5 years of field data (raw scorecard PASS). Discovery and explanation runs can be written to the
  signed audit log, and are served under `/api/v1/causal`. Still known physics reproduced, not causes in telemetry.
- The sandbox cannot reach NASA's mirrors, GFZ or CDAWeb: checks on real files run in GitHub Actions.
- **ISS Live recorder (DEC-037, EXP-028):** GitHub Actions records NASA's public ISS Live feed into one release
  per month. It is started every hour, since GitHub skipped most of the three-hourly runs. A run that is
  receiving data starts the next one itself. Up to 2026-12-30 the feed had sent nothing, so its rates
  and volume are still to measure. The pilot kit was tried on 11 days of ISS telemetry recorded by others (EXP-030).

## Operator gap list (ranked 2026-12-11)

1. ~~Raw CCSDS packets with XTCE~~ (done, DEC-026)
2. ~~TimescaleDB/PostgreSQL and live streams (Kafka, MQTT)~~ (done, DEC-027)
3. ~~Air-gapped install bundle + security pack~~ (done, DEC-028)
4. ~~Alarm-to-answer loop~~ (done, DEC-029)
5. ~~Fleet view across several satellites~~ (done, DEC-030)
6. ~~OpenMCT or Grafana panel~~ (done, DEC-031)

Live detection stays research (DEC-020, DEC-032): do not promise it. Used up for detection: ESA Missions
1, 2 and 3, SMAP, MSL, CATS, SMD, QAPPD, RCF-Power, PSM, SKAB, CARE to Compare, PreDist, MetroPT2, EIRSAT-1, the Logan River and its weather stations, Cache la Poudre, Red Butte Creek, Provo River, the Oak Ridge towers and the weather station at Falling Creek. Used up for ranking: also CARE to Compare, HAI 20.07, 21.03 and 22.04;
for causes: also 3W. HAI 23.05, the marine engine set and the wind farms Kelmarsh and Penmanshiel are used up for ranking too.

## Next

- Open question: release the incident checker (`incident_verify.py`) alone under a permissive licence, so a company
  receiving a package may check it without a ChronoScope licence (DEC-036).
- Open question: keep the live feed's "dscovr" id (it now carries SOLAR-1's data, named in each packet) or rename it,
  which breaks stored sessions and dashboards (DEC-034). Find where SOLAR-1's definitive data will be archived.
- All six operator gaps are merged (PRs #34 to #39).
- Still missing before it can be sold: a written commercial licence, checked by a lawyer; one team that has used it on its own data;
  a security review by someone outside.
- A free pilot longer than the Free Trial licence allows a company (less than 32 days) needs a short written pilot licence first.
- Get one team to run `pilot try`, then `pilot ingest`, on their own packets, database or stream; report what breaks.
- If a team shares a labelled archive with numeric channels: plan the next heads-up feed test on it (DEC-032) before reading it.
- Researcher feedback: record any criticism, and any change it leads to, in DECISIONS.md or EXPERIMENTS.md. So far the
  data is called ESA-AD and both dataset papers are cited (DEC-033), and EXP-018's comparison has a dated clarification.
- Technical write-up for outside readers: [WRITEUP.md](WRITEUP.md) (2026-12-19), linked from the README. When a
  headline number changes in EXPERIMENTS.md, update it there too.
