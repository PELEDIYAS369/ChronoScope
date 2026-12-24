# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Tells the team what would otherwise go wrong quietly. First of all, that ``pilot watch`` is down. It cannot say so itself, so ``pilot listen --config`` looks at its last
note (watch.json) every minute and writes to the ``notify`` targets with ``send: [problems]`` when

- no round has started although one is due, or one has been running for over an hour (``health.status``: late);
- it starts again and again but has not finished a round for over an hour;
- somebody stopped it over an hour ago and it was not started again. A shorter stop is an update, not a problem.

It also tells when the store's disk is nearly full, when the newest backup in ``--backups`` is over two days old, and when the web
page's certificate is about to expire.

Told once, again after each day it lasts, and once when it is over. Rounds that fail are told by the watch (``notices.py``).
guard.json keeps what was told, and guard_queue.json the messages that wait: files apart from the watch's own, since a watch that
hangs may still be alive. If the whole computer is off, nobody here can tell: only a monitor on another computer can.
"""

from __future__ import annotations

import re
import shutil
import threading
from pathlib import Path
from typing import NamedTuple

import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, load_config, utc
from src.chronoscope.pilot.health import LONG_ROUND, ago, status
from src.chronoscope.pilot.notices import REMIND, _message, _z
from src.chronoscope.pilot.notify import PROBLEM, SOLVED, deliver, enqueue, send_now, wanted
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import read_json, write_json
from src.chronoscope.pilot.store import Store
from src.chronoscope.pilot.tls import Server

FILE, QUEUE = "guard.json", "guard_queue.json"
EVERY = 60.0  # seconds between looks
SURE = pd.Timedelta(minutes=2)  # it must be down for this long while we look: after a reboot both start together
STOPPED = pd.Timedelta(hours=1)  # stopped on purpose, but forgotten?
DISK_SHARE, DISK_MOST = 0.05, 20e9  # nearly full: less than 5% free, but never more than 20 GB asked for
BACKUP_LATE = pd.Timedelta(hours=50)  # a nightly backup failed twice
CERTIFICATE = pd.Timedelta(days=14)
KINDS = ("watch", "disk", "backup", "certificate")


class Seen(NamedTuple):
    """What a look found: a problem and since when, or the words for its end. Neither: too early to say."""

    problem: str | None = None
    since: pd.Timestamp | None = None
    over: str | None = None


def room(root) -> tuple:
    """The disk's usage (total, used, free) and how many free bytes count as nearly full."""
    d = shutil.disk_usage(root)
    return d, min(DISK_SHARE * d.total, DISK_MOST)


