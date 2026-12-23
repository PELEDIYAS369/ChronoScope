"""
"Beyond everything seen before": a live alert for one channel (EXP-034's rule M).

An alert is raised when the mean of the last SMOOTH samples lies outside the lowest-to-highest range of the channel's
past by more than BEYOND of that range. New values join the past GUARD samples later, unless the channel alerted within
GUARD samples of them, so a short fault never becomes normal and a slow start is not learned while it grows. A channel
that has been alerting for HOLD samples has changed for good: its new values become normal.

It cannot see a fault that stays inside the usual range (a frozen sensor, a wrong shape), and a counter that always
rises alerts for ever: leave counters out, or use ``change_alert.py``, which looks at how fast they rise.
"""

from __future__ import annotations

from collections import deque

import numpy as np

SMOOTH = 5
BEYOND = 0.2
GUARD = 1_000
HOLD = 5_000
NEVER = -(10**12)


class RangeAlert:
    """Built from a channel's past; ``step`` takes one new sample and says whether it alerts."""

    def __init__(self, past: np.ndarray, smooth: int = SMOOTH, beyond: float = BEYOND, since: int = 0) -> None:
        """``since``: the first sample of the past that counts for the range."""
        past = np.asarray(past, float)
        self.beyond = beyond
        self.least = 0.0  # an alert needs at least this much beyond the range, in the channel's own unit
        s = smoothed(past, smooth)[since:]
        self.lo, self.hi = float(s.min()), float(s.max())
        same = past.max() == past.min()
        self.floor = max(0.01 * float(np.abs(past).max()), 1e-9) if same else 1e-12  # a channel that never moved
        self.last = deque((float(v) for v in past[-(smooth - 1):]), maxlen=smooth)
        self.waiting: deque[float] = deque()
        self.t = 0
        self.alerted = NEVER  # the latest alert, and the start and extremes of the present run of them
        self.start, self.run_lo, self.run_hi = 0, 0.0, 0.0

    def state(self) -> dict[str, np.ndarray]:
        """Everything ``restore`` needs to go on from here."""
        return {"now": np.array([self.t, self.alerted, self.start], np.int64),
                "levels": np.array([self.lo, self.hi, self.floor, self.run_lo, self.run_hi]),
                "last": np.array(self.last), "waiting": np.array(self.waiting)}

    @classmethod
    def restore(cls, state) -> RangeAlert:
        self = cls.__new__(cls)
        self.beyond, self.least = BEYOND, 0.0
        self.t, self.alerted, self.start = (int(v) for v in state["now"])
        self.lo, self.hi, self.floor, self.run_lo, self.run_hi = (float(v) for v in state["levels"])
        self.last = deque(state["last"].tolist(), maxlen=SMOOTH)
        self.waiting = deque(state["waiting"].tolist())
        return self

    def step(self, value: float) -> bool:
        self.last.append(value)
        x = sum(self.last) / len(self.last)
        if len(self.waiting) == GUARD:
            old = self.waiting.popleft()
            if self.alerted < self.t - 2 * GUARD:
                self.lo, self.hi = min(self.lo, old), max(self.hi, old)
        self.waiting.append(x)
        alert = max(x - self.hi, self.lo - x) > max(self.beyond * max(self.hi - self.lo, self.floor), self.least)
        if alert:
            if self.t - self.alerted > GUARD:
                self.start, self.run_lo, self.run_hi = self.t, x, x
            self.alerted = self.t
            self.run_lo, self.run_hi = min(self.run_lo, x), max(self.run_hi, x)
            if self.t - self.start >= HOLD:
                self.lo, self.hi = min(self.lo, self.run_lo), max(self.hi, self.run_hi)
                self.alerted = NEVER
        self.t += 1
        return alert


def smoothed(x: np.ndarray, w: int = SMOOTH) -> np.ndarray:
    """Mean of each sample and the up to w - 1 before it."""
    c = np.cumsum(np.r_[0.0, x])
    head = min(w, len(x) + 1)
    return np.r_[c[1:head] / np.arange(1, head), (c[w:] - c[:-w]) / w]


def alerts(past: np.ndarray, new: np.ndarray, **settings) -> np.ndarray:
    """Which samples of ``new`` alert, given ``past`` before them. ``settings`` are ``RangeAlert``'s."""
    rule = RangeAlert(past, **settings)
    return np.fromiter((rule.step(v) for v in np.asarray(new, float).tolist()), bool, len(new))
