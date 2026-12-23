# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Tells the team when ``pilot watch`` itself is down. It cannot say so itself, so ``pilot listen --config`` looks at its last
note (watch.json) every minute and writes to the ``notify`` targets with ``send: [problems]`` when

- no round has started although one is due, or one has been running for over an hour (``health.status``: late);
- it starts again and again but has not finished a round for over an hour;
- somebody stopped it over an hour ago and it was not started again. A shorter stop is an update, not a problem.

Told once, again after each day it lasts, and once when it runs again. Rounds that fail are told by the watch (``notices.py``).
guard.json keeps what was told, and guard_queue.json the messages that wait: files apart from the watch's own, since a watch that
hangs may still be alive. If the whole computer is off, nobody here can tell: only a monitor on another computer can.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, load_config, utc
from src.chronoscope.pilot.health import LONG_ROUND, ago, status
from src.chronoscope.pilot.notices import REMIND, _message, _z
from src.chronoscope.pilot.notify import PROBLEM, SOLVED, deliver, enqueue, wanted
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import read_json, write_json
from src.chronoscope.pilot.store import Store

FILE, QUEUE = "guard.json", "guard_queue.json"
EVERY = 60.0  # seconds between looks
SURE = pd.Timedelta(minutes=2)  # it must be down for this long while we look: after a reboot both start together
STOPPED = pd.Timedelta(hours=1)  # stopped on purpose, but forgotten?


class Guard:
    def __init__(self, store: Store, config: str | Path, log=print):
        self.store, self.path, self.log = store, Path(config), log
        self.cfg: PilotConfig | None = None
        self.read: tuple | None = None  # the mapping file as it was when last read
        self.down_since: pd.Timestamp | None = None  # as seen by this process
        self.round, self.round_seen = None, now()  # the last finished round, and when it was first seen

    def _config(self) -> PilotConfig | None:
        """The mapping file, read again when it changes. One that cannot be read must not take the web page down."""
        try:
            s = self.path.stat()
            stamp = (s.st_mtime_ns, s.st_size)
        except OSError:
            stamp = ()
        if stamp != self.read:
            self.read = stamp
            try:
                self.cfg = load_config(self.path)
            except (PilotError, OSError) as e:
                self.log(f"cannot read the mapping file, so "
                         f"{'the last good one stays in use' if self.cfg else 'nobody is told when live mode stops'}: {e}")
            else:
                self.log("The team is told when live mode stops." if wanted(self.cfg.notify, "problems") else
                         f"Nobody is told when live mode stops: no notify target in {self.path.name} has send: [problems].")
        return self.cfg

    def _down(self, t: pd.Timestamp) -> tuple[str, pd.Timestamp] | None:
        """Why live mode is down and since when, or None."""
        st = status(self.store.root, clock=lambda: t)
        if st["state"] == "never":
            return None
        if st["state"] == "unknown":
            return st["reasons"][0], self.round_seen
        ended = st.get("round_ended")
        if ended and ended != self.round:
            self.round, self.round_seen = ended, t
        if st["state"] == "stopped":
            since = utc(st["stopped"])
            return (f"it was stopped {ago(t - since)} ago and not started again", since) if t - since >= STOPPED else None
        if st["state"] == "late":
            return st["reasons"][0], utc(ended or st["round_started"] or st["started"])
        quiet = t - self.round_seen
        if quiet > max(LONG_ROUND, 3 * pd.Timedelta(seconds=float(st["interval_seconds"]))):
            return f"it started, but has not finished a round for {ago(quiet)}; does it crash each time?", self.round_seen
        return None

    def _told(self) -> dict:
        path = self.store.root / FILE
        state = read_json(path, {}, self.log)
        try:
            return {k: _z(utc(state[k])) for k in ("since", "told")} if state else {}
        except (PilotError, KeyError, TypeError, ValueError):
            self.log(f"{FILE} cannot be read and starts afresh")
            return {}

    def look(self, session=None) -> None:
        """One look at the watch, and a message if there is news."""
        cfg = self._config()
        if cfg is None or not wanted(cfg.notify, "problems"):
            return
        t, told, message = now(), self._told(), None
        if down := self._down(t):
            why, since = down
            self.down_since = self.down_since or t
            if t - self.down_since >= SURE and (not told or t - utc(told["told"]) >= REMIND):
                told = {"since": told.get("since") or _z(since), "told": _z(t)}
                message = _message(self.store, PROBLEM, utc(told["since"]), t,
                                   f"Live mode is down, so new data are not checked. 'pilot watch': {why}")
        else:
            self.down_since = None
            if told and status(self.store.root, clock=lambda: t)["state"] != "stopped":
                message = _message(self.store, SOLVED, utc(told["since"]), t, "Live mode runs again.")
                told = {}
        if message:
            self.log(message["summary"])
            enqueue(self.store, cfg.notify, message, self.log, "problems", QUEUE)
            write_json(self.store.root / FILE, told)
        deliver(self.store, cfg.notify, session, self.log, QUEUE)

    def run(self, stop: threading.Event) -> None:
        """Until ``stop`` is set. Whatever goes wrong, it looks again a minute later."""
        said = None
        while True:
            try:
                self.look()
                said = None
            except Exception as e:  # noqa: BLE001
                if (text := f"{type(e).__name__}: {e}") != said:
                    self.log(f"cannot check on live mode, will retry: {text}")
                said = text
            if stop.wait(EVERY):
                return
