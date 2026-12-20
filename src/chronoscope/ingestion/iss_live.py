# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — NASA's public ISS telemetry feed (ISS Live), and the files recorded from it

NASA streams part of the International Space Station's telemetry to the public through Lightstreamer:
server ``SERVER``, adapter set ``ADAPTER_SET``, one item per channel (for example S0000004, the port solar
alpha rotary joint angle), MERGE mode, with the fields in ``FIELDS``. The channel list, with descriptions and
units, is published with Lightstreamer's ISS Live demo (``CHANNEL_LIST_URL``).

The feed keeps no history. scripts/iss_feed.py records it (.github/workflows/iss-live.yml runs it in three-hour
slots on GitHub's runners) into gzip CSV files, one row per update, kept as assets of one release per month
(tag ``iss-live-recordings-YYYY-MM``); see docs/ISS_LIVE_DATA.md. The rows have the columns in ``COLUMNS``:

    time_utc      when the station's ground system stamped the value (the TimeStamp field), ISO 8601 UTC
    channel       the item (channel) name, e.g. S0000004
    value         the Value field as sent: a number, or a word on a few channels
    status        the Status.Class field as sent; on TIME_000001, "24" means the station's signal is acquired
    feed_stamp    the TimeStamp field as sent, so time_utc can be checked or redone
    received_utc  when the recorder received the update
    snapshot      1 for the values the server sends on subscribing (the last known ones), else 0

TimeStamp counts hours from 00:00 UTC on 31 December of the year before, so 1 January 00:00 is 24.0 (ISS Mimic
reads it this way, and Lightstreamer's demo shows it as day-of-year/hh:mm:ss). The year is not sent.

An older recording made by others covers 2025-08-06 to 2025-08-17 (``ARCHIVE_REPO``); ``archive_rows`` reads
its files.
This module is standard library only, so the recorder runs without ChronoScope's own dependencies;
``merge`` imports pandas when called.
"""

from __future__ import annotations

import csv
import gzip
import math
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Mapping

SERVER = "https://push.lightstreamer.com"
ADAPTER_SET = "ISSLIVE"
CHANNEL_LIST_URL = "https://demos.lightstreamer.com/ISSLive/assets/PUIList.xml"
FIELDS = ("TimeStamp", "Value", "Status.Class", "Status.Indicator", "Status.Color", "CalibratedData")
TIME_CHANNEL = "TIME_000001"   # its Status.Class says whether the station's signal is acquired
AOS_CLASS = "24"

COLUMNS = ("time_utc", "channel", "value", "status", "feed_stamp", "received_utc", "snapshot")
RECEIVED, SNAPSHOT = COLUMNS.index("received_utc"), COLUMNS.index("snapshot")
CHANNEL_COLUMNS = ("channel", "discipline", "description", "units", "enum", "ops_name", "eng_name")
FALLBACK_CHANNELS = Path(__file__).with_name("iss_live_channels.csv")

# One release per month. Releases cannot change once published in this repository, so the month being
# recorded stays a draft, and is published when the month is over (.github/workflows/iss-live.yml).
TAG_PREFIX = "iss-live-recordings-"
TAG_RE = re.compile(r"^iss-live-recordings-\d{4}-\d{2}$")
FILE_RE = re.compile(r"^iss-live_(\d{8}T\d{6}Z)_(\d{8}T\d{6}Z)\.(csv\.gz|json)$")  # a run's data and summary
_STAMP = "%Y%m%dT%H%M%SZ"
_HOURS_IN_LEAP_YEAR_PLUS_DAY = 367 * 24


# -- times -------------------------------------------------------------------------------------------- #

def feed_time(stamp: object, received: datetime) -> datetime | None:
    """
    TimeStamp (hours from 00:00 UTC on 31 December of the year before) as a UTC time, or None.

    The year is not sent, so it is the one that puts the time nearest to ``received``: a value stamped
    late on 31 December and received just after midnight keeps its old year.
    """
    try:
        hours = float(str(stamp).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(hours) or not 0 <= hours <= _HOURS_IN_LEAP_YEAR_PLUS_DAY:
        return None
    offset = timedelta(milliseconds=round(hours * 3_600_000))   # to the nearest millisecond, as written out
    best = None
    for year in (received.year - 1, received.year, received.year + 1):
        t = datetime(year - 1, 12, 31, tzinfo=timezone.utc) + offset
        if best is None or abs(t - received) < abs(best - received):
            best = t
    return best


def iso(t: datetime) -> str:
    """'2026-12-19T02:41:13.123Z' (UTC, milliseconds)."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def file_name(start: datetime, end: datetime) -> str:
    """Name of a recorded file: the UTC start and end of the run that made it."""
    return f"iss-live_{start.astimezone(timezone.utc):{_STAMP}}_{end.astimezone(timezone.utc):{_STAMP}}.csv.gz"


def file_span(name: str) -> tuple[datetime, datetime] | None:
    """(start, end) of a run from the name of its data file or summary, or None if it is neither."""
    m = FILE_RE.match(Path(name).name)
    if not m:
        return None
    a, b = (datetime.strptime(x, _STAMP).replace(tzinfo=timezone.utc) for x in m.groups()[:2])
    return a, b


def release_tag(t: datetime) -> str:
    """The monthly release that keeps the files of runs started at ``t``."""
    return f"{TAG_PREFIX}{t.astimezone(timezone.utc):%Y-%m}"


# An older recording of the feed by others: one row a minute (Unix time, then one value per column, no header row)
# in 41 files, 165 columns in all, 2025-08-06 09:01 to 2025-08-17 15:47 UTC, published "to use as you see fit". Which
# ISS Live item each column holds was not published, so a column is named after its file and position.
ARCHIVE_REPO = "iss-dashboard/ISS-Telemetry-Data"
ARCHIVE_COMMIT = "b550dd8cf278339750fc7a1899aa1a43bd583954"   # the last one, 2025-08-17
ARCHIVE_COLUMNS = ("time_utc", "channel", "value")
ARCHIVE_FILES = (
    "communication/commands_received.csv",
    "communication/ku_band.csv",
    "communication/s_band.csv",
    "control_moment_gyroscopes/cmg_bearing_temperatures.csv",
    "control_moment_gyroscopes/cmg_momentum.csv",
    "control_moment_gyroscopes/cmg_online_count.csv",
    "control_moment_gyroscopes/cmg_roll_pitch_yaw.csv",
    "control_moment_gyroscopes/cmg_spin_motor_current.csv",
    "control_moment_gyroscopes/cmg_vibrations.csv",
    "control_moment_gyroscopes/cmg_wheel_speed.csv",
    "life_support/airlock_pressures.csv",
    "life_support/airlock_tanks.csv",
    "life_support/cabin_readings.csv",
    "life_support/harmony_coolant_temperatures.csv",
    "life_support/lab_air_composition.csv",
    "life_support/lab_coolant_temperatures.csv",
    "life_support/o2_production.csv",
    "life_support/tanks_various.csv",
    "life_support/tranquility_air_composition.csv",
    "life_support/tranquility_coolant_temperatures.csv",
    "power/battery_charger_assemblies.csv",
    "power/in_flight_refill_unit.csv",
    "power/port_solar_arrays.csv",
    "power/spacesuit_power_supply.csv",
    "power/stbd_solar_arrays.csv",
    "radiators/port_thermal_radiator.csv",
    "radiators/stbd_thermal_radiator.csv",
    "robotics/spdm1_joints.csv",
    "robotics/spdm2_joints.csv",
    "robotics/spdm_body_roll.csv",
    "robotics/ssrms_joints.csv",
    "spacecraft_state/altitude.csv",
    "spacecraft_state/commanded_attitude_quaternions.csv",
    "spacecraft_state/gnc_propagated_state_vectors.csv",
    "spacecraft_state/inertial_attitude_rate.csv",
    "spacecraft_state/longitude_latitude.csv",
    "spacecraft_state/lvlh_attitude_quaternions.csv",
    "spacecraft_state/solar_beta_angle.csv",
    "spacecraft_state/total_mass.csv",
    "spacecraft_state/yaw_pitch_roll.csv",
    "spacecraft_state/yaw_pitch_roll_error.csv",
)
ARCHIVE_MISSING = {"", "undefined", "null", "NaN"}


def archive_rows(name: str, text: str) -> Iterator[tuple[str, str, str]]:
    """
    The values in one file of the older recording (``ARCHIVE_FILES``) as (time_utc, channel, value) rows. A file
    of one column gives its name as the channel (``total_mass``); otherwise the columns are numbered from 1
    (``cmg_wheel_speed_1``). Missing values ("undefined") are left out.
    """
    stem = name.rsplit("/", 1)[-1].removesuffix(".csv")
    for row in csv.reader(text.splitlines()):
        if not row or not row[0].strip().isdigit():
            continue
        t = iso(datetime.fromtimestamp(int(row[0]), timezone.utc))
        values = row[1:]
        for i, v in enumerate(values, 1):
            v = v.strip()
            if v not in ARCHIVE_MISSING:
                yield t, stem if len(values) == 1 else f"{stem}_{i}", v


def slot_end(now: datetime, hours: float = 3.0, overlap_minutes: float = 30.0, offset_minutes: int = 41) -> datetime:
    """
    When a scheduled run started at ``now`` should stop.

    Runs are scheduled every ``hours`` from 00:00 UTC plus ``offset_minutes`` (00:41, 03:41, ...), but GitHub
    may start one late. A run records to the end of its slot plus ``overlap_minutes``, so the next run starts
    before it stops even when that one is late too; a late start does not move the stop.
    """
    now = now.astimezone(timezone.utc)
    period = timedelta(hours=hours)
    origin = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=offset_minutes)
    if now < origin:
        origin -= timedelta(days=1)
    slots = (now - origin) // period
    return origin + (slots + 1) * period + timedelta(minutes=overlap_minutes)


def feed_alive(live_updates: int, last_received: datetime | None, now: datetime, quiet_minutes: float = 60.0) -> bool:
    """
    Is the feed still sending? Some live update came in this run (not only the last known values), the latest
    within ``quiet_minutes``. At the end of its slot a recording run starts the next one itself only then; while
    the feed is off, the hourly schedule tries again.
    """
    return live_updates > 0 and last_received is not None and now - last_received <= timedelta(minutes=quiet_minutes)


# -- rows ------------------------------------------------------------------------------------------------ #

def update_row(channel: str, values: Mapping[str, object], received: datetime, snapshot: bool = False) -> list[str]:
    """One CSV row (``COLUMNS``) for an update; ``values`` maps the feed's field names to what it sent."""
    t = feed_time(values.get("TimeStamp"), received)

    def text(field: str) -> str:
        v = values.get(field)
        return "" if v is None else str(v)

    return [iso(t) if t else "", channel, text("Value"), text("Status.Class"), text("TimeStamp"), iso(received),
            "1" if snapshot else "0"]


def aos_share(status_changes: Iterable[tuple[datetime, str]], start: datetime, end: datetime) -> float | None:
    """
    Share of [start, end) in which TIME_000001's last status was "24" (signal acquired).

    ``status_changes`` are (received time, Status.Class) pairs in time order. Before the first one the
    status is unknown and that time is left out; None if nothing is known.
    """
    known = acquired = 0.0
    changes = sorted(status_changes)
    for i, (t, status) in enumerate(changes):
        a = max(t, start)
        b = min(changes[i + 1][0] if i + 1 < len(changes) else end, end)
        if b <= a:
            continue
        span = (b - a).total_seconds()
        known += span
        acquired += span if str(status) == AOS_CLASS else 0.0
    return acquired / known if known > 0 else None


# -- channel list ------------------------------------------------------------------------------------------ #

def parse_channel_list(xml_text: str | bytes) -> list[dict[str, str]]:
    """The demo's PUIList.xml -> one dict per channel (``CHANNEL_COLUMNS``), in file order, each name once."""
    root = ET.fromstring(xml_text)
    out, seen = [], set()

    def child(sym: ET.Element, tag: str) -> str:
        e = sym.find(tag)
        return " ".join((e.text or "").split()) if e is not None and e.text is not None else ""

    for discipline in root.iter("Discipline"):
        for sym in discipline.iter("Symbol"):
            name = child(sym, "Public_PUI")
            if not name or name in seen or " " in name:
                continue
            seen.add(name)
            out.append({"channel": name, "discipline": discipline.get("name", ""),
                        "description": child(sym, "Description"), "units": child(sym, "UNITS"),
                        "enum": child(sym, "ENUM"), "ops_name": child(sym, "OPS_NOM"),
                        "eng_name": child(sym, "ENG_NOM")})
    return out


def write_channels(rows: Iterable[Mapping[str, str]], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CHANNEL_COLUMNS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def read_channels(path: str | Path = FALLBACK_CHANNELS) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]


# -- recorded files ------------------------------------------------------------------------------------------ #

def gzip_file(src: str | Path, dst: str | Path) -> None:
    """Compress a finished CSV (written plain while recording, so a crash cannot leave a broken archive)."""
    with open(src, "rb") as fin, gzip.open(dst, "wb", compresslevel=9) as fout:
        while chunk := fin.read(1 << 20):
            fout.write(chunk)


def merge(paths: Iterable[str | Path], start: datetime | None = None, end: datetime | None = None):
    """
    Recorded files -> one table (pandas DataFrame, ``COLUMNS``), each update once, sorted by time_utc.

    Runs overlap, and every new subscription starts with the last known values again, so the same update
    (same channel, time_utc and value) can be in several files: the first one received is kept. Rows without
    a readable TimeStamp are dropped. ``start``/``end`` keep time_utc in [start, end).
    """
    import pandas as pd

    frames = [pd.read_csv(p, dtype=str, keep_default_na=False) for p in paths]
    frames = [f for f in frames if len(f)]
    if not frames:
        return pd.DataFrame(columns=list(COLUMNS))
    df = pd.concat(frames, ignore_index=True)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = ""
    def utc(x):  # naive times are UTC
        x = pd.Timestamp(x)
        return x.tz_localize("UTC") if x.tzinfo is None else x.tz_convert("UTC")

    t = pd.to_datetime(df["time_utc"], format="ISO8601", errors="coerce", utc=True)
    keep = t.notna()
    if start is not None:
        keep &= t >= utc(start)
    if end is not None:
        keep &= t < utc(end)
    df = df[keep].assign(_t=t[keep])
    df = (df.sort_values(["received_utc"], kind="stable")
            .drop_duplicates(["channel", "time_utc", "value"], keep="first")
            .sort_values(["_t", "channel"], kind="stable"))
    return df[list(COLUMNS)].reset_index(drop=True)
