# ISS Live recordings

Real spacecraft telemetry with a history, for testing ChronoScope end to end (DEC-037).

NASA streams about 300 channels of the International Space Station's telemetry to the public ("ISS Live"),
through Lightstreamer's public server (`push.lightstreamer.com`, adapter set `ISSLIVE`): control moment
gyroscopes, solar array and radiator joints, power channels, cabin pressure and air, cooling loops, water and
waste tanks, attitude, and the station's signal status. The feed is live only: nothing is kept. This repository
records it.

## Where the recordings are

- `.github/workflows/iss-live.yml` records in three-hour slots (00:41, 03:41, ... UTC): each run records to the end
  of its slot plus 30 minutes, so consecutive runs overlap. GitHub drops many scheduled runs and starts others
  hours late, so a run that is still getting data at the end of its slot starts the next run itself. The workflow
  is also triggered every hour, which restarts recording after the feed has been off; a run that finds an earlier
  one still recording for more than 45 minutes exits at once.
- Each run adds its files to the release of the month it started in, tag `iss-live-recordings-YYYY-MM`
  ([releases](https://github.com/PELEDIYAS369/ChronoScope/releases)):
  - `iss-live_<start>_<end>.csv.gz`: every update received, one row each (columns below);
  - `iss-live_<start>_<end>.json`: the run's summary: rows per channel, time with the station's signal acquired,
    spells of more than 60 s without any update, connection events, and whether the feed was silent;
  - `channels.csv`: the channel list the run subscribed to (name, discipline, description, units, coded values).
- A run whose feed sends nothing at all for 10 minutes stops and leaves only its summary (`"feed_silent": true`),
  without starting a next run; the next hourly trigger tries again. A run that has had no live update for an hour
  at the end of its slot does not start a next run either. The summary's `"hand_over"` says what happened.
- This repository has immutable releases turned on: a published release can take no more files. So the month
  being recorded is a **draft** release, which only the repository's collaborators can see, and the first run to
  finish in a new month publishes the months before it as prereleases. From then on a month's files cannot be
  changed or added to.
- Pull requests that change the recorder record 10 minutes into a draft release, `iss-live-test`.

## Getting a time span

```bash
python scripts/iss_feed.py get --start 2026-12-20 --end 2026-12-27 --out examples/pilot/iss_live/2026-12-20_week.csv.gz
```

This downloads the files that overlap the span (kept in `.cache/iss-live`), and writes each update once, sorted
by time. Reading the month still being recorded (a draft) needs `GH_TOKEN` or `GITHUB_TOKEN` set to a token with
push access to the repository; without one, only published months are read. Overlapping runs and each run's first values repeat updates; a repeat is the same channel, `time_utc`
and value, and the first one received is kept. `python scripts/iss_feed.py merge FILES --out OUT` does the same
for files on disk.

Run ChronoScope's pilot kit on it with [examples/pilot/iss_live.yaml](../examples/pilot/iss_live.yaml), which
reads every `.csv.gz` file in `examples/pilot/iss_live/` (a folder git ignores):

```bash
chronoscope pilot ingest --store iss_store --config examples/pilot/iss_live.yaml
chronoscope pilot check --store iss_store
```

## An older recording by others (August 2025)

Someone else recorded part of the feed from 2025-08-06 09:01 to 2025-08-17 15:47 UTC and published it "to use as
you see fit" ([iss-dashboard/ISS-Telemetry-Data](https://github.com/iss-dashboard/ISS-Telemetry-Data)): 41 CSV
files, one row a minute, 165 value columns (control moment gyroscopes, attitude, mass and altitude, power,
radiators, life support, communication, the robotic arms). Until NASA's feed sends again, it is the real station
telemetry with a history that ChronoScope can be tried on (EXP-030):

```bash
python scripts/iss_feed.py archive --out examples/pilot/iss_archive/2025-08.csv.gz
chronoscope pilot ingest --store iss_archive_store --config examples/pilot/iss_archive.yaml
chronoscope pilot rank --store iss_archive_store --time 2025-08-12T16:00:00Z
```

- The files have no header row, and the code that wrote them is not public, so which ISS Live item each column
  holds is not known. `archive` names each column after its file and position (`cmg_wheel_speed_1` to `_4`;
  `total_mass` for a file of one column); the values are as written there, minus the missing ones ("undefined").
- About 74% of the minutes are there: the longest gap is 63.8 hours (14 to 16 August), and the ranking needs
  about 4 days of history before the time it looks at, so it can be asked about 10 to 17 August only.
- Known events in the span: Crew-10's Dragon left the station on 8 August 2025 (hatch closed 20:20 UTC, undocked
  22:15 UTC); `total_mass` drops by 13,719 at 20:32 UTC.

## Columns

| Column | What it is |
|---|---|
| `time_utc` | When the station's ground system stamped the value (from the feed's TimeStamp), ISO 8601 UTC, milliseconds |
| `channel` | The channel's public name, e.g. `S0000004` (port solar alpha rotary joint angle); see `channels.csv` |
| `value` | The value as sent: a number, or a word on a few channels. Not converted; some channels are raw counts (`CNT`) |
| `status` | Status.Class as sent. On `TIME_000001`, `24` means the station's signal is acquired |
| `feed_stamp` | TimeStamp as sent, so `time_utc` can be checked or redone |
| `received_utc` | When the recorder received the update |
| `snapshot` | `1` for the last known values the server sends when a run subscribes, else `0` |

