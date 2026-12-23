"""
A live alarm for several channels that jump at the same time (EXP-049, EXP-050).

One channel out of a hundred does something new on many days; three within ten minutes rarely do, unless something
happened to the whole machine. A channel jumps when a sample lies more than K standard deviations from the mean of all
its samples before. ``in_a_row`` samples have to: one lost reading (a 0 in a single frame) is not a jump.

It cannot see a fault that moves one or two channels, or moves them slowly.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

import numpy as np

K = 10.5  # standard deviations from the mean; set in EXP-034 on other data
LEAST = 1_000  # samples of a channel before it can jump
MERGE = 250  # jumps of one channel at most this many samples apart are one, told once
IN_A_ROW = 2
TOGETHER = 3  # channels
WITHIN = 600  # seconds
AGAIN = 3_600  # seconds without such a moment before the next alarm
FLAT = 0.01  # a channel that never moved: this share of its largest value stands in for its standard deviation


def beyond(v: np.ndarray) -> np.ndarray:
    """Which samples lie more than K standard deviations from the mean of everything before them."""
    n = np.arange(len(v))
    x = v - v[0]
    s, q = np.r_[0, np.cumsum(x)[:-1]], np.r_[0, np.cumsum(x * x)[:-1]]
    with np.errstate(all="ignore"):
        mean = s / n
        sd = np.sqrt(np.maximum(q / n - mean**2, 0))
    floor = np.maximum(FLAT * np.maximum.accumulate(np.abs(v)), 1e-9)
    return np.abs(x - mean) > K * np.where(sd > 0, sd, floor)


def jumps(v: np.ndarray, in_a_row: int = IN_A_ROW) -> np.ndarray:
    """Positions of the samples at which one channel tells of a jump."""
    on = beyond(v)
    on[:LEAST] = False
    for _ in range(in_a_row - 1):
        on = on & np.r_[False, on[:-1]]
    at = np.flatnonzero(on)
    return at[np.diff(at, prepend=-10 * MERGE) > MERGE]


class Together:
    """The alarm for several channels at once. ``add`` takes the channels' jumps in the order of time, in seconds."""

    def __init__(self, recent: Iterable[tuple[float, str]] = (), last: float = float("-inf"), channels: int = TOGETHER) -> None:
        self.recent, self.last, self.channels = deque(recent), last, channels

    def add(self, t: float, channel: str) -> list[str] | None:
        """The channels that changed together, if this jump starts an alarm."""
        self.recent.append((t, channel))
        while self.recent[0][0] < t - WITHIN:
            self.recent.popleft()
        names = list(dict.fromkeys(c for _, c in self.recent))
        if len(names) < self.channels:
            return None
        new, self.last = t - self.last > AGAIN, t
        return names if new else None


def alarms(told: Iterable[tuple[float, str]], channels: int = TOGETHER) -> list[tuple[float, list[str]]]:
    """(time, channels) of every alarm, from the jumps (time, channel) of all channels in any order."""
    both = Together(channels=channels)
    return [(t, names) for t, c in sorted(told) if (names := both.add(t, c))]
