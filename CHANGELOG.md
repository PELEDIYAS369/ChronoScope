# Changes

Numbered releases, newest first. `chronoscope --version` says which one you have. How the results were tested, with
the failures, is in [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md).

Before 1.0, a new middle number (0.2 to 0.3) may change commands, settings or the store; the entry says so under
"Before you update". A new last number (0.2.0 to 0.2.1) only repairs.

## 0.5.2 (2026-12-28)

Real satellite files load at the first try, and live mode copes with bad data and power cuts. Update if you run live mode: one sample dated in the future could hide that your data had stopped, and a power cut could lose marked times.

**Loading.** The first command that a team would type failed for 7 of 9 files and folders of five real satellites as their teams published them; now none fails.

- **`pilot start` reads more by itself:** Excel workbooks, folders inside folders, folders with files of several kinds (it names the files it leaves out), and times with the clock before the date. For a machine's own clock it asks two questions instead of stopping.
- **Repaired: one wrong date could spoil a ranking.** A single line dated 1970 or 2000, from a clock that was not set yet, made every channel look unusual and hid that the history is too short. A few samples dated more than a year away from all others are not used, and `pilot check` counts them.
- **It refuses what would mix silently:** files of two machines with the same columns and times, and workbooks in which Excel turned only some of the times into dates.
- **Less memory:** CSV files are read in parts. A 1.2 GB file with two past problems needs 3.3 GB instead of 8.2 GB, a 0.6 GB import 0.6 GB instead of 3.6 GB. It is not faster.

**Live mode.** It was given 36 kinds of bad data and live problems, each in three ways. Before, everything that had to be told was told in 56 of 102 runs, now in all of them. It also ran for five hours without a stop, with and without bad lines: no good sample was lost, and memory levelled off.

- **Repaired: silence could be hidden.** One sample dated in the future made the data look fresh for years, so `pilot status --max-data-age` stayed OK after the data had stopped. It now also goes by when samples came in. Reports no longer come before their data because of such a sample.
- **Repaired: bad numbers and dates could switch alerts off.** One 1e30 or -9999 widened a channel's past range so far that no later fault was outside it. A line dated 1970 kept the live samples of the same round from being checked.
- **Repaired: one broken line or file could stop everything.** A few broken lines are left out and counted, a file that cannot be read no longer keeps the others from being read, and one marked time or channel with a problem no longer holds up the rest.
- **New messages for `send: [problems]`:** a channel that sends nothing any more while others do (with `expect_data`), and samples with a wrong date. A marked time that cannot be ranked is told too, to those who get the answers.
- **New alert:** a sensor that sends a word such as ERR instead of a number for the first time.

**Power cuts and updates.** In 38 power cuts nothing that was stored got lost, and an update takes one command. Whole virtual computers (Linux, Docker, Windows) were restarted, lost their power, were updated and went back to 0.5.1.

