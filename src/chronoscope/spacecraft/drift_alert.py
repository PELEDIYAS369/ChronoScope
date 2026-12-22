"""
A live alert for slow faults (EXP-037's rule D): twelve hours that look unlike the past, taken over all channels together.

Two views. Level: each channel's average over the last WINDOW samples. Relation: what is left of each channel after
predicting it from the others at the same moment, averaged the same way. Each view gives one number, the mean over
channels of the squared distance from the usual value in SDs, and that number's rank among the past's. ``step`` alerts
when the higher of the two ranks is above what KEEP of the past reached.

All channels must be sampled together, and the past should be normal operation only. ``explain`` names the channels
that stand out most.

Tested once on real wind turbines and FAILED (EXP-037), so live mode does not use it.
"""

from __future__ import annotations

from collections import deque

import numpy as np

WINDOW = 72
KEEP = 0.97
RIDGE = 0.1
CUT = 10.0
FOLDS = 10
BLOCKS = 30  # the past is cut into this many stretches, dealt out to the folds in turn


def _averages(x: np.ndarray, window: int) -> np.ndarray:
    """Mean of the last ``window`` rows at every row that has that many."""
    total = np.cumsum(np.vstack([np.zeros(x.shape[1]), x]), axis=0)
    return (total[window:] - total[:-window]) / window


def _weights(products: np.ndarray, n: int) -> np.ndarray:
    """Column c: how the other channels predict channel c."""
    inverse = np.linalg.inv(products / n + RIDGE * np.eye(len(products)))
    weights = -inverse / np.diag(inverse)
    np.fill_diagonal(weights, 0.0)
    return weights


class DriftAlert:
    """Built from the past (samples x channels); ``step`` takes one new sample and says whether it alerts."""

    def __init__(self, past: np.ndarray, window: int = WINDOW, keep: float = KEEP) -> None:
        past = np.asarray(past, float)
        self.window = window
        self.channels = np.flatnonzero(np.ptp(past, axis=0) > 0)
        past = past[:, self.channels]
        if len(past) < 10 * window or not len(self.channels):
            raise ValueError(f"needs at least {10 * window} past samples and one channel that moves")
        self.mean, self.sd = past.mean(0), past.std(0)
        z = self._scaled(past)
        fold = np.arange(len(z)) * BLOCKS // len(z) % FOLDS
        parts = [z[fold == f].T @ z[fold == f] for f in range(FOLDS)]
        whole = sum(parts)
        left = np.empty_like(z)
        for f in range(FOLDS):  # every stretch is judged by weights that have not seen it
            own = fold == f
            left[own] = z[own] - z[own] @ _weights(whole - parts[f], int((~own).sum()))
        self.weights = _weights(whole, len(z))
        self.usual, self.spread, self.sorted = [], [], []
        ranks = []
        for view in (z, left):
            a = _averages(view, window)
            self.usual.append(np.median(a, axis=0))
            self.spread.append(np.maximum(a.std(0), 1e-9))
            score = (((a - self.usual[-1]) / self.spread[-1]) ** 2).mean(1)
            self.sorted.append(np.sort(score))
            ranks.append(np.searchsorted(self.sorted[-1], score) / len(score))
        self.limit = float(np.quantile(np.maximum(*ranks), keep))
        self.last = [deque(view[-window:], maxlen=window) for view in (z, left)]

    def _scaled(self, x: np.ndarray) -> np.ndarray:
        return np.clip((x - self.mean) / self.sd, -CUT, CUT)

    def _distances(self) -> list[np.ndarray]:
        """Per view: each channel's present average, in SDs from its usual value."""
        return [(np.mean(rows, axis=0) - u) / s for rows, u, s in zip(self.last, self.usual, self.spread)]

    def step(self, sample: np.ndarray) -> bool:
        z = self._scaled(np.asarray(sample, float)[self.channels])
        self.last[0].append(z)
        self.last[1].append(z - z @ self.weights)
        rank = max(np.searchsorted(s, (d**2).mean()) / len(s) for s, d in zip(self.sorted, self._distances()))
        return bool(rank > self.limit)

    def explain(self, top: int = 3) -> list[int]:
        """Columns that are furthest from usual right now, in either view."""
        far = np.maximum(*(np.abs(d) for d in self._distances()))
        return [int(self.channels[c]) for c in np.argsort(-far)[:top]]


def drift_alerts(past: np.ndarray, new: np.ndarray, window: int = WINDOW, keep: float = KEEP) -> np.ndarray:
    """Which rows of ``new`` alert, given ``past`` before them. The same answers as ``step``, all at once."""
    rule = DriftAlert(past, window, keep)
    z = rule._scaled(np.asarray(new, float)[:, rule.channels])
    best = np.zeros(len(z))
    for i, view in enumerate((z, z - z @ rule.weights)):
        a = _averages(np.vstack([np.array(rule.last[i])[1:], view]), window)
        score = (((a - rule.usual[i]) / rule.spread[i]) ** 2).mean(1)
        best = np.maximum(best, np.searchsorted(rule.sorted[i], score) / len(rule.sorted[i]))
    return best > rule.limit
