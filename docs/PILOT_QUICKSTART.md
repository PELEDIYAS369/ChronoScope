# Pilot quick start

From a telemetry file to a first anomaly report, in about 15 minutes.

**What you get:** give ChronoScope the time something went wrong, and it lists the channels that
behaved most unusually then, compared with their own history.

**What you do not get:** the cause, or a validated alarm. See [Limits](#limits).

**Only want to know whether it works on your data?** [FIRST_TRY.md](FIRST_TRY.md) is shorter: one command reads your file and tests it on your own past problems (from version 0.3.0).

## 1. Install (5 minutes)

You need Python 3.11 or newer. A separate environment (venv) keeps it apart from your other Python programs.

> Licence: universities, public research labs and government teams may run ChronoScope free for noncommercial
> work (PolyForm Noncommercial 1.0.0). Companies may try it for up to 31 days (PolyForm Free Trial 1.0.0)
> and need a licence from Utsav after that. See [LICENSE](../LICENSE).

Windows (PowerShell):

```powershell
py -m venv chronoscope-env
chronoscope-env\Scripts\Activate.ps1
pip install https://github.com/PELEDIYAS369/ChronoScope/archive/refs/tags/v0.5.2.zip
```

If Windows refuses to run `Activate.ps1`, first type `Set-ExecutionPolicy -Scope Process RemoteSigned`.

Mac or Linux:

```bash
python3 -m venv chronoscope-env
source chronoscope-env/bin/activate
pip install https://github.com/PELEDIYAS369/ChronoScope/archive/refs/tags/v0.5.2.zip
```

With Git installed, `pip install "git+https://github.com/PELEDIYAS369/ChronoScope@v0.5.2"` does the same. Check it with
`chronoscope pilot --help`; `chronoscope --version` says exactly which one you have (please add it to any question
or problem report). ChronoScope is not on PyPI: a plain `pip install chronoscope` gets an unrelated
package with the same name, so always install from the GitHub address as above.

**Updating later:** [CHANGELOG.md](../CHANGELOG.md) lists the releases and what to do first. Run the same line with the new
number.

The default install has no GPL or AGPL packages. Two extras add them: `satnogs` (AGPL, for `type: satnogs`)
and `causal` (GPL, not needed here). For example:
`pip install "chronoscope[satnogs] @ git+https://github.com/PELEDIYAS369/ChronoScope@v0.5.2"`.

**Docker instead** (from a copy of this repository):

```bash
docker build -t chronoscope .
docker run --rm -v "$PWD:/data" chronoscope pilot check --store mysat_store
```

Every command below then starts with `docker run --rm -v "$PWD:/data" chronoscope` in place of `chronoscope`.
Two additions:

- A server source (step 4) needs its token passed in, for example `docker run --rm -e INFLUX_TOKEN -v "$PWD:/data" chronoscope ...`.
- `pilot listen` (step 5) needs the port published and must listen on all addresses inside the container:
  `docker run --rm -e CHRONOSCOPE_HOOK_TOKEN -p 127.0.0.1:8787:8787 -v "$PWD:/data" chronoscope pilot listen --store mysat_store --host 0.0.0.0`.

Step 6's Kp download is a Python command, so run it from a pip install rather than Docker.

**No network on the operations computer (air-gapped)?** On a computer that has network, with the same
operating system, processor type and Python version, build a bundle and carry it across:

```bash
python scripts/make_offline_bundle.py --out chronoscope-offline --zip     # add --docker for the image too
```

On the offline computer: `sha256sum -c SHA256SUMS`, then `./install.sh` (Windows: `install.ps1`). The install
uses only the bundle's own files (`pip --no-index`). The bundle's `security/` folder holds a software bill of
materials (CycloneDX), a pip-audit report from the build date, a licence report and the
[threat model](security/THREAT_MODEL.md). CI builds the Linux bundle on every change and installs and runs it
in a container with networking switched off; Windows and macOS bundles are built and installed, but not with
networking off. The bundle is checksummed, **not signed**.

## 2. Try the example (2 minutes)

Download this repository (green "Code" button, "Download ZIP") and open a terminal in its folder.
`examples/pilot/` holds 26 days of **invented** telemetry with one invented fault.

```
chronoscope pilot ingest --store demo_store --config examples/pilot/demosat.yaml
chronoscope pilot check --store demo_store
chronoscope pilot report --store demo_store --time 2026-01-25T14:00:00Z --end 2026-01-25T16:00:00Z
```

Open the `.html` file it names. `mode`, `batt_voltage` and `radio_temp` should be the top three. The
example only shows that the tool runs; it says nothing about accuracy.

## 3. Your own data

`chronoscope pilot start telemetry.csv` looks at your file and writes a mapping file to begin with (`mapping.yaml`). Or copy
`examples/pilot/demosat.yaml` and change it. Paths are relative to the mapping file.

**A CubeSat's housekeeping:** `examples/pilot/cubesat_housekeeping.yaml` is a template with the channels worth
sending, by subsystem (power, attitude, comms, computer, thermal), their units, the mode channels, and subsystem
groups so that a report counts unusual channels per subsystem. Keep the channels your satellite has, rename them to
your column names, and delete the rest; nothing in it is required.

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

**An Excel workbook:** `type: excel` with `path` and `time_column`. The largest sheet is read, and every sheet with the same columns. A CSV file is read in parts, a workbook as a whole, so
export very large tables as CSV.

| Setting | Meaning |
|---|---|
| `source.subfolders`, `skip_other_files` | `true`: also read the folders inside `path`; pass over files that lack the needed columns, and name them |
| `source.time_format` | `unix_s`, `unix_ms`, `unix_us`, `unix_ns`, or a pattern such as `"%d/%m/%Y %H:%M:%S"`. Files that write it differently: a list, `["%d.%m.%Y %H:%M:%S", "iso"]` (`iso` is 2026-03-01T12:00:00Z) |
| `source.epoch` | for a clock that only counts: the moment it was zero, with `time_format: unix_s` |
| `source.delimiter`, `skip_rows`, `missing` | separator, lines to skip at the top, list of words that mean "no value" |
| `source.decimal`, `encoding` | `","` for numbers like 7,6; `cp1252` for files that Excel on Windows wrote and that are not UTF-8 |
| `channels.include`, `exclude` | channel names, `*` allowed |
| `channels.units` | shown in reports |
| `channels.status`, `numeric` | force a channel's kind, e.g. a mode stored as 0, 1, 2 is `status` |
| `channels.limits` | `{volt: [6.5, 8.4]}`, for live alerts only; `null` for no limit on that side |
| `channels.operating` | `[engine_speed, load]`, what the machine was asked to do; short events are ranked with its effect taken out |
| `channels.unchanged` | `{batt_temp: 2h}`, the longest time a channel may keep one value, for live alerts only |
| `channels.groups` | `{volt: power, gyro_x: attitude}`, to count unusual channels per subsystem |
| `commands` | a CSV log of telecommands: `path`, `time_column`, `name_column` (see below) |
| `known_events` | past problems (`start`, `end`), so that they do not count as normal; with `name`, `cause` and `fix`, reports show them again (see below) |
| `notify`, `expect_data` | where reports, alerts and problems are sent, and how often data should arrive (section 5) |
| `keep_data` | delete samples older than this, such as `800D` (at least `90D`); without it everything is kept. Counted back from the newest sample. Files are deleted whole, so somewhat more may stay, and each channel keeps its last file. Reports, answers and packages are never deleted. Live alerts compare with the past year and "Seen before?" needs the samples of the old events, so keep more than a year if you can |

**Command log (optional):** with at least 30 days of sent commands, reports say whether an unusual
command came just before the anomaly. List past problems in `known_events` too: the hint relies on them.

```yaml
commands: {path: commands.csv, time_column: time, name_column: command}
```

It is a hint, not the cause (EXP-017 in docs/EXPERIMENTS.md says how far to trust it).

For events of up to two hours the hints can also name a late step, for channels with two to six states (on/off, open/closed, modes):

```
Late step: switch should have turned to 1 after valve turned to 1. In normal operation it came within 10 s (1999 times seen); this time it had not come after 5 minutes.
```

Nothing has to be set up: the pairs are learned from your own history, and a step must have been seen at least 20 times. No such line means that nothing was at least twice as late as usual. It was tested on one station with a real
control and simulated sensors and valves (EXP-057). It does not say why: a machine that stops for another reason misses steps too.

**Past problems with their cause and fix (optional):** write down what you found last time, and a report on a new
anomaly shows the past events that looked most like it, with your own notes.

```yaml
known_events:
  - start: 2026-01-10T03:00:00Z
    end: 2026-01-10T05:00:00Z
    name: Heater stuck on
    cause: relay K3 did not open
    fix: power-cycled the heater line, then changed the thermostat setting
```

Run `pilot ingest` again after changing the list. Two events look alike when the same channels were unusual in both, in the
same direction; with a command log, the same unusual command just before counts too. An
event needs 3 days of data before it, or 30 days once the store holds more than 90. This repeats your notes. It does
not find a cause. On two ESA missions the close matches had the same main cause 95% and 87% of the time (EXP-036). A cause
seen only once or twice before was often missed.

Words such as ON/OFF are recognised as status channels by themselves. Then run the three commands of
step 2 with your own file. `--end` is optional (default: 30 minutes after `--time`); the first
24 hours are examined, plus the 2 hours before. In events longer than 2 hours the order also looks at the rest, up to two weeks (EXP-065), and compares it with the day just before (EXP-066). If you are not sure when it began, take the earlier time.

**Trouble that grew over days or weeks:** mark the last day as well, and compare. On river sensors that were wrong for more than two days, the whole time put the right one among the first three for 26%, out of about 80 (EXP-066). On 24 real wind turbine failures the first day of the build-up put the failed part among the first three for 1, the last
day for 10 (EXP-051). Less than half is right either way, so take it as a hint. The report warns when an event is longer than a day.
Trouble that comes back for minutes and is gone in between is not covered: on 31 such problems the last day put the named part among the first three for 9, no better than chance (EXP-052).

**Short events:** when the event lasts at most 2 hours, the channels are ordered by what they did between `--time` and `--end`,
sample by sample, so give `--end` if you know it. Times that are 5 to 15 minutes too wide did little harm in our practice data; a start that is a few
minutes too late did more. Check the first three channels: the very first is often next to the cause, not the cause itself (EXP-041, EXP-042).

What the other channels explain is taken out of these scores, so that a part that only reacts does not come before the one that failed. A channel that is unusual only because the others are gets the note "perhaps only a reaction". Take it as a hint: on
real drones it was wrong for 5 of 27 (EXP-059). "Not unusual by itself, but it does not fit the other channels" can mean the healthy twin of a broken sensor. Sensors that measure the same thing explain each other, so if all of them fail
together, look at them as a group.

A channel is also compared with those that otherwise show nearly the same. If it is steadily away from them, it gets the note "a steady difference to the channels that otherwise show nearly the same", even inside its usual range. This needs such channels: a sensor that is alone cannot be checked this way.

A channel that normally moves and now keeps one value gets the note "its value stands still for unusually long". A channel that often rests, such as a switch or a rounded value, does not get it. If sensors stop because the machine stops, several will have the note.

With enough history (at least 1,000 earlier stretches as long as the event) three weaker hints are added for the order: the channel's own score, a move against the three channels it usually goes along with, and values that repeat. On weather towers this put the right sensor among the first three for 51%, before 45% (EXP-072).
The hints do not count for what is marked unusual, so a channel can have a score of 3.29 or more and no mark.

**A machine whose load changes:** every reading moves with the load, and that hides a small or slow fault. Name the channels that say what the machine was asked to do, at most six:
`operating: [engine_speed, load]` under `channels:`, then run `pilot ingest` again. For events of at most 2 hours ChronoScope then takes out what follows them, and also looks for a slow shift since the half hour before.
On a real ship engine the faulty part was among the first three channels in 13 of 13 runs, against 6 without the setting (EXP-047). Name only what is commanded or set, not a reading that a fault could change:
the named channels are not ranked themselves. For a spacecraft this could be the heater duty cycle, the transmitter state as a number, or the sun angle; that was not tested.

**Try the mapping file first:** `pilot try` reads a sample and stores nothing.

```bash
chronoscope pilot try --config mysat.yaml               # add --send-test to send each notify target a test message
```

```text
Trying mysat.yaml (MySat). Nothing is stored.
OK    source    hk.csv: 8 samples of 4 channels, 2026-12-19 00:00 to 00:01 UTC
OK    channels  the mapping file keeps all 4 channels in the sample
WARN  channels  channels.include names PANEL_I, which is not in the sample
WARN  channels  channels.limits names BATT_VOLT, which is not in the sample (did you mean BATT_V?)
FAIL  notify[0] slack: environment variable SLACK_WEBHOOK_URL (notify slack.url_env) is not set
1 problem to fix; 2 warnings to look at.
```

It reads the newest file, the last 24 hours of a database (`--hours`, `--until` for an archive that ended
earlier), the last 100 messages of each Kafka partition or 20 seconds of MQTT (`--seconds`). Kafka is read without
the consumer group and MQTT with a client of its own and a clean session, so `pilot watch` misses nothing. A name in
the mapping file that matches no channel would otherwise be skipped without a word (a misspelt limit is never
checked); a channel that was quiet during the sample shows up here too, so these are warnings. It also warns about
samples in the future (usually `timezone`) and rows whose time cannot be read. The exit code is 1 when something
must be fixed, and `--json FILE` writes the findings and every channel found.

**How much data:** about 5 days is the minimum, months are better. `pilot check` tells you. On real ESA
telemetry, 60 days of history ranked about as well as years (EXP-024); shorter histories are not tested.

## 4. Straight from a ground system

> **Tested on real servers, not on a real team's.** Every change runs against InfluxDB 3 Core 3.12 and InfluxDB
> 2.7 over HTTPS, InfluxDB 1.8 with logins on, and the Yamcs 5.14 example simulator with and without logins.

All of them only read. Give ChronoScope a read-only account. Tokens go in an environment variable that
the mapping file names; never write one in the file.

```yaml
source:
  type: influxdb
  url: https://influx.example.org
  version: 2                       # or 3 (InfluxDB 3) or 1, with database: instead of org and bucket
  org: myteam
  bucket: telemetry
  measurements: [eps, obc]
  channel_tags: []                 # tags that tell channels apart
  token_env: INFLUX_TOKEN          # version 1: user_env and password_env
  start: 2026-01-01T00:00:00Z
```

**Which version.** `version: 2` reads Flux: InfluxDB 2, or 1.8 with Flux turned on. `version: 3` (InfluxDB 3 Core
or Enterprise, which have no Flux) and `version: 1` read InfluxQL through the version 1 query API; InfluxDB 2
answers it too, with a bucket's name as the database. When the setting does not fit the server, `pilot try` and
`pilot ingest` name the version the server runs and what to set; a database, bucket or organisation that is not
there is named with the ones that are, and `pilot try` checks every name in `measurements`.

**InfluxDB 3 Core** reads at most 432 files in one request (`--query-file-limit`; about 3 days of its 10-minute
files). When a server refuses a request as too big, ChronoScope halves the window until the server takes it, down
to 10 minutes, and says which `chunk_days` avoids the refusals. Core has only admin tokens, which can also write and
delete: keep the token in the environment variable and nowhere else. Enterprise can make a token that only reads
one database (`--permission "db:telemetry:read"`). InfluxData's cloud services are not tested.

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
  decoder: grbalpha                # needs the satnogs extra, see step 1
  frames: grbalpha.jsonl           # or norad: 47959 and start:, with SATNOGS_DB_TOKEN set
```

### Databases and live streams: PostgreSQL / TimescaleDB, Kafka, MQTT

> **Tested on real servers, not on a real team's.** Every change runs against TimescaleDB 2.17 (PostgreSQL 16),
> Apache Kafka 3.9 and Mosquitto 2.0 (EXP-020), plain and with TLS and logins (below). Install the reader you need first:
> `pip install "chronoscope[postgres] @ https://github.com/PELEDIYAS369/ChronoScope/archive/refs/tags/v0.5.2.zip"`
> (or `[kafka]`, `[mqtt]`, or all three: `[postgres,kafka,mqtt]`). Do not run `pip install chronoscope[...]` on
> its own: a different, unrelated package called "chronoscope" is on PyPI.

```yaml
source:
  type: postgres                   # TimescaleDB is PostgreSQL: same reader
  host: db.example.org
  database: ops
  user: chronoscope_reader         # or user_env:
  password_env: PGPASSWORD
  tls: true                        # needed for a password over the network: encrypts and checks the server
                                   # (without it the link is encrypted only if the server offers it, unchecked)
  table: public.telemetry
  time_column: time
  layout: wide                     # one column per channel (columns: [...] to pick some), or
  # layout: long                   # one row per sample:
  # channel_column: [subsystem, name]    # one column or several, joined with dots
  # value_column: value
  # filter: {satellite: SAT1}      # only rows where these columns equal these values
  start: 2026-01-01T00:00:00Z
```

ChronoScope's session is set read-only, and table and column names are checked and quoted.

```yaml
source:
  type: kafka
  servers: [kafka1.example.org:9093]
  topics: [sat1.housekeeping]
  group: chronoscope               # its place in the topic is kept by Kafka under this name
  tls: true                        # with user_env/password_env: SASL (sasl: SCRAM-SHA-512 by default)
  format: json
```

```yaml
source:
  type: mqtt
  host: broker.example.org
  topics: ["sat1/#"]
  client_id: chronoscope-sat1      # keep it unique and fixed: the broker remembers this client
  format: json
  topic_in_name: true              # channel names start with the topic: sat1/eps/volt
```

**Messages.** `format: json`: each message is an object (or a list of objects) with a `time` and one entry
per channel, nested objects becoming `eps.temp`; or with `layout: long`, `{"time": ..., "channel": ...,
"value": ...}` (`time_key`, `channel_key`, `value_key` and `time_format` change the names). Kafka messages
without a time use Kafka's own timestamp, unless you set `time_key`. `format: ccsds`: each message holds raw
CCSDS packets, decoded with `xtce:` and `time:` as below.

**When messages are kept.** Kafka keeps messages itself; ChronoScope records its place only after the samples
are stored, so nothing is lost if it stops. MQTT does not: under `pilot watch` ChronoScope stays subscribed
and stores what arrived at each round, but messages that arrive while it is not running wait at the broker
only up to the broker's limit (Mosquitto: 1,000; raise `max_queued_messages`, which also covers bursts that arrive
faster than ChronoScope reads them), and a round that is received but not yet stored is lost if
ChronoScope stops. With `per_listener_settings true`, our Mosquitto 2.0.20 test broker kept none of them (0 of 100);
Mosquitto's 2.0.23 release notes list a fix for disconnected sessions with that setting, so use 2.0.23 or later, or
leave the setting off. Use Kafka, or a database, where every sample counts.

- **OpenC3 COSMOS:** export CSV with its Data Extractor, then use `type: csv`. Not tried yet.
- **Raw CCSDS packets:** see below.

### Encrypted connections and your organisation's own certificates

Passwords and tokens are refused over an unencrypted link, except to this computer: use an `https://` address
(InfluxDB, Yamcs, notify targets) or `tls: true` (PostgreSQL, Kafka, MQTT). ChronoScope always checks the
server's certificate and its name; no setting turns that off. If the certificates come from your organisation's
own certificate authority, give that authority's certificate (PEM) as `ca_file`:

```yaml
source:
  type: kafka
  servers: [kafka1.ops.local:9093]
  topics: [sat1.housekeeping]
  tls: true
  ca_file: certs/ops-ca.pem        # relative to the mapping file
  cert_file: certs/chronoscope.pem # a client certificate, for servers that want one (PostgreSQL, Kafka, MQTT)
  key_file: certs/chronoscope.key
  key_password_env: CHRONOSCOPE_KEY_PASSWORD   # only if the key has a passphrase
```

`ca_file` works on every source that reaches a server and on the webhook, grafana, yamcs and email notify targets;
it replaces the computer's list of trusted authorities for that connection. A client certificate's common name is
usually the user name the server sees (PostgreSQL wants them equal). When a connection fails, the message says
why: a certificate from an authority ChronoScope was not told to trust, a certificate for another name, a server
that wants a client certificate, or a port that does not speak TLS.

Tested on every change: InfluxDB 2 and 3 over HTTPS; PostgreSQL that refuses unencrypted logins, with a password and
with a client certificate; Kafka with SCRAM-SHA-512 over TLS and with client certificates; Mosquitto with a
password over TLS and with client certificates. All with certificates from a throwaway test authority (DEC-039).

### Raw CCSDS packets with your XTCE file

If your ground station saves the space packets themselves, ChronoScope can read them with your own XTCE
packet definition (the file Yamcs and many other tools already use). Nothing is sent anywhere.

```yaml
source:
  type: ccsds
  path: packets/                   # a file, a folder (every file in it), or a pattern like passes/*.bin
  xtce: mysat_xtce.xml
  time:                            # packet time = epoch + sum(raw count x seconds per count) - leap_seconds
    epoch: 2000-01-01T12:00:00Z
    parts: {SHCOARSE: 1, SHFINE: 0.0000152587890625}   # CUC: seconds + 1/65536 s
    leap_seconds: 0                # for a TAI clock, today 37
  # root: CCSDSPacket              # only if ChronoScope cannot tell where a packet starts
  # frame_prefix: 0                # bytes your ground station writes before each packet
  # keep_header: false             # true also keeps APID, sequence counter, etc. as channels
```

For CCSDS day-segmented time (days since 1958, milliseconds, microseconds), use
`epoch: 1958-01-01T00:00:00Z` and `parts: {DAYS: 86400, MSEC: 0.001, USEC: 0.000001}`. Units come from
the XTCE file unless `channels.units` says otherwise.

> **What was checked:** on public NASA packets (the CTIM CubeSat and JPSS-1), every one of 1.49 million
> field values matched an independent decoder, LASP's space_packet_parser (EXP-019). Not yet run on a
> team's own XTCE file. ChronoScope reads the common parts of XTCE: inherited containers with
> restrictions, integer/float/enumerated/boolean/fixed string types, polynomial and spline calibrators.
> Packets that need a part it does not read (repeated or conditional entries, sizes set by another
> field) are **skipped and counted** in the `pilot ingest` output, never decoded by guess.

## 5. Live mode

```
chronoscope pilot watch --store mysat_store --config mysat.yaml --interval 60
```

It re-reads changed files, or asks the server for new data, every 60 seconds. A CSV file that a logger keeps
appending to is read from where the last round stopped, once its earlier part is found unchanged; any other change
to a file, and any change to a Parquet or packet file, means reading that file again whole, so for those a new
file per pass or per day works best. When something goes
wrong, tell it in a second terminal, and it writes the report once the data have arrived. If more data
for that time arrive later (another file, stored telemetry from a later pass, or a slower channel), it writes the report again.
It sends a second message only when the first channel, or which of the first three stand out, has changed:

```
chronoscope pilot mark --store mysat_store --time 2026-03-01T12:00:00Z
```

**An early answer.** The full report needs data up to the end of the problem, 30 minutes after the marked time if you give no end. While it waits, the watch looks at the first 2, then 5, then 10 minutes.
As soon as a channel stands out it writes `anomaly_..._early.html` and sends it, marked "early, may change". The full report follows. On staged attacks at a test plant with one sample a second, 31 of 32 early answers
were right (EXP-046); it was not tested on your satellite. If nothing stands out, or the data arrive all at once after a pass, you get only the full report.

Lines marked `UNVALIDATED ALERT` are simple range checks. Do not rely on them. A number is flagged when it falls
outside `channels.limits`, or, for a channel without limits, more than 10% beyond its range over the previous
`--baseline-days` (365 by default); a status word is flagged the first time it appears. Without limits, a channel needs
100 earlier samples before it is checked. Each round checks every sample it stored, whatever its time: a channel that
comes in a later file, stored telemetry older than the samples already in, a value that a re-sent file corrects.
Samples read again unchanged are not checked twice. If one round stores more than 2,000,000 samples, the channels past
that are checked only after their previous newest sample, and the log names those with older samples left unchecked.
A sample dated more than a day after the computer's clock is kept and named once in the log: after a wrong clock or
time zone, a report could be written before its data are in.

**A frozen sensor (optional).** A sensor that keeps sending the same number stays inside its usual range, so the checks above miss it. Set the longest time a
channel may keep one value: `unchanged: {batt_temp: 2h, radio_mode: 3D}` under `channels:` (`30min`, `2h`, `3D`). It alerts once per stretch, also for status
words. A gap in the data longer than the limit starts the count again, so choose a limit well above the usual time between samples. `pilot rehearse` (below) names
limits that would have stayed quiet on your history. A value can also stand still because the equipment is off. ChronoScope does not choose the limits: a rule that did
failed its test (EXP-043).

**Unusual-change alerts (optional).** Add `unusual: true` under `channels:` for a stricter rule: the mean of the last 5
samples is beyond everything the channel did before, by more than 20% of that range. For channels without limits it
takes the place of the 10% check above, which also reacts to single-sample glitches. Each incident is told once.
A change smaller than one step of the sensor is ignored. For a channel that only rises, such as an uptime or packet counter, it watches how fast it rises instead: a restart
to 0 is told, a full counter that starts again is not.

What to expect (EXP-034, three kinds of data it had never seen): it raised no false alert, but found only 101 of 228
power-station faults, 5 of 72 server faults and 0 of 33 on a helicopter testbed. It is good at outages and values that go
too high or too low. **It cannot see a fault that stays inside the usual range**, such as a frozen sensor (set `channels.unchanged` for that), so silence does
not mean that all is well. Its lines are marked `UNVALIDATED ALERT` too.

On real wind turbines (EXP-037) the same rule found 13 of 33 failures and raised a false alarm on 8 of 40 healthy recordings.
Treat an alert as a reason to look, not as a verdict.
On 11 years of ESA Mission 1 (76 channels) it found 43 of 79 anomalies and gave about one other alert a month, a third of what it gave before counters and coarse sensors were allowed for (EXP-050).

**Give it about a year of history first.** On 93 real heating stations (EXP-039), it went off by mistake in roughly 1 of 2 or 3 ordinary
weeks with under three months of history, 1 of 4 with three to five months, 1 of 10 with five to twelve months and 1 of 40 with more
than a year. With a long history it is quiet, but it also missed most faults there.

**Rehearse it on your own history before you switch it on:**

```
chronoscope pilot rehearse --store mysat_store
```

It runs the same rule over everything stored, as if live mode had been on from the first week, and says in how many ordinary weeks it
would have gone off (with under 3 months, 3 to 12 months and over a year of history), which channels sent the most messages,
and how many of your `known_events` it would have announced, next to how many luck alone would give. Nothing is written to the store. If
it finds no more of your faults than luck does, leave it off and use `channels.limits`.

**Was an alert harmless?** Press **Harmless** next to it on the web page (a read-only token cannot), or run:

```
chronoscope pilot harmless --store mysat_store --time "2026-03-01 12:00:00" --channel bus_voltage
```

What the channel did during that alert then counts as normal for it, so the same level stays quiet. Going further still
alerts. Without `--channel`, every unusual-change alert within 30 minutes of that time is marked. `--undo` takes a mark back;
repeats that stayed quiet in the meantime keep counting as normal. An alert about your own limits is answered by changing
`channels.limits`. **There is a price:** a real fault that reaches the same level stays quiet too. Over a year of real wind
turbine data (EXP-038) false alarms fell from 20 to 8 of 50 healthy recordings, but failures found fell from 23 to 14 of 45.

- A channel needs 1,000 earlier samples within `--baseline-days`, and 20,000 or more is better. Below that the alert says
  how many it has: with only 400 samples of a pump testbed, the rule alerted during 68% of the fault-free time (EXP-035).
- List past faults in `known_events`: one that is not listed counts as normal. The list can be changed later.
- Short faults never become normal. A change that lasts 5,000 samples does.
- Leave out channels that are always noisy (`channels.exclude`), or they alert again and again.

- **One writer per store.** Only one `pilot watch` or `pilot ingest` can write a store at a time; a second one stops
  with a message. Reports, ranks, packages and the fleet view can run meanwhile. To add older files while a watch
  runs, put them where the mapping file's `path` points: the watch reads new and changed files by itself.
- **When its own files go wrong.** If a crash or a full disk leaves a cut-off line in `anomalies.jsonl` or
  `answers.jsonl`, that line is skipped and named once, and the rest still count. A state file that cannot be read
  at all (`reports.json`, `notify_queue.json`) is moved aside as `NAME.bad-<time>` and started afresh.
- **Bad data do not stop it.** Broken lines in a CSV file (too many cells, a quote that is never closed, bytes that are no text) are
  left out and counted in the log, as long as they are few. A file that cannot be read is named as a problem, and the
  other files are still read. Samples dated more than a day after the computer's clock are kept and reported, but do not count as the
  newest data. A number that no sensor sends, such as a single 1e30 or -9999, raises an alert once and does not
  widen the channel's past range. A sensor that starts to send words such as `ERR` instead of numbers raises an alert.
- **A marked time that cannot be ranked**, for example for lack of history, is told once to the targets that get the answers.
- **Running it day and night.** [OPERATIONS.md](OPERATIONS.md) has ready setups for Docker and Linux services that start
  again after a crash or a reboot, and says how to back up, restore and upgrade.
- **Is it still running?** `chronoscope pilot status --store mysat_store` says whether the watch is running, late,
  failing or stopped, when its last round ended and how old the newest sample is. It exits with 0 only when all is
  well, so a scheduled task or a monitoring script can use it; add `--max-data-age 3h` to also count a feed that has
  gone quiet for 3 hours, by the dates of the samples and by when the last ones came in. The listener gives the same answer at `GET /health`, with either token: status 200 when all
  is well, 503 when not, for an uptime monitor (`?max_data_age=3h` works there too). The watch counts as late when no
  round has started for two intervals plus two minutes, or one round has run for over an hour. `systemctl stop` and
  `docker stop` end the watch as Ctrl-C does; a crash or a power cut leaves no word, so the watch then shows as late.

### Try it on two real satellites, live

NOAA publishes about 114 channels of its weather satellites GOES-18 and GOES-19, a new sample every 1 to 5 minutes, free and without a login. From the repository's folder, in one terminal:

```bash
python scripts/goes_feed.py --out examples/pilot/goes_live
```

It first writes the last 7 days, then adds every new sample. In a second terminal:

```bash
chronoscope pilot watch --store goes_store --config examples/pilot/goes_live.yaml --interval 15
```

Mark any time with `chronoscope pilot mark --store goes_store --time ...`, and see the web page below with `pilot listen --store goes_store`. These channels measure the Sun and space around the satellites, not the satellites' own health.
Measured on a 40-minute run (EXP-048): samples were 2 to 5 minutes old when they arrived, up to 9 minutes on the 5-minute channels, and a report followed its data after 9 to 12 seconds. In the week after, the ranking named an X-ray channel for only 18 of 48 solar flares (z-score 23), and 23 of 100 ordinary moments would have brought an early answer: treat early answers with care on restless channels.

### Let your own alarms start the report

Your alarms only mark the time, as `pilot mark` does. Keep `pilot watch` running too: it writes the report.
Alarms within 30 minutes of a marked time count as the same problem.

**Yamcs:** add one line to the `source` settings. `pilot watch` then asks Yamcs for alarms of at least that
severity (`WATCH`, `WARNING`, `DISTRESS`, `CRITICAL` or `SEVERE`):

```yaml
  alarms: CRITICAL
```

**Grafana:** choose a secret of at least 16 characters and start the listener in another terminal
(Mac and Linux: `export CHRONOSCOPE_HOOK_TOKEN=...`):

```powershell
$env:CHRONOSCOPE_HOOK_TOKEN = "your-long-secret"
chronoscope pilot listen --store mysat_store
```

**Quickest look:** `python -m src.chronoscope.cli pilot demo` (from the repository folder) replays the invented
example satellite live, with a one-minute fault after 15 seconds, runs `pilot watch` and `pilot listen`,
and opens the web page already signed in. Watch a channel turn red and the report appear; click a channel
for its chart.

**Web page:** while the listener runs, open `http://localhost:8787/` and type your own token (below), the secret, or the
read-only `CHRONOSCOPE_READ_TOKEN`. It shows whether `pilot watch` is running, the latest reports (click one for its
ranked channels and the full report), and every channel's newest value, age and limits, with channels outside
their limits listed first. Click a channel for its chart (limits and report times shown); **Mark a problem**
asks for a report, and each report has **Download evidence package**: the same sealed zip as `pilot package` (a read-only token can do neither). `pilot listen --open` opens the page in your browser. It refreshes every 10 seconds and loads nothing from the internet.

**A token for each person:** instead of sharing the secret, give everybody their own:

```
chronoscope pilot people --store mysat_store --add "Asha"
chronoscope pilot people --store mysat_store --add-read-only "Control room screen"
chronoscope pilot people --store mysat_store --remove "Asha"
chronoscope pilot people --store mysat_store
```

A token is shown once, when it is made; the store keeps only its hash. Removing a person works at once, without a restart,
and the others keep theirs. The page shows who marked a problem, answered an alert or made a package (`GET /activity`, kept in
`activity.jsonl`). What is done with the secret appears as "shared token", so keep it for Grafana and other systems.
Marks made with commands on the ChronoScope computer are not in this list.

In Grafana: Alerting, Contact points, Add, type **Webhook**, URL `http://localhost:8787/grafana`. Under the
optional settings, Authorization header scheme `Bearer`, credentials your secret. Press Test: it marks a time.
Then choose this contact point in your alert rules or notification policy.

If Grafana runs on another computer, add `--host 0.0.0.0` and use this computer's address. Give the listener your
certificate as well, or the secret crosses the network unencrypted:

```
chronoscope pilot listen --store mysat_store --host 0.0.0.0 --tls-cert chronoscope.pem --tls-key chronoscope.key
```

The page and the address for Grafana then start with `https://`. A renewed certificate is taken over without a restart
([details](OPERATIONS.md#others-on-the-network)). An https proxy in front works as well.

**Any other system** (a mission control system, a script, an operator's button): the same listener takes

```bash
curl -X POST http://localhost:8787/alarm -H "Authorization: Bearer $CHRONOSCOPE_HOOK_TOKEN" \
     -d '{"time": "2026-03-01T12:00:00Z", "end": "2026-03-01T12:30:00Z"}'
```

Tested with Grafana 11.2 and Yamcs 5.14.

### Get the answer where you already look

Add a `notify` list to the mapping file. Each time `pilot watch` writes a report (or rewrites it with late
data), it sends the top channels, a one-line summary and the reminder that these are affected channels, not
the cause:

```yaml
notify:
  - {type: slack, url_env: SLACK_WEBHOOK_URL}           # a Slack incoming-webhook address, kept in the environment
  - {type: email, host: smtp.example.org, port: 587, from: chronoscope@example.org, to: [ops@example.org],
     user_env: SMTP_USER, password_env: SMTP_PASSWORD}  # the HTML report is attached; tls: starttls (default) or ssl
  - {type: webhook, url: https://ops.example.org/chronoscope, secret_env: HOOK_SECRET}
  - {type: grafana, url: https://grafana.example.org, token_env: GRAFANA_TOKEN}   # an annotation on your dashboards
  - {type: yamcs, url: https://yamcs.example.org, instance: myproject, token_env: YAMCS_TOKEN, severity: WARNING}
```

**Alerts and problems too.** By default a target gets only reports. `send` lists what else it should get:

```yaml
notify:
  - {type: slack, url_env: SLACK_WEBHOOK_URL, send: [answers, limits, unvalidated, problems]}
  - {type: email, host: smtp.example.org, from: chronoscope@example.org, to: [on-call@example.org], send: [limits, problems]}
expect_data: 3h
```

| `send` | A message when |
|---|---|
| `answers` | a report is written (the default) |
| `limits` | a sample is outside `channels.limits`, or a channel keeps one value for longer than `channels.unchanged` |
| `unvalidated` | another live alert is raised: outside the past range, a new state, an unusual change. These can be false alarms: run `pilot rehearse` before you let the unusual-change alert wake anyone |
| `problems` | `pilot watch` has failed to read the data for 10 minutes, or nothing new has arrived for `expect_data`, or single channels send nothing for that long while others do; and once more when it is over. Also when samples have a wrong date, when live mode itself stops, the disk is nearly full, backups fail or a certificate expires (below) |

The alerts of one round go in one message. A channel is told once, then again only after it was back to normal (at most every
30 minutes) or when it has stayed out for a day. `alerts.log` and the web page still have every alert. Choose `expect_data` longer than your
longest gap between contacts. A single channel counts as gone after `expect_data` or twice its own longest gap of the two weeks before, whichever is longer. **A watch that is not running can send nothing**, so give `pilot listen` the same mapping file with
`--config mysat.yaml`: it tells the `problems` targets when live mode has stopped or hangs, and when it runs again.
It also warns when the disk is nearly full and when the page's certificate is about to expire, and with `--backups FOLDER` when the
newest backup there is over two days old. If the whole computer
is off, only a monitor on another computer can tell ([OPERATIONS.md](OPERATIONS.md)). ChronoScope does not replace the alarms of your control system.

- **Webhook** messages are JSON (`satellite`, `anomaly_start`, `top` with channel, score and detail, `summary`,
  `caveat`). With `secret_env`, the header `X-ChronoScope-Signature: sha256=...` is the HMAC-SHA256 of
  `X-ChronoScope-Timestamp + "." + body`; check it, and refuse old timestamps.
- A message that cannot be delivered, for any reason, waits in `STORE/notify_queue.json` and is tried every round
  for a day; the others are not held up or sent twice. `STORE/notify.log` lists what was sent.
- A console can also ask: `GET /answers` (and `?since=2026-03-01T00:00:00Z`) on the listener, with the same
  token, returns every answer written.
- Servers with certificates from your organisation's own authority: add `ca_file:` to the webhook, grafana, yamcs or
  email target (see "Encrypted connections" above).
- **Before the first anomaly**, `pilot try --config mysat.yaml --send-test` sends every target a test message and
  says which ones failed and why. The test is marked as one: webhook `status` is `"test"` (otherwise `"early"`
  for an early answer, `"written"`, or `"updated with data that arrived late"`; `"alert"`, with a list `alerts`, `"problem"` and `"solved"` for the messages above), the Grafana annotation is tagged `test`, and the Yamcs event has
  severity INFO.
  Tested on real Grafana, Yamcs and SMTP (Mailpit, STARTTLS with a login) servers; Slack with a stand-in only.

**How fast:** in our end-to-end test (EXP-021), a Grafana alert became a signed webhook message and a Grafana
annotation **8.5 seconds** later, with `--interval 10`. The time is mostly the wait for the next round: with
the default `--interval 60`, expect up to about a minute, plus the time to read your data.

## 6. Several satellites on one page

Give every satellite its own store (one mapping file and one `pilot ingest` or `pilot watch` each), then:

```bash
chronoscope pilot fleet --stores sat1_store sat2_store sat3_store --out fleet_page
chronoscope pilot fleet --stores all_stores/ --time 2026-03-01T12:00:00Z --out fleet_page
```

A folder that holds stores counts as all of them. Each satellite is ranked against its own history, exactly
as `pilot rank` does, and one bad store (too little history, no data at that time) is listed with the reason
instead of stopping the rest. `fleet.html` is one self-contained page; `fleet.json` has the same table for a
dashboard.

- **Without `--time`** you get a health snapshot: each satellite's latest hour against its history, plus a
  note when a satellite has sent nothing for 6 hours while the others have. Live detection is not validated
  (EXP-015), so read it as a reading list, not as alarms.
- **With `--time`** every satellite is ranked at the same moment. When two or more stand out, the page says a
  shared factor (space weather, a ground station or ground software change, a command sent to the whole fleet)
  is worth checking, and lists channels unusual on more than one. That is a hint, not a finding.
- **"Stands out"** is stricter than "has an unusual channel". On invented noise, 46% of 31-channel satellites
  had at least one unusual channel in an hour (EXP-022), so a satellite stands out only when it has more
  unusual channels than chance explains, or one channel far beyond anything seen on noise. A small change in
  a single channel can therefore be in that satellite's top 3 without the satellite standing out. These levels
  were set on invented data, not on a real fleet.

### Show the answers in Grafana or Open MCT

`integrations/` has a ready Grafana dashboard (latest answers, fleet table, ChronoScope annotations) and an
Open MCT plugin with the same two tables; `integrations/README.md` says how to install each. Both read the
listener:

```bash
export CHRONOSCOPE_READ_TOKEN=another-long-secret   # read-only: for dashboards, cannot mark alarms
chronoscope pilot fleet --stores all_stores/ --every 300 --out fleet_page &          # keep the fleet view fresh
chronoscope pilot listen --store sat1_store --fleet fleet_page/fleet.json \
    --allow-origin https://openmct.example.org                                       # only if Open MCT is used
```

- `GET /answers?format=table` and `GET /fleet?format=table` return flat rows that any dashboard can show.
- Grafana needs the Infinity data source plugin (Grafana 12, or 11.6.11 and later). Tested with Grafana 12.3.0
  and Infinity 4.1.9; the Open MCT plugin with Open MCT 4.3.1 (EXP-023). Neither has been tried in a team's own
  Grafana or Open MCT yet.

## 7. Resets and space weather (optional)

Download the Kp index, then compare reset rates in storms and quiet time:

```
python -m src.chronoscope.labels.geomagnetic --root kp --start 2025-01-01 --end 2026-01-01
chronoscope pilot storm --store mysat_store --kp kp/labels/geomagnetic/kp_ap.parquet --reset-counter reset_count
```

Use `--uptime uptime_s` instead if the satellite reports time since its last reset.

Storm time is Kp 5.0 or more, as in our EXP-011 study. Kp comes in thirds, so 5- (4.67), which NOAA
already counts as a G1 storm, is quiet time here. Add `--storm-kp 4.67` to count it as storm time.

## 8. Send one incident as a sealed package

When someone outside the team (a customer, an insurer, an investigator) needs the answer for one anomaly, send one
zip that they can check without ChronoScope:

```bash
chronoscope pilot key --out ~/.chronoscope/package.key     # once; prints your public key
chronoscope pilot package --store mysat_store --time 2026-03-01T12:00:00Z --key ~/.chronoscope/package.key
```

The zip in `mysat_store/packages/` holds the report, the ranking as JSON, the data of the top 10 channels from
3 days before to 1 day after (CSV), fingerprints of what was in the store, and `manifest.json` with the SHA-256 of
every file, signed with your key (Ed25519). The person who gets it needs only `incident_verify.py` (one file from
`src/chronoscope/pilot/`) and Python 3:

```bash
python incident_verify.py incident_20260301T120000.zip --expect-key <your public key>
```

It answers VALID only if every file matches, nothing was added or removed, and the signature is by that key
(`chronoscope pilot verify` does the same where ChronoScope is installed).

- Send the public key another way than the zip (say it on a call, put it on your website). Otherwise whoever
  changes the zip can sign it again with their own key.
- A signature shows who sealed the package and that nothing changed since. It does not show when it was made,
  or that the data in your store was right.
- Without a key the package is unsigned: the hashes still catch accidental damage, but anyone could rebuild
  them, and `--expect-key` fails. Keep the key file private; `CHRONOSCOPE_PACKAGE_KEY` can name it instead.

## 9. Test it on your own past anomalies

Before you trust the ranking, check it on problems you already understand. Nothing leaves your computer.

1. List the past anomalies in a CSV with `start`, and optionally `id` and `end` (UTC, or give `--timezone`). Write the year first. Leave the channels out.
2. Rank them all once. This writes `answers.json`, prints its seal (a code to note down), and makes an empty form:

   ```bash
   chronoscope pilot blind --store mysat_store --events anomalies.csv --out mysat_test
   ```

3. In `mysat_test/form.csv`, write the channels that were really affected (several: `a; b; c`; empty if not known).
4. Compare:

   ```bash
   chronoscope pilot score --answers mysat_test/answers.json
   ```

`mysat_test/result.html` shows for how many anomalies an affected channel was in the top 3, how many luck would give,
and how many a plain z-score gets on the same data. If the z-score does as well or better on your satellite, the page
says so. For a fair test, whoever fills in the form should not have seen the answers.

- Every listed anomaly counts: one that cannot be ranked (e.g. too little history before it) is a miss. Times outside the telemetry stop the run before anything is ranked.
- All listed anomalies are left out of what counts as normal, as `known_events` are, for this run only.
- With fewer than 10 anomalies the result proves nothing either way.
- The seal shows that the answers were not changed after you noted it. It cannot show that nobody looked first.
- Fast telemetry takes time: about 10 seconds per anomaly for 10 channels with 5 million samples each.

## Privacy

Everything stays in the store folder on your computer. ChronoScope connects only to the server in your
mapping file (and to GFZ Potsdam for step 7). Delete the store folder to remove everything.

## Limits

- It finds the channels an anomaly affected, **not the cause**.
- It needs the time of the anomaly from you.
- Validated on two ESA missions with numeric telemetry: an affected channel was in the top 3 for 51 of
  55 and 5 of 6 anomalies it was never tuned on. On a third, with status channels, it tied a much simpler method at 4 of 4.
- Not validated on your satellite, on sparse data (such as amateur ground-station beacons), or on short
  histories.
- Live automatic detection is not validated: our test on continuous recorded data failed (EXP-015). A test on pre-cut segments
  passed (EXP-018).
