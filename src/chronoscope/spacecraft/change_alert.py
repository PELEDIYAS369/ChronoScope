"""
EXP-034's live alert (``range_alert.py``) without two kinds of false alerts found on a real satellite's telemetry, and
an alarm for several channels that change together (EXP-049).

- **Coarse sensors.** A value that is nearly always 0 and sometimes 1 has a mean of five samples that keeps reaching new
  heights. Nothing new was measured. So a channel must go beyond its past by at least one step of its own scale, the
  smallest change it ever made between two samples.
- **Counters.** A number that only rises (uptime, packets, errors) is beyond everything seen before all the time. For
  such a channel the rule looks at how much it rises from sample to sample. A restart to 0 is then a change; a counter
  that is full and starts again (8, 16, 24 or 32 bits) is not.
- **Together.** One channel out of a hundred does something new on many days. TOGETHER channels within WITHIN rarely do.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

import numpy as np

from src.chronoscope.spacecraft.range_alert import RangeAlert

TOGETHER = 3  # channels
WITHIN = 600  # seconds
AGAIN = 3_600  # seconds without such a moment before the next alarm
RISES = 20  # a counter rose at least this often and fell at most FALLS times as often
FALLS = 0.02
SIZES = tuple(2.0**b for b in (8, 16, 24, 32))


class ChangeAlert:
    """Built from a channel's past; ``step`` takes one new sample and says whether it alerts."""

    def __init__(self, past: np.ndarray) -> None:
        past = np.asarray(past, float)
        d = np.diff(past)
        self.level = RangeAlert(past)
        self.level.least = float(np.abs(d[d != 0]).min()) if d.any() else 0.0
        self.ups, self.downs, self.previous = int((d > 0).sum()), int((d < 0).sum()), float(past[-1])
        top = self._top(float(np.quantile(d[d >= 0], 0.999)) if (d >= 0).any() else 0.0)
        for i in np.flatnonzero(d < 0):
            d[i] = _unwrapped(d[i], top)
        self.rise = RangeAlert(np.r_[0.0, d])

    @staticmethod
    def _top(rise: float) -> float:
        return 2 * max(rise, 1.0)

    @property
    def counter(self) -> bool:
        return self.ups >= RISES and self.downs <= FALLS * self.ups

    @property
    def rule(self) -> RangeAlert:
        """The rule that speaks for this channel now."""
        return self.rise if self.counter else self.level

    def step(self, value: float) -> bool:
        d = value - self.previous
        self.previous = value
        self.ups += d > 0
        self.downs += d < 0
        level = self.level.step(value)
        rise = self.rise.step(_unwrapped(d, self._top(self.rise.hi)) if d < 0 else d)
        if d:
            self.level.least = min(self.level.least, abs(d)) if self.level.least else abs(d)
        return rise if self.counter else level

    def state(self) -> dict[str, np.ndarray]:
        """Everything ``restore`` needs to go on from here."""
        return {**{f"level_{k}": v for k, v in self.level.state().items()}, **{f"rise_{k}": v for k, v in self.rise.state().items()},
                "moves": np.array([self.ups, self.downs], np.int64), "scale": np.array([self.level.least, self.previous])}

    @classmethod
    def restore(cls, state) -> ChangeAlert:
        self = cls.__new__(cls)
        self.level = RangeAlert.restore({k: state[f"level_{k}"] for k in ("now", "levels", "last", "waiting")})
        self.rise = RangeAlert.restore({k: state[f"rise_{k}"] for k in ("now", "levels", "last", "waiting")})
        self.ups, self.downs = (int(v) for v in state["moves"])
        self.level.least, self.previous = (float(v) for v in state["scale"])
        return self


def _unwrapped(d: float, top: float) -> float:
    """How much a counter rose if it was full and started again, when that is a usual rise; else ``d`` as it is."""
    return next((d + size for size in SIZES if 0 <= d + size <= top), d)


class Together:
    """The alarm for several channels at once. ``add`` takes the channels' new alerts in the order of time, in seconds."""

    def __init__(self, recent: Iterable[tuple[float, str]] = (), last: float = float("-inf"), channels: int = TOGETHER) -> None:
        self.recent, self.last, self.channels = deque(recent), last, channels

    def add(self, t: float, channel: str) -> list[str] | None:
        """The channels that changed together, if this alert starts an alarm."""
        self.recent.append((t, channel))
        while self.recent[0][0] < t - WITHIN:
            self.recent.popleft()
        names = list(dict.fromkeys(c for _, c in self.recent))
        if len(names) < self.channels:
            return None
        new, self.last = t - self.last > AGAIN, t
        return names if new else None