- **Repaired: a power cut could lose marked times and answers of the last seconds, and leave empty reports.** On Windows, one of 12 power cuts even damaged the store, so that live mode did not run until a backup was restored. Everything is now on the disk before it counts as written. A report that is empty from an earlier power cut is written again; if its mark is gone too, the log names the time.
- **Updating is one command** on Linux (`deploy/systemd/update.sh`, new) and Windows (`install.ps1`), with a backup first. On Windows, the interval, port and backup settings stay as they were. See [OPERATIONS.md](docs/OPERATIONS.md#upgrade).
- **A damaged store** says which file it is and what to do.

The live alerts themselves are still not validated: these repairs make sure that they are not lost, not that they are right.

**What it does not change:** which channels are named. Rankings of data without wrong dates are the same as in 0.5.1, unless a channel holds a single number above 1e15 before the event; that number is now left out.

**Before you update**

- Back up first (`pilot backup`). Stores, mapping files and sealed answers from 0.5.1 keep working.
- One new package comes along: python-calamine (MIT), which reads the workbooks. A computer without internet needs it too.
- If your live mode has `send: [problems]`, expect a few new messages, about channels that went silent and wrong dates.

## 0.5.1 (2026-12-28)

Repairs after a practice trial with untidy real data, on an empty computer with only the first-try guide. Update if you have 0.5.0 or older.

- **Repaired: one huge number could spoil a whole ranking.** If a channel holds packed bits that read as a number above about 1e38, all channels could get the same score. This happened on real satellite data. Channels without such numbers are ranked as before.
- **`pilot start` copes with more kinds of files:** a clock that only counts (`--epoch`), files in one folder that write the time differently, row numbers without a column name. Files that do not belong together are named before the import, and an import that fails leaves nothing behind.
- **Smaller things:** a log file of `pilot watch` gets every line at once, a large import says that it takes minutes, and the first-try guide has one step less.

**What it does not change:** how often the right channel is found. On seven known faults of a real satellite's ground test an affected channel was among the first three for 3, with 0.5.0 for 4, with a very simple method for 3: too few to tell.

**Before you update**

- Back up first (`pilot backup`). Stores, mapping files and sealed answers from 0.5.0 keep working.
- If you have a channel with such huge numbers, make its satellite's old reports again.

## 0.5.0 (2026-12-27)

A better order for short events, and a note that says how far to trust an answer. "First three" means that the right channel is among the first three that ChronoScope names.

**What is new**

- **How far to trust an answer.** For events of more than two hours and at least 15 channels, the report and `pilot rank` say whether the first channel has a clear lead, and how often answers like that were right in a test: about 2 in 3 with a clear lead (90 of 128), about 2 in 5 without (109 of 252).
  The test used real sensor failures in two rivers, none on a satellite. When no channel is marked unusual, there is no such note.
- **Readings that only look odd (events up to two hours).** With at least 1,000 earlier stretches as long as the event, three weaker hints are added for the order: the channel's own score, a move against its three closest channels, and values that repeat. On 715 stretches marked by hand at six weather towers:
  first three for 51%, before 45%, simple methods at most 7%. What is marked unusual does not change.

**Tested on new places, nothing changed for them**

- 907 failures of soil sensors in a forest: first three for 60%, version 0.3.0 has 42%.
- 572 real sensor failures of at most two hours at weather and river stations: version 0.4.0 has 71%, the best simple method 42%.

**What it still gets wrong**

- **It can be wrong with a clear lead too:** about 1 time in 3. A stronger label, "sure", was tested and failed: right for 77%, not 90%. No answer is called sure.
- **About half of the odd-looking readings are still missed,** and pressure sensors gain nothing (24%).
- **Troubles of more than two days, with many sensors:** the right one is among the first three for only about 1 in 4 (26% of 381 in a river).
- **Satellites gain next to nothing.** On all labelled anomalies of two ESA satellites, used before, the result is 114 of 118 (the same as 0.4.0) and 29 of 31 (28 with 0.4.0). A test plant gives 57 of 58 (56). The gain is on weather and river sensors.
- It still does not find the cause, its live alerts are still not validated, and no satellite team has used it on its own data yet. [docs/SCOREBOARD.md](docs/SCOREBOARD.md) has every result.

**Before you update**

- Back up first (`pilot backup`). Stores, mapping files, tokens, open marks, waiting messages, sealed answers and backups from 0.4.0 keep working. This was tried by updating a store with work still open, and 0.4.0 could still read it afterwards.
- **If a program of yours reads the `score`** from `/answers`, the webhook or `ranking.json`: in events of up to two hours it is now a sum and cannot be compared with that of 0.4.0. A score of 3.29 or more can be without a mark, so use `unusual` instead of a limit of your own.
- A report on an old short problem can come out in another order than before. Answers that `pilot blind` has sealed do not change. The order of longer events is the same as in 0.4.0.
- Short events take about a tenth longer (7 seconds) and 0.3 GB more memory (2.1 GB) with 100 channels and a value every minute for four months. Longer events take the same time.

## 0.4.0 (2026-12-26)

Four changes to the order of the channels, each tested before it went in. They help most when one sensor among many is wrong. "First three" below means that the
right channel is among the first three that ChronoScope names.

**What got better**

- **A sensor that is wrong but steady (events up to two hours).** Channels are also compared with those that otherwise show nearly the same. On 776 faults put into 97 real sensors: first three for 73%, before 70%. The gain is on
  sensors that drift or are stuck; shifted ones lose a little (88%, before 91%). The note in the report is "a steady difference to the channels that otherwise show nearly the same". A sensor without such neighbours gains nothing.
- **A sensor that is stuck at one value (events up to two hours).** Standing still for unusually long now counts. On 175 freezes put into real river sensors: first three for 75%, before 17%. The note is "its value stands still for unusually
  long". Sensors that often rest gain nothing.
- **Troubles of more than two hours.** The whole event counts, up to two weeks, not only its first day. On 549 real troubles in a river: first three for 52%, before 45%.
- **Troubles of days.** A channel is also compared with the day just before the event. On 720 other troubles of that river, with about 82 sensors to choose from: first three for 36%, before 28%. If you are not sure when a trouble began, give the
  earlier time: when it is given too late, this gain is gone.

**Where it is still weak**

- **Troubles of more than two days:** the right sensor is among the first three for only 26% of 381. The test asked for 35%, so it failed that mark.
- **Cloudiness (turbidity) sensors:** 28%, and a published method (BARO) gets 35% on the same troubles.
- **Small errors:** on 201 real sensor failures of all kinds the result is 57%, the same as before. Failures with a jump are found for 86%, small ones for 34%.
- **Little of this was tested on satellites.** The new tests come from rivers and a greenhouse. On anomalies of an ESA satellite that were used before, nothing was lost (64 of 68 long ones, before 63).
- It still does not find the cause, its live alerts are still not validated, and no satellite team has used it on its own data yet. [docs/SCOREBOARD.md](docs/SCOREBOARD.md) has every result.

**Before you update**

- Back up first (`pilot backup`). Stores, mapping files, tokens, open marks, waiting messages and sealed answers from 0.3.0 keep working. This was tried by updating a running setup, and 0.3.0 could still read the store afterwards.
- A report on an old problem can come out in another order than before. Answers that `pilot blind` has sealed do not change.
- **If a program of yours reads the `score`** from `/answers`, the webhook or `ranking.json`: in events longer than two hours it is now a sum of four scores and therefore larger. Use `unusual` instead of a limit of your own. What counts as unusual in those
  events has not changed; the score it goes by is `score_5min` in `ranking.json`.
- Reports on long events take about twice as long: 12 seconds instead of 6 for 100 channels with a value every minute for four months.

## 0.3.0 (2026-12-24)

- **Short events are ordered by what the other channels do not explain.** A part that only reacts no longer comes before the one that failed so often: on 198 troubles of real drones the right system was among the first three for 64% instead of 52%, and on 60 sensor failures of a simulated drone for 80% instead of 25%.
  A channel that is unusual only because the others are gets the note "perhaps only a reaction". Reports on short events can come out in another order than with 0.2.0, and take up to twice as long with weeks of data every second.
- **`pilot start`, one command for a first try:** it looks at a CSV or Parquet file, writes the mapping file, imports the data and tests the
  ranking on a list of your past problems. [docs/FIRST_TRY.md](docs/FIRST_TRY.md) is the guide.
- **Dates such as 03/02/2026 are refused** where a time is typed or listed, because countries read them differently. They used to be read with the month first,
  without a word. In a list of anomalies they are accepted when one clear date (13/02/2026) settles the order.
- `pilot blind` stops before ranking when an anomaly is outside the telemetry, takes `--timezone`, and writes the channel names to copy from.
- CSV files with decimal commas (`source.decimal`) and other encodings (`source.encoding`).
- The Windows installer waits up to 2 minutes for the first import, as it says; on a slow computer it could stop after 5 seconds with an error.
- `pilot demo` works after a normal install; it needed a copy of the repository before. Its fault now starts after 15 seconds, and an alarm that
  repeats is shown once in its window.
- **After a security check of the code:** names from the data can no longer become links or calls to everyone in Slack messages, stop an e-mail with a
  line break, or add a line to `alerts.log`; reports cannot run scripts at all; evidence packages are made one at a time and not on a
  nearly full disk; impossible years are refused instead of failing. The details are in [docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md).
  This was the developer's own check, not a review from outside.

**Before you update**

- Back up first (`pilot backup`). Stores, mapping files and tokens stay as they are.
- A date such as 03/02/2026 in a mapping file or a command now stops with a message: write 2026-02-03 or 2026-03-02.
- A program that asks for evidence packages over the web gets the answer 429 while another one is being made, and 507 when the disk is nearly full.

## 0.2.0 (2026-12-23)

The first numbered release. Every copy before it called itself 0.1.0.

**What it does.** Give it the time something went wrong, and it ranks the telemetry channels that behaved most unusually
compared with their own history, with the evidence for each.

- **Reads** CSV and Parquet files, InfluxDB 1.8, 2.7 and 3 Core, PostgreSQL and TimescaleDB, Yamcs, Kafka, MQTT, SatNOGS
  frames, and raw CCSDS packets with an XTCE file. It only reads. Encrypted connections can use your organisation's own
  certificates.
- **Tries a mapping file first** without storing anything (`pilot try`), and checks the data's quality (`pilot check`).
- **Reports** on one anomaly (`pilot report`), with your own notes on similar past events, and a sealed evidence package
  that others can check without ChronoScope (`pilot package`).
- **Live mode** (`pilot watch`): imports as data arrive, and writes a report when someone marks a problem or your own
  alarm in Grafana or Yamcs does. When a channel already stands out it sends a first answer within minutes. Answers go
  to Slack, e-mail, a webhook, Grafana or Yamcs.
- **Messages about alerts and problems**, for the targets that ask for them (`send`): a channel outside your limits, data that
  stop arriving, live mode that has stopped, a disk that is nearly full, backups that fail, a certificate that is about to expire.
- **Hint for a late step:** for channels with a few states, a report names a step that should have followed a command and did not.
- **Web page** (`pilot listen`) over https with your own certificate, with a token for each person, full or read-only, and a list
  of who did what. A view of several satellites (`pilot fleet`), a Grafana dashboard and an Open MCT plugin.
- **A fair test on your own past anomalies**, without sharing data (`pilot blind`, `pilot score`), and a count of how
  often the live alert would have gone off (`pilot rehearse`).
- **Runs day and night** on Linux, Windows or Docker, with backups while it runs, restore, and a setting for how long data are kept
  ([docs/OPERATIONS.md](docs/OPERATIONS.md)). It also installs on computers without a network.

**What it does not do**

- It does not find the cause of a new kind of anomaly.
- Its live alerts are not validated: most of their tests failed. Keep your own alarms.
- No satellite team has used it on its own data yet. The ranking was tested on public data. It passed on ESA
  missions, a test plant and a ship engine. It failed on trouble that builds up or comes back over days (wind turbines) and on
  natural trouble in a distillation plant. [docs/SCOREBOARD.md](docs/SCOREBOARD.md) has every result.
- It does not offer an answer with less than about four days of history.
- Stores and backups are not encrypted. Everything is kept unless you set `keep_data`.
- There is no sign-in with your organisation's own accounts, and tokens do not expire by themselves.
- No outside party has reviewed its security ([docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md)).
- Windows, Linux and macOS are tested on every change. There is no ready always-on setup for macOS.

**Before you update from an older copy**

- Back up first (or copy the store folder, if your copy has no `pilot backup`). Stores made before 0.2.0 are read as they
  are and converted when first written; an older copy may then not be able to read them.
- Installing 0.2.0 replaces the old copy. Before 0.2.0, running the install line again could keep the old copy without a word.
- With the Linux services, copy the new files from `deploy/systemd` as well; on Windows run the new `install.ps1`.

**Licence.** Free for noncommercial use; a company may try it for up to 31 days and then needs a licence
([LICENSE](LICENSE)).
