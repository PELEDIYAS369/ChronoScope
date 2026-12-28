"""
Unusual-change alerts for live mode (``channels.unusual: true`` in the mapping file). Off by default.

The rule is EXP-034's (``spacecraft/range_alert.py``): per numeric channel, the mean of the last 5 samples lies outside
everything the channel did before by more than 20% of that range, and by at least one step of its scale. For a counter
it looks at how fast it rises (``change_alert.py``, EXP-049). On three kinds of data it had never seen it raised no
false alert at all, but found only 101 of 228, 5 of 72 and 0 of 33 faults, so it did not pass its test. It cannot see a
fault that stays inside the usual range. These alerts stay marked unvalidated.

Each channel's state is kept in ``unusual/<channel id>.npz`` and goes on from round to round. It starts from the
channel's samples within the baseline, without known events. Short faults are never learned as normal; a change that
lasts 5,000 samples is. The state is built again when it is missing or ``known_events`` changed, leaving out the rule's
own earlier alerts too, except those an operator marked harmless (``harmless.py``): what the channel did then is normal.
Samples older than the newest one checked are not checked (the range check still does).
With a short history the rule gives many false alerts (EXP-035), so an alert says when there are under ENOUGH samples.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.harmless import SECOND, marks
from src.chronoscope.pilot.state import replace
from src.chronoscope.pilot.usual import ALONE, beyond, no_reading
from src.chronoscope.spacecraft.change_alert import ChangeAlert
from src.chronoscope.spacecraft.range_alert import GUARD, NEVER, SMOOTH

MIN_PAST = 1_000  # samples before the rule says anything
ENOUGH = 20_000  # fewer than this, and the alert says that false alerts are likely
MERGE = 250  # alerts at most this many samples apart are one incident, told once
FOLDER = "unusual"
NONE = np.zeros(0, np.int64)


def _near(times: np.ndarray, spans: np.ndarray) -> np.ndarray:
    """Which of the sorted ``times`` lie inside any of the (k, 2) inclusive ``spans``."""
    d = np.zeros(len(times) + 1, int)
    np.add.at(d, np.searchsorted(times, spans[:, 0], "left"), 1)
    np.add.at(d, np.searchsorted(times, spans[:, 1], "right"), -1)
    return np.cumsum(d)[:-1] > 0


def _spans(rows) -> np.ndarray:
    return np.array(rows, np.int64).reshape(-1, 2)


class Channel:
    """The rule, the time of its newest sample, and its own alerts so far (first and last time of each incident)."""

    def __init__(self, rule: ChangeAlert, until: int, known: np.ndarray, alerts: np.ndarray, history: int,
                 quiet: int = MERGE + 1, harmless: np.ndarray = NONE, spike: int = -1) -> None:
        self.rule, self.until, self.known, self.alerts = rule, until, known, alerts
        self.history = history  # samples seen so far
        self.quiet = quiet  # samples since the last alert
        self.spike = spike  # samples of an alert that began with one number ALONE times further off than the whole range; else -1
        self.harmless = harmless  # times of the alerts an operator marked harmless

    @classmethod
    def build(cls, past: pd.Series, known: np.ndarray, alerts: np.ndarray,
              harmless: np.ndarray = NONE) -> "Channel | None":
        if len(past) < MIN_PAST:
            return None
        past = past[~no_reading(past.to_numpy(float))]
        t = past.index.as_unit("ns").asi8
        guard = int(GUARD * np.median(np.diff(t)))
        first, last = alerts[:, :1], alerts[:, 1:]
        faults = alerts[~((first < harmless + SECOND.value) & (last >= harmless)).any(1)]
        keep = ~_near(t, known) & ~_near(t, faults + np.array([-guard, guard]))
        if keep.sum() < MIN_PAST:
            return None
        x = past.to_numpy(float)
        return cls(ChangeAlert(x[keep], np.diff(x, prepend=x[0])[keep]), int(t[-1]), known, alerts, int(keep.sum()), harmless=harmless)

    def feed(self, new: pd.Series, every: list[pd.Timestamp] | None = None) -> tuple[pd.Timestamp, float, float, float] | None:
        """Go on with samples after ``until``; (time, mean, low, high) of the first new incident, or None. ``every`` gets all their times."""
        told = None
        for t, v in zip(new.index.as_unit("ns").asi8.tolist(), new.to_numpy(float).tolist()):
            rule = self.rule.rule
            low, high = rule.lo, rule.hi
            if self.rule.step(v):
                if self.rule.rule is not rule:  # just now seen to be a counter, or no longer one
                    rule = self.rule.rule
                    low, high = rule.lo, rule.hi
                if self.quiet > MERGE:
                    self.alerts = np.r_[self.alerts, _spans([[t, t]])]
                    self.spike = 0 if high > low and not self.rule.counter and max(v - high, low - v) > ALONE * (high - low) else -1
                    told = told or (pd.Timestamp(t), sum(rule.last) / len(rule.last), low, high)
                    if every is not None:
                        every.append(pd.Timestamp(t))
                self.alerts[-1, 1] = t
                self.quiet = 0
                self.spike += self.spike >= 0
                if rule.alerted == NEVER:  # a lasting change, now normal
                    self.alerts = self.alerts[:-1]
                    self.quiet = MERGE + 1
            else:
                self.quiet += 1
                if 0 <= self.spike <= SMOOTH:  # a flipped bit, and over: what comes next is not the same incident
                    self.quiet = MERGE + 1
                self.spike = -1
            self.until = t
            self.history += 1
        return told

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")
        np.savez(tmp, until=self.until, quiet=self.quiet, history=self.history, known=self.known,
                 alerts=self.alerts, harmless=self.harmless, spike=self.spike, **self.rule.state())
        replace(tmp, path)

    @classmethod
    def load(cls, path: Path) -> "Channel | None":
        try:
            with np.load(path) as z:
                return cls(ChangeAlert.restore(z), int(z["until"]), _spans(z["known"]), _spans(z["alerts"]),
                           int(z["history"]), int(z["quiet"]), z["harmless"] if "harmless" in z else NONE,
                           int(z["spike"]) if "spike" in z else -1)
        except Exception:  # missing, unreadable, or from an older version: build it again
            return None

    @staticmethod
    def told(path: Path) -> np.ndarray:
        """The alerts in a saved file, also one from an older version, so that what they were about does not become normal."""
        try:
            with np.load(path) as z:
                return _spans(z["alerts"])
        except Exception:  # missing or unreadable
            return _spans([])


def _numbers(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").dropna()


def check(store, c: str, new: pd.Series, baseline_days: float, prefix: str, limit: pd.Timestamp | None = None) -> tuple[bool, str | None]:
    """(whether the rule checked every new sample, the alert line for the first new incident or None). It passes over samples after
    ``limit``, whose date is wrong, since it goes forward in time only, and numbers that are no readings (``usual.py``)."""
    new = _numbers(new)
    given = len(new)
    if limit is not None:
        new = new.loc[:limit]
    if new.empty:
        return False, None
    path = store.root / FOLDER / f"{store.meta['channels'][c]}.npz"
    known = _spans([[pd.Timestamp(a).value, pd.Timestamp(b).value] for a, b in store.meta.get("known_events") or []])
    harmless = np.array(sorted(t.value for t in marks(store.root).get(c, ())), np.int64)
    ch, first = Channel.load(path), new.index[0]
    if ch is None or (limit is not None and ch.until > limit.value) or not np.array_equal(ch.known, known) or not np.array_equal(ch.harmless, harmless):
        start = first - pd.Timedelta(days=baseline_days)
        _, past = store.load(c, start=start, end=first - pd.Timedelta(1))
        ch = Channel.build(_numbers(past), known, ch.alerts if ch is not None else Channel.told(path), harmless)
        if ch is None:
            return False, None
    after = pd.Timestamp(ch.until) + pd.Timedelta(1)
    if first > after:  # stored while no watch was running
        _, missed = store.load(c, start=after, end=first - pd.Timedelta(1))
        missed = _numbers(missed)
        ch.feed(missed[~beyond(missed.to_numpy(float), ch.rule.level.lo, ch.rule.level.hi)])
    odd = beyond(new.to_numpy(float), ch.rule.level.lo, ch.rule.level.hi)
    whole = first >= after and len(new) == given and not odd.any()
    told = ch.feed(new[~odd].loc[after:])
    ch.save(path)
    if told is None:
        return whole, None
    t, x, low, high = told
    by = "and it had never changed before"
    if high > low:
        by = f"by {max(x - high, low - x) / (high - low):.0%} of that range"
    if ch.history < ENOUGH:
        by += f". It has only {ch.history:,} samples of history, so this may be a false alert"
    what = f"a move of {x:.4g} a sample in this counter" if ch.rule.counter else f"{x:.4g}"
    return whole, (f"{prefix} {t:%Y-%m-%d %H:%M:%S} UTC {c}: unusual change, {what} (mean of its last {SMOOTH} samples) is "
                   f"beyond everything seen before ({low:.4g} to {high:.4g}), {by}")
