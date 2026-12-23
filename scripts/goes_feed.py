# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Follow two real satellites live: NOAA's GOES-18 and GOES-19 (about 114 channels, a sample every 1 to 5 minutes).

Writes a growing CSV that ``pilot watch`` reads (examples/pilot/goes_live.yaml): first the last 7 days, then every new
sample within about a minute of its publication. A second CSV notes when each sample arrived here. Needs only Python.

    python scripts/goes_feed.py --out examples/pilot/goes_live                 # until Ctrl-C
    python scripts/goes_feed.py --out /tmp/goes --minutes 60
    python scripts/goes_feed.py --out /tmp/goes --once                         # the last 7 days, then stop

The data are public (services.swpc.noaa.gov, U.S. government work). They are quick-look values: NOAA may correct them.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

BASE = "https://services.swpc.noaa.gov/json/goes"
KINDS = {  # file: (short name, field that tells the channels apart, value fields)
    "xrays": ("xray", "energy", ["flux"]),
    "euvs": ("euv", "line", ["value"]),
    "magnetometers": ("mag", None, ["He", "Hp", "Hn", "total"]),
    "differential-protons": ("proton", "energy", ["flux"]),
    "differential-electrons": ("electron", "energy", ["flux"]),
    "differential-alphas": ("alpha", "energy", ["flux"]),
    "integral-protons": ("proton_total", "energy", ["flux"]),
    "integral-electrons": ("electron_total", "energy", ["flux"]),
}
FEED, ARRIVALS, FLARES = "feed.csv", "arrivals.csv", "flares.json"


def samples(kind: str, rows: list[dict]) -> list[tuple[str, str, float]]:
    """(time, channel, value) of every number in one NOAA file, oldest first."""
    name, key, fields = KINDS[kind]
    out = []
    for r in rows:
        for f in fields:
            v = r.get(f)
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            part = str(r[key]).replace(" ", "").replace(">=", "over_") if key else f
            out.append((r["time_tag"], f"G{r['satellite']}_{name}_{part}", float(v)))
    return sorted(out)


class Source:
    """NOAA's files; one that has not changed since the last look is not sent again."""

    def __init__(self, opener=urllib.request.urlopen) -> None:
        self.opener, self.seen = opener, {}

    def get(self, path: str) -> list[dict] | None:
        head = {"Accept-Encoding": "gzip", "User-Agent": "goes-feed"}
        if path in self.seen:
            head["If-Modified-Since"] = self.seen[path]
        try:
            with self.opener(urllib.request.Request(f"{BASE}/{path}", headers=head), timeout=30) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                rows = json.loads(body)
                if r.headers.get("Last-Modified"):
                    self.seen[path] = r.headers["Last-Modified"]
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None
            raise
        return rows if isinstance(rows, list) else None


class Feed:
    def __init__(self, out: Path, source: Source, log=print) -> None:
        self.out, self.source, self.log = out, source, log
        self.known: dict[tuple[str, str], float] = {}
        out.mkdir(parents=True, exist_ok=True)
        if (out / FEED).exists():  # go on where the last run stopped
            with open(out / FEED, newline="", encoding="utf-8") as fh:
                self.known = {(r["time_utc"], r["channel"]): float(r["value"]) for r in csv.DictReader(fh)}

    def round(self, span: str) -> tuple[int, int]:
        """Fetch every file once; (new samples, corrected samples) that were added to the CSV files."""
        new, changed, got = [], 0, []
        for kind in KINDS:
            for sat in ("primary", "secondary"):
                try:
                    rows = self.source.get(f"{sat}/{kind}-{span}.json")
                except (OSError, ValueError) as e:  # one file that fails is tried again in the next round
                    self.log(f"{sat} {kind}: not read, will retry ({type(e).__name__})")
                    continue
                got += samples(kind, rows or [])
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for t, c, v in sorted(got):
            old = self.known.get((t, c))
            if old == v:
                continue
            changed += old is not None
            self.known[(t, c)] = v
            new.append((t, c, v))
        self._add(FEED, ["time_utc", "channel", "value"], new)
        if span != "7-day":
            self._add(ARRIVALS, ["time_utc", "channel", "arrived_utc"], [(t, c, now) for t, c, _ in new])
        return len(new) - changed, changed

    def flares(self) -> None:
        """NOAA's own list of solar flares of the last 7 days, next to the feed."""
        try:
            rows = self.source.get("primary/xray-flares-7-day.json")
        except (OSError, ValueError):
            return
        if rows is not None:
            (self.out / FLARES).write_text(json.dumps(rows), encoding="utf-8")

    def _add(self, name: str, head: list[str], rows: list[tuple]) -> None:
        path = self.out / name
        fresh = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            if fresh:
                w.writerow(head)
            w.writerows(rows)


def main(argv: list[str] | None = None, source: Source | None = None, sleep=time.sleep) -> int:
    p = argparse.ArgumentParser(description="Follow GOES-18 and GOES-19 live, for 'pilot watch'.")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--every", type=float, default=30, help="seconds between two looks (default 30, at least 15)")
    p.add_argument("--minutes", type=float, help="stop after this long (default: run until Ctrl-C)")
    p.add_argument("--once", action="store_true", help="only the last 7 days")
    a = p.parse_args(argv)
    if a.every < 15:
        p.error("--every must be at least 15 seconds: NOAA publishes once a minute")
    feed = Feed(a.out, source or Source())
    new, _ = feed.round("7-day")
    feed.flares()
    channels = len({c for _, c in feed.known})
    print(f"{new:,} samples of {channels} channels written to {a.out / FEED}", flush=True)
    if not channels:
        return 1
    stop = time.monotonic() + 60 * a.minutes if a.minutes else None
    try:
        while not a.once and (stop is None or time.monotonic() < stop):
            sleep(a.every)
            new, changed = feed.round("6-hour")
            feed.flares()
            if new or changed:
                print(f"{datetime.now(UTC):%H:%M:%S} UTC: {new} new samples" + (f", {changed} corrected" if changed else ""), flush=True)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
