"""
"Frozen": a live alert for a channel that keeps sending the same number (EXP-043's rule F).

A working sensor's last digit moves, so the same value many times in a row is rare, and how many is normal differs from
channel to channel. An alert is raised when the number of equal samples in a row passes TIMES times the longest such run
in the channel's past (and LEAST samples). A run that raised an alert does not join the past. The rule is silent until
the channel has MIN_SAMPLES samples, MIN_DAYS days and MIN_CHANGES changes of value behind it, so status words and
channels that move a few times a year never alert.

It says that the numbers stand still, not why: a machine that is switched off holds its values honestly.
"""

from __future__ import annotations

import numpy as np

TIMES = 3
LEAST = 10
MIN_SAMPLES = 20_000
MIN_DAYS = 30
MIN_CHANGES = 1_000
DAY = 86_400  # times are in seconds


class Frozen:
    """One channel, sample by sample; ``step`` says whether this sample raises the alert (once per run)."""

    def __init__(self) -> None:
        self.first = self.value = None
        self.samples = self.changes = 0  # before the present run
        self.run = self.longest = 0
        self.ready = self.alerted = False

    def step(self, t: float, value: float) -> bool:
        if self.first is None:
            self.first, self.value = t, value
        elif value != self.value:
            self.samples += self.run
            self.changes += 1
            if not self.alerted:
                self.longest = max(self.longest, self.run)
            self.value, self.run = value, 0
            self.ready = (self.samples >= MIN_SAMPLES and self.changes >= MIN_CHANGES
                          and t - self.first >= MIN_DAYS * DAY)
            self.alerted = False
        self.run += 1
        if self.ready and not self.alerted and self.run > self.limit:
            self.alerted = True
            return True
        return False

    @property
    def limit(self) -> int:
        """Equal samples in a row that are still normal."""
        return max(TIMES * self.longest, LEAST)


def runs(t: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The same rule over a whole recording: each run's first sample, its limit, whether the rule was ready, whether it alerted."""
    start = np.flatnonzero(np.r_[True, v[1:] != v[:-1]])
    length = np.diff(np.r_[start, len(v)])
    ready = (start >= MIN_SAMPLES) & (np.arange(len(start)) >= MIN_CHANGES) & (t[start] - t[0] >= MIN_DAYS * DAY)
    longest = np.maximum.accumulate(np.r_[0, np.where(length > LEAST, 0, length)])[:-1]  # short runs never alert
    alerted = np.zeros(len(start), bool)
    top, since, steps = 0, 0, []
    for i in np.flatnonzero(length > LEAST).tolist():
        n = int(length[i])
        if n <= top:
            continue
        if ready[i] and n > max(TIMES * max(top, int(longest[i])), LEAST):
            alerted[i] = True
            continue
        steps.append((since, i + 1, top))
        top, since = n, i + 1
    steps.append((since, len(start), top))
    for a, b, x in steps:
        np.maximum(longest[a:b], x, out=longest[a:b])
    return start, np.maximum(TIMES * longest, LEAST), ready, alerted