class Guard:
    def __init__(self, store: Store, config: str | Path, log=print, backups: str | Path | None = None, tls: Server | None = None):
        self.store, self.path, self.log, self.tls = store, Path(config), log, tls
        self.backups = Path(backups) if backups else None
        self.started = now()
        self.told: dict | None = None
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
                self.log("The team is told when live mode stops, the disk fills up, " + ("backups fail, " if self.backups else "") +
                         "or a certificate expires." if wanted(self.cfg.notify, "problems") else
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

    def _watch(self, t: pd.Timestamp) -> Seen:
        if (down := self._down(t)) is None:
            self.down_since = None
            stopped = status(self.store.root, clock=lambda: t)["state"] == "stopped"
            return Seen(over=None if stopped else "Live mode runs again.")
        self.down_since = self.down_since or t
        if t - self.down_since < SURE:
            return Seen()
        return Seen(f"Live mode is down, so new data are not checked. 'pilot watch': {down[0]}", down[1])

    def _disk(self, t: pd.Timestamp) -> Seen:
        d, low = room(self.store.root)
        if d.free < low:
            return Seen(f"The disk with the store is nearly full: {d.free / 1e9:,.1f} GB of {d.total / 1e9:,.0f} GB are free. When it is full, "
                        "live mode can store no new data. Make room, or set keep_data in the mapping file.", t)
        return Seen(over=f"The disk with the store has room again: {d.free / 1e9:,.1f} GB are free." if d.free > 1.2 * low else None)

    def _backup(self, t: pd.Timestamp) -> Seen:
        if self.backups is None:
            return Seen()
        name = re.compile(re.escape(self.store.root.resolve().name) + r"-(\d{8}T\d{6})\d{6}Z\.zip")
        try:
            made = [utc(m[1]) for p in self.backups.iterdir() if (m := name.fullmatch(p.name))]
        except OSError as e:
            made, why = [], f"{self.backups} cannot be read ({type(e).__name__})"
        else:
            why = f"there is none in {self.backups}"
        last = max(made, default=None)
        if t - (last or self.started) > BACKUP_LATE:
            return Seen("There is no recent backup of the store: " + (f"the newest is {ago(t - last)} old" if last is not None else why)
                        + ". The log of the backup job says why.", last if last is not None else self.started)
        return Seen(over="The store is backed up again." if last is not None else None)

    def _certificate(self, t: pd.Timestamp) -> Seen:
        if self.tls is None or self.tls.valid is None:
            return Seen()
        start, end = (pd.Timestamp(x, unit="s") for x in self.tls.valid)
        if end - t < min(CERTIFICATE, (end - start) / 5):  # a fifth: some authorities give certificates for days
            return Seen(f"The certificate of the web page {'expires' if end > t else 'expired'} on {end:%Y-%m-%d %H:%M} UTC. After that, "
                        f"browsers and Grafana refuse the page. Replace {self.tls.cert} and its key.", t)
        return Seen(over=f"The web page has a new certificate, valid until {end:%Y-%m-%d}.")

    def _load(self) -> dict:
        """guard.json: what was told, and when, by kind. Only the parts that are as this module writes them."""
        state = read_json(self.store.root / FILE, {}, self.log)
        out = {}
        for kind in KINDS:
            try:
                out[kind] = {k: _z(utc(state[kind][k])) for k in ("since", "told")}
            except (PilotError, KeyError, TypeError, ValueError):
                if kind in state:
                    self.log(f"{FILE}: {kind!r} cannot be read and starts afresh")
        return out

    def _news(self, kind: str, seen: Seen, t: pd.Timestamp) -> dict | None:
        """The message to send, if any; ``told`` is brought up to date."""
        last = self.told.get(kind)
        if seen.problem and (not last or t - utc(last["told"]) >= REMIND):
            since = last["since"] if last else _z(seen.since)
            self.told[kind] = {"since": since, "told": _z(t)}
            return _message(self.store, PROBLEM, utc(since), t, seen.problem)
        if not seen.problem and seen.over and last:
            del self.told[kind]
            return _message(self.store, SOLVED, utc(last["since"]), t, seen.over)
        return None

    def look(self, session=None) -> None:
        """One look at everything, and a message for each piece of news."""
        cfg = self._config()
        if cfg is None or not wanted(cfg.notify, "problems"):
            return
        if self.told is None:
            self.told = self._load()
        t, messages = now(), []
        for kind in KINDS:
            try:
                seen = getattr(self, f"_{kind}")(t)
            except OSError as e:  # one that cannot be looked at must not hide the others
                self.log(f"cannot check the {kind}: {e}")
                continue
            if m := self._news(kind, seen, t):
                self.log(m["summary"])
                messages.append(m)
        for m in messages:
            try:
                enqueue(self.store, cfg.notify, m, self.log, "problems", QUEUE)
            except OSError as e:  # a full disk is one of the things to tell
                self.log(f"cannot write {QUEUE}, so this message is tried only once: {e}")
                send_now(cfg.notify, m, "problems", session, self.log)
        if messages:
            try:
                write_json(self.store.root / FILE, self.told)
            except OSError as e:
                self.log(f"cannot write {FILE}: {e}")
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
                    self.log(f"cannot check whether all is well, will retry: {text}")
                said = text
            if stop.wait(EVERY):
                return
