# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Record NOAA's real-time solar wind: SOLAR1, ACE and IMAP measure the same wind near the L1 point, one value a minute.

NOAA keeps only the last 24 hours, so ``save`` has to run at least once a day (.github/workflows/solar-wind.yml does).
It adds the rows it has not seen to one file per UTC day. ``feed`` turns those files into the CSV that ``pilot ingest``
reads (examples/pilot/solar_wind.yaml). Needs only Python.

    python scripts/solar_wind_feed.py save --days solar_wind_days
    python scripts/solar_wind_feed.py feed --days solar_wind_days --out examples/pilot/solar_wind/feed.csv

The data are public (services.swpc.noaa.gov, U.S. government work). They are quick-look values: NOAA may correct them,
and the last value seen is kept.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

BASE = "https://services.swpc.noaa.gov/json/rtsw"
KINDS = {  # file: (short name, values that are kept)
    "rtsw_mag_1m.json": ("mag", ("bt", "bx_gsm", "by_gsm", "bz_gsm")),
    "rtsw_wind_1m.json": ("wind", ("proton_speed", "proton_density", "proton_temperature")),
}
VALUES = tuple(v for _, names in KINDS.values() for v in names)
HEAD = ("time_utc", "spacecraft", "instrument", "active", "quality", *VALUES)
GAP = timedelta(minutes=30)  # nobody sent anything for this long: the recorder missed something
Row = dict[str, str]


def fetch(name: str, opener=urllib.request.urlopen, tries: int = 4, sleep=time.sleep) -> list[dict]:
    for k in range(tries):
        try:
            head = {"Accept-Encoding": "gzip", "User-Agent": "solar-wind-feed"}
            with opener(urllib.request.Request(f"{BASE}/{name}", headers=head), timeout=60) as r:
                body = r.read()
            rows = json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)
            if not isinstance(rows, list) or not rows:
                raise ValueError("no rows in it")
            return rows
        except (OSError, EOFError, ValueError) as e:
            if k == tries - 1:
                raise
            print(f"{name}: not read, will retry ({type(e).__name__}: {e})", file=sys.stderr)
            sleep(10 * 2**k)
    return []


def rows_of(name: str, raw: list[dict]) -> list[Row]:
    """The rows of one NOAA file with only the columns that are kept. Rows without any value are left out."""
    kind, fields = KINDS[name]
    out = []
    for r in raw:
        if not r.get("time_tag") or not r.get("source") or all(r.get(f) is None for f in fields):
            continue
        t = datetime.fromisoformat(r["time_tag"].rstrip("Z")).strftime("%Y-%m-%dT%H:%M:%SZ")
        quality = r.get("overall_quality")
        row = {"time_utc": t, "spacecraft": r["source"], "instrument": kind, "active": str(int(r.get("active") is True)),
               "quality": "" if quality is None else str(quality)}
        out.append(row | {v: "" if v not in fields or r.get(v) is None else str(r[v]) for v in VALUES})
    return out


def _key(r: Row) -> tuple[str, str, str]:
    return r["time_utc"], r["spacecraft"], r["instrument"]


def read_day(path: Path) -> list[Row]:
    with gzip.open(path, "rt", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_day(path: Path, rows: list[Row]) -> None:
    """The same rows always give the same bytes, and a crash leaves the old file."""
    text = io.StringIO()
    w = csv.DictWriter(text, HEAD, lineterminator="\n")
    w.writeheader()
    w.writerows(sorted(rows, key=_key))
    part = path.with_suffix(".part")
    part.write_bytes(gzip.compress(text.getvalue().encode(), mtime=0))
    os.replace(part, path)


def save(days: Path, new: list[Row]) -> tuple[int, int]:
    """Add rows to the day files; (rows not seen before, rows that NOAA changed)."""
    days.mkdir(parents=True, exist_ok=True)
    by_day: dict[str, list[Row]] = {}
    for r in new:
        by_day.setdefault(r["time_utc"][:10], []).append(r)
    added = changed = 0
    for day, rows in sorted(by_day.items()):
        path = days / f"solar-wind-{day}.csv.gz"
        known = {_key(r): r for r in read_day(path)} if path.exists() else {}
        before = dict(known)
        known.update({_key(r): r for r in rows})
        added += len(known) - len(before)
        changed += sum(known[k] != r for k, r in before.items())
        if known != before:
            write_day(path, list(known.values()))
    return added, changed


def load(days: Path) -> list[Row]:
    return [r for p in sorted(days.glob("solar-wind-*.csv.gz")) for r in read_day(p)]


def gaps(rows: list[Row]) -> list[tuple[str, str]]:
    """Stretches in which no spacecraft has a value: the recorder came too late, or NOAA was silent."""
    times = sorted({r["time_utc"] for r in rows})
    at = [datetime.fromisoformat(t.rstrip("Z")) for t in times]
    return [(times[i], times[i + 1]) for i in range(len(at) - 1) if at[i + 1] - at[i] > GAP]


def feed(rows: list[Row], out: Path) -> tuple[int, int]:
    """Write time, channel, value for every value whose quality NOAA calls good; (samples, channels)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    n, channels = 0, set()
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["time_utc", "channel", "value"])
        for r in rows:
            for v in VALUES if r["quality"] in ("", "0") else ():
                if r[v] != "":
                    c = f"{r['spacecraft']}_{v}"
                    w.writerow([r["time_utc"], c, r[v]])
                    channels.add(c)
                    n += 1
    return n, len(channels)


def main(argv: list[str] | None = None, get=fetch) -> int:
    p = argparse.ArgumentParser(description="Record NOAA's real-time solar wind from three spacecraft.")
    sub = p.add_subparsers(dest="do", required=True)
    s = sub.add_parser("save", help="add NOAA's last 24 hours to the day files")
    s.add_argument("--days", required=True, type=Path)
    s.add_argument("--copies", nargs="*", type=Path, default=[], help="saved NOAA files (.json or .json.gz) to add instead of the live ones")
    f = sub.add_parser("feed", help="turn the day files into the CSV that 'pilot ingest' reads")
    f.add_argument("--days", required=True, type=Path)
    f.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    if a.do == "feed":
        n, channels = feed(load(a.days), a.out)
        print(f"{n:,} samples of {channels} channels written to {a.out}")
        return 0 if n else 1
    new, failed = [], False
    if a.copies:
        for path in a.copies:
            name = next((k for k in KINDS if path.name.startswith(k.removesuffix(".json"))), None)
            if name is None:
                p.error(f"{path.name}: the name does not start like one of {', '.join(KINDS)}")
            body = path.read_bytes()
            new += rows_of(name, json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body))
    else:
        for name in KINDS:  # one file that fails does not stop the other
            try:
                new += rows_of(name, get(name))
            except (OSError, EOFError, ValueError) as e:
                failed = True
                print(f"{name}: not saved ({type(e).__name__}: {e})", file=sys.stderr)
    added, changed = save(a.days, new)
    rows = load(a.days)
    craft = sorted({r["spacecraft"] for r in rows})
    last = max((r["time_utc"] for r in rows), default="never")
    print(f"{added:,} new rows, {changed} corrected; {len(rows):,} rows of {', '.join(craft)} in all, the last one from {last}")
    for x, y in gaps(rows):
        print(f"nothing from {x} to {y}")
    return 1 if failed or not rows else 0


if __name__ == "__main__":
    sys.exit(main())
