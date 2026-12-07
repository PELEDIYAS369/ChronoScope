# Pilot quick start

From a telemetry file to a first anomaly report, in about 15 minutes.

**What you get:** give ChronoScope the time something went wrong, and it lists the channels that
behaved most unusually then, compared with their own history.

**What you do not get:** the cause, or a validated alarm. See [Limits](#limits).

## 1. Install (5 minutes)

You need Python 3.11 or newer and a copy of this repository. Open a terminal in its folder.

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Mac or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Try the example (2 minutes)

`examples/pilot/` holds 26 days of **invented** telemetry with one invented fault.

```
python -m src.chronoscope.cli pilot ingest --store demo_store --config examples/pilot/demosat.yaml
python -m src.chronoscope.cli pilot check --store demo_store
python -m src.chronoscope.cli pilot report --store demo_store --time 2026-01-25T14:00:00Z --end 2026-01-25T16:00:00Z
```

Open the `.html` file it names. `mode`, `radio_temp` and `batt_voltage` should be the top three. The
example only shows that the tool runs; it says nothing about accuracy.

## 3. Your own data

Copy `examples/pilot/demosat.yaml` and change it. Paths are relative to the mapping file.

**CSV or Parquet, one column per channel:**

```yaml
name: MySat
source:
  type: csv                 # or parquet
  path: telemetry/*.csv     # a file, a folder or a pattern
  time_column: time
  time_format: unix_ms      # leave out for times like 2026-03-01T12:00:00Z
  timezone: UTC             # for times without an offset
```

**CSV or Parquet, one row per sample:** add

```yaml
  layout: long
  channel_column: name
  value_column: value
```

| Setting | Meaning |
|---|---|
| `source.time_format` | `unix_s`, `unix_ms`, `unix_us`, `unix_ns`, or a pattern such as `"%d/%m/%Y %H:%M:%S"` |
| `source.delimiter`, `skip_rows`, `missing` | separator, lines to skip at the top, list of words that mean "no value" |
| `channels.include`, `exclude` | channel names, `*` allowed |
| `channels.units` | shown in reports |
| `channels.status`, `numeric` | force a channel's kind, e.g. a mode stored as 0, 1, 2 is `status` |
| `channels.limits` | `{volt: [6.5, 8.4]}`, for live alerts only; `null` for no limit on that side |
| `channels.groups` | `{volt: power, gyro_x: attitude}`, to count unusual channels per subsystem |
| `commands` | a CSV log of telecommands: `path`, `time_column`, `name_column` (see below) |
| `known_events` | past problems (`start`, `end`), so that they do not count as normal |

**Command log (optional):** with at least 30 days of sent commands, reports say whether an unusual
command came just before the anomaly. List past problems in `known_events` too: the hint relies on them.

```yaml
commands: {path: commands.csv, time_column: time, name_column: command}
```

It is a hint, not the cause (EXP-017 in docs/EXPERIMENTS.md says how far to trust it).

Words such as ON/OFF are recognised as status channels by themselves. Then run the three commands of
step 2 with your own file. `--end` is optional (default: 30 minutes after `--time`); at most the first
24 hours are examined, plus the 2 hours before.

**How much data:** about 5 days is the minimum, months are better. `pilot check` tells you.

## 4. Straight from a ground system

> **Not tested against live servers yet.** The InfluxDB and Yamcs readers were built from the public
> documentation and tested with made-up answers. Expect small fixes on first contact.

All of them only read. Give ChronoScope a read-only account. Tokens go in an environment variable that
the mapping file names; never write one in the file.

```yaml
source:
  type: influxdb
  url: https://influx.example.org
  version: 2                       # or 1, with database: instead of org and bucket
  org: myteam
  bucket: telemetry
  measurements: [eps, obc]
  channel_tags: []                 # tags that tell channels apart
  token_env: INFLUX_TOKEN          # version 1: user_env and password_env
  start: 2026-01-01T00:00:00Z
```

```yaml
source:
  type: yamcs
  url: https://yamcs.example.org
  instance: myproject
  parameters: [/MySat/EPS/BatteryVoltage, /MySat/OBC/Mode]
  token_env: YAMCS_TOKEN           # or user_env and password_env
  start: 2026-01-01T00:00:00Z
```

```yaml
source:
  type: satnogs
  decoder: grbalpha                # needs: pip install satnogs-decoders (AGPL licence)
  frames: grbalpha.jsonl           # or norad: 47959 and start:, with SATNOGS_DB_TOKEN set
```

- **OpenC3 COSMOS:** export CSV with its Data Extractor, then use `type: csv`. Not tried yet.
- **Raw CCSDS packets:** not supported; they need each mission's packet definitions.

## 5. Live mode

```
python -m src.chronoscope.cli pilot watch --store mysat_store --config mysat.yaml --interval 60
```

It re-reads changed files, or asks the server for new data, every 60 seconds. When something goes
wrong, tell it in a second terminal, and it writes the report once the data have arrived:

```
python -m src.chronoscope.cli pilot mark --store mysat_store --time 2026-03-01T12:00:00Z
```

Lines marked `UNVALIDATED ALERT` are simple range checks. Do not rely on them.

## 6. Resets and space weather (optional)

Download the Kp index, then compare reset rates in storms and quiet time:

```
python -m src.chronoscope.labels.geomagnetic --root kp --start 2025-01-01 --end 2026-01-01
python -m src.chronoscope.cli pilot storm --store mysat_store --kp kp/labels/geomagnetic/kp_ap.parquet --reset-counter reset_count
```

Use `--uptime uptime_s` instead if the satellite reports time since its last reset.

## Privacy

Everything stays in the store folder on your computer. ChronoScope connects only to the server in your
mapping file (and to GFZ Potsdam for step 6). Delete the store folder to remove everything.

## Limits

- It finds the channels an anomaly affected, **not the cause**.
- It needs the time of the anomaly from you.
- Validated on two ESA missions with numeric telemetry: an affected channel was in the top 3 for 51 of
  55 and 5 of 6 unseen anomalies. On a third, with status channels, it tied a much simpler method at 4 of 4.
- Not validated on your satellite, on sparse data (such as amateur ground-station beacons), or on short
  histories.
- Automatic detection is not validated: our test of it failed (EXP-015).