TimeStamp counts hours from 00:00 UTC on 31 December of the year before, so 1 January 00:00 is 24.0. The feed
does not send the year: the recorder uses the year that puts the time nearest to when it was received, so a
value stamped just before New Year and received just after keeps its year.

## What the data can and cannot show

- **No labels.** Nobody marks the anomalies in this feed. It shows that the pipeline runs on a real
  spacecraft's channels and how often its answers are noise; it does not measure accuracy.
- **A public subset.** About 300 of the station's channels, the ones NASA chose for ISS Live.
- **Gaps.**
  - Loss of signal: when the station is out of contact, values stop or repeat. `TIME_000001`'s status shows it,
    and each summary gives the share of time with the signal acquired.
  - The feed itself stops: it was silent from 2026-07-22 to 2026-07-28 according to another project that reads
    it, and every run from 2026-12-19 02:26 UTC to 2026-12-20 00:20 UTC got nothing at all (EXP-028).
  - The recorder: GitHub starts scheduled runs late and drops many (it started three of the first six
    three-hourly slots, one over two hours late, then none of the first five hourly ones). While the feed sends,
    each run starts the next, so the schedule matters only when the feed comes back: the first scheduled run after
    that starts the recording, which can be hours later. Each summary's start and end give the exact coverage.
- **Updates, not samples.** A channel sends a row when it changes, so slow channels have few rows. Resample with
  care: a long gap may be a quiet channel, not missing data.
- **Every update.** The recorder asks for unfiltered dispatching (no updates merged away). If the server ever
  refuses, it records with a queue instead and the summary says `"dispatching": "buffered"`.

## Keeping it running

- GitHub turns off scheduled workflows in a public repository after 60 days without activity in it. If the
  recordings stop, enable the workflow again on the repository's Actions tab.
- GitHub's terms allow Actions for building and testing the project they live in, and ask that a workflow not
  put a load on GitHub out of proportion to its use. The recorder holds one connection on one runner (two during
  the 30-minute overlaps), plus a run of under a minute for each hourly trigger GitHub starts while it is busy, and
  one of about 11 minutes for each one while the feed is off. If it ever has to move, the
  same script runs on any always-on machine:
  `pip install lightstreamer-client-lib==2.2.3`, then `python scripts/iss_feed.py record --out DIR` every three
  hours.
- A release holds up to 1,000 files; a month of runs adds about 500.

`python scripts/iss_feed.py check` asks for a few channels the way Lightstreamer's own ISS Live demo does and
prints what arrives: a quick test of whether the feed is on.

The values are NASA's. ISS Live is NASA's public outreach feed; it is not an archive of record.
