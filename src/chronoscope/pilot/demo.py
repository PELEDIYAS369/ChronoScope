# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
``pilot demo``: the invented example satellite, replayed live, so the web page can be seen working.

The example's 26 days of history are shifted to end now. Then a new sample of every channel is appended to
the file every few seconds, as a ground station would. After 15 seconds a fault starts (the radio heats up and
the battery voltage sags below its limit); when it is over, its time is marked, and the running watch writes
the report, which recognises the same fault from the example's history, with an
invented cause and fix. The radio's alert can be marked harmless on the page. All of it is invented data, made only to
show the page.
"""
from __future__ import annotations

import json
import shutil
import socket
import threading
import time
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.config import PilotError

EXAMPLE = Path(__file__).resolve().parent / "example"  # the same files as examples/pilot, installed with the program
FEED = "feed.csv"
TIME = "time_utc"
FMT = "%Y-%m-%d %H:%M:%S"
FAULT_AFTER, FAULT_FOR = 15, 60  # seconds: long enough to see normal data first, short enough to wait for the report
FAULT = pd.Timestamp("2026-01-25 14:00"), pd.Timestamp("2026-01-25 16:00")  # the example's own fault (make_demosat.py)
PAST_FAULT = """known_events:
  - start: "{}"
    end: "{}"
    name: Transmitter stuck on
    cause: the radio did not leave transmit mode after a pass, so it heated up and drained the battery (invented)
    fix: restarted the radio, then added a transmit time limit (invented)
"""


def _is_demo(store: Path) -> bool:
    try:
        return json.loads((store / "meta.json").read_text(encoding="utf-8"))["name"].startswith("DemoSat")
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return False


def free_port(first: int, tries: int = 20) -> int:
    """The first free port from ``first`` on: the page must not open on an older demo that has another token."""
    for port in range(first, first + tries):
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                continue  # something answers there; on Windows a second server could still bind to it
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass
    raise PilotError(f"no free port from {first} to {first + tries - 1}; pick another with --port")


def prepare(store: Path, feed_dir: Path, now: pd.Timestamp) -> Path:
    """A fresh store folder and a feed file whose history ends now; returns the mapping file to use."""
    source = EXAMPLE / "demosat.csv"
    if not source.exists():
        raise PilotError(f"the example satellite is not here ({source}); install ChronoScope again")
    for folder in (store, feed_dir):
        if folder.exists() and any(folder.iterdir()):
            if folder == store and not _is_demo(store):
                raise PilotError(f"{store} holds something other than the demo; pick another folder with --store")
            if folder == feed_dir and not (feed_dir / FEED).exists():
                raise PilotError(f"{feed_dir} holds something other than the demo feed; pick another --store")
            shutil.rmtree(folder)
    feed_dir.mkdir(parents=True)
    df = pd.read_csv(source)
    t = pd.to_datetime(df[TIME])
    shift = now.tz_localize(None).floor("s") - t.iloc[-1] - pd.Timedelta(seconds=10)
    df[TIME] = (t + shift).dt.strftime(FMT)
    df.to_csv(feed_dir / FEED, index=False)
    text = (EXAMPLE / "demosat.yaml").read_text(encoding="utf-8")
    text = text.replace("path: demosat.csv", f"path: {FEED}", 1).replace(
        "name: DemoSat (invented data)", "name: DemoSat (invented data, live replay)", 1)
    text = text.replace("channels:\n", "channels:\n  unusual: true          # alerts that can be marked harmless on the page\n", 1)
    text += PAST_FAULT.format(*(f"{at + shift:{FMT}}" for at in FAULT))
    config = feed_dir / "demosat_live.yaml"
    config.write_text(text, encoding="utf-8")
    return config


class Feeder:
    """Appends one invented sample per channel to the feed; ``fault`` adds the radio and battery problem."""

    def __init__(self, feed_dir: Path):
        self.path = feed_dir / FEED
        # the last day again and again, so the replay carries on from where the history ends
        self.rows = pd.read_csv(EXAMPLE / "demosat.csv").drop(columns=[TIME]).tail(144).to_dict("records")
        self.columns = [TIME] + list(self.rows[0])
        self.i = 0
        self.fault_steps = 0

    def step(self, now: pd.Timestamp, fault: bool) -> dict:
        row = dict(self.rows[self.i % len(self.rows)])
        self.i += 1
        if fault:
            self.fault_steps += 1
            row["radio_temp"] = round(min(52 + 1.5 * self.fault_steps, 58), 3)  # above the 18 to 49 seen before
            row["batt_voltage"] = round(max(6.6 - 0.02 * self.fault_steps, 6.3), 3)  # below its 6.8 V limit
            row["mode"] = "SAFE"  # as in the example's past fault, so that the report recognises it
        row[TIME] = now.tz_localize(None).strftime(FMT)
        with self.path.open("a", encoding="utf-8", newline="") as f:
            f.write(",".join(str(row[c]) for c in self.columns) + "\n")
        return row


def run_feeder(feeder: Feeder, store_root: Path, stop: threading.Event, every: float = 2.0,
               fault_after: float = FAULT_AFTER, fault_for: float = FAULT_FOR, log=print, clock=None) -> None:
    """Append a sample every ``every`` seconds; mark the fault once it is over, so the watch reports it."""
    from src.chronoscope.pilot.watch import mark

    clock = clock or (lambda: pd.Timestamp.now(tz="UTC"))
    began, fault_start, marked = time.monotonic(), None, False
    while not stop.is_set():
        elapsed, now = time.monotonic() - began, clock().floor("s")
        fault = fault_after <= elapsed < fault_after + fault_for
        if fault and fault_start is None:
            fault_start = now
            log(f"{now:%H:%M:%S} UTC demo: a fault starts (radio heating, battery voltage sagging)")
        feeder.step(now, fault)
        if fault_start is not None and not fault and not marked:
            mark(_Root(store_root), fault_start, now)
            marked = True
            log(f"{now:%H:%M:%S} UTC demo: fault over and marked; the report follows within a few seconds")
        stop.wait(every)


def console(log=print):
    """
    A log function for the demo's window: rounds without news stay out, and an alarm that comes again with every new
    sample is shown once for its channel and kind. ``alerts.log`` and the page still have every alert.
    """
    from src.chronoscope.pilot.watch import PREFIX

    seen: set[tuple[str, bool]] = set()

    def show(msg) -> None:
        text = str(msg)
        if "new samples" in text or "(new lines)" in text:
            return
        if text.startswith(PREFIX):
            key = text.partition(" UTC ")[2].partition(": ")[0], "is outside" in text  # an unusual change, then the limit
            if key in seen:
                return
            seen.add(key)
            text += "  (shown once here; every alert is on the page)"
        log(text)

    return show


class _Root:  # mark() needs only the store's folder
    def __init__(self, root: Path):
        self.root = Path(root)
