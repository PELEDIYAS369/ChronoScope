# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Readings that no sensor made, left out of a channel's past range for the live alerts.

A flipped bit gives 1e30 once, and many recorders write -9999 where a reading is missing. As part of the past range one
such number hides every later fault for as long as the baseline reaches: anything up to 1e30 has then been seen before.

Left out are, if they lie further from all other readings than FAR times the range of those: numbers of at least HUGE and the
usual markers of a missing reading (MARKERS), as long as they are at most SOME of the samples; and at most FEW samples of any
value that lie even ALONE times as far away. A channel that never moved is judged by the size of its value instead.
What is left out still raises an alert the first time it comes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

HUGE = 1e15
MARKERS = [s * float("9" * n) for n in range(3, 10) for s in (1, -1)] + [-32768.0, 32767.0, 65535.0, -2.0**31, 2.0**31 - 1, 2.0**32 - 1]
FAR, ALONE = 100.0, 1_000.0
SOME, FEW = 0.05, 3
STEADY = 1e6  # for a channel that never moved: times its value, or 1


def _far(v: np.ndarray, low: float, high: float, times: float) -> np.ndarray:
    width = times * (high - low) if high > low else STEADY * max(abs(low), 1.0)
    return (v > high + width) | (v < low - width)


def beyond(v: np.ndarray, low: float, high: float) -> np.ndarray:
    """Which new numbers cannot be readings of a sensor that so far gave ``low`` to ``high``."""
    with np.errstate(over="ignore"):
        return _marker(v) & _far(v, low, high, FAR)


def _marker(v: np.ndarray) -> np.ndarray:
    size = np.abs(v)
    if not len(v) or size.max() < min(map(abs, MARKERS)):
        return np.zeros(len(v), dtype=bool)
    return (size >= HUGE) | np.isin(v, MARKERS)


def no_reading(v: np.ndarray) -> np.ndarray:
    """Which of these numbers are no readings of the sensor."""
    out = np.zeros(len(v), dtype=bool)
    if len(v) < 10 * FEW:
        return out
    marked = _marker(v)
    with np.errstate(over="ignore"):
        away = np.abs(v - np.median(v))
        alone = np.zeros(len(v), dtype=bool)
        left = np.flatnonzero(~marked)
        if len(left) > 2 * FEW:
            alone[left[np.argpartition(away[left], -FEW)[-FEW:]]] = True
        rest = v[~marked & ~alone]
        if not len(rest):
            return out
        low, high = rest.min(), rest.max()
        out = marked & _far(v, low, high, FAR)
        if out.sum() > SOME * len(v):
            out[:] = False
        return out | (alone & _far(v, low, high, ALONE))


class Usual:
    """A channel's lowest and highest reading, from the store's chunk figures; ``pilot watch`` keeps one for all its rounds."""

    def __init__(self) -> None:
        self.seen: dict[tuple[str, int, int], tuple] = {}  # (chunk file, first and last time) -> its range without what is no reading, and that

    def _part(self, store, name: str, c: dict) -> tuple[float | None, float | None, frozenset]:
        key = (c["file"], c["first"], c["last"])
        if key not in self.seen:
            v = store.frame(name, pd.Timestamp(c["first"]), pd.Timestamp(c["last"]), ["timestamp", "value"])["value"].to_numpy(float)
            v = v[~np.isnan(v)]
            bad = no_reading(v)
            good = v[~bad]
            if len(self.seen) > 20_000:
                self.seen.clear()
            self.seen[key] = (float(good.min()), float(good.max()), frozenset(v[bad].tolist())) if len(good) else (None, None, frozenset())
        return self.seen[key]

    def range(self, store, name: str, parts: list[dict], new: np.ndarray) -> tuple[float, float, frozenset]:
        """
        (lowest, highest, numbers left out) of a channel's samples in ``parts`` (``Store.parts``).

        Files are read only where the lowest or highest number is suspiciously far from the ``new`` samples: the
        one with that number, and the next one if that was no reading, and so on.
        """
        left = [dict(c) for c in parts if c["min"] is not None]
        whole = low, high = min(c["min"] for c in left), max(c["max"] for c in left)
        out: set[float] = set()
        usual = new[~_marker(new)]
        if not len(usual):
            usual = np.array([high if abs(high) < abs(low) else low])
        middle, spread = float(np.median(usual)), float(np.ptp(usual))
        for _ in range(2 * len(left)):
            if not left:
                break
            low, high = min(c["min"] for c in left), max(c["max"] for c in left)
            with np.errstate(over="ignore"):
                near, far = sorted((abs(high - middle), abs(low - middle)))
            odd = high if abs(high - middle) == far else low
            if not (abs(odd) >= HUGE or far > FAR * max(near, spread) or (odd in MARKERS and far > 10 * max(near, spread))):
                break
            c = next(c for c in left if odd in (c["min"], c["max"]))
            if "read" in c:
                break  # looked at: it is a reading
            a, b, bad = self._part(store, name, c)
            out |= bad
            c.update(min=a, max=b, read=True)
            left = [c for c in left if c["min"] is not None]
        if not left:
            return *whole, frozenset()
        return low, high, frozenset(out)
