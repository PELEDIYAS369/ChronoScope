"""
Allow for a machine's operating condition (EXP-047): what is left of a channel after the part that follows the load.

The fit uses past samples only. ``late_shift`` then finds a fault that grows slowly: did the second half of the event settle
at another level than the time just before it, more than in equally long stretches of the past?
"""

from __future__ import annotations

import numpy as np

from src.chronoscope.spacecraft.short_faults import MAX_PAST, plant_score, rarity


def _terms(condition: np.ndarray, mean: np.ndarray, sd: np.ndarray) -> np.ndarray:
    q = (condition - mean) / sd
    i, j = np.triu_indices(q.shape[1])
    return np.c_[np.ones(len(q)), q, q[:, i] * q[:, j]]


def left_over(v: np.ndarray, condition: np.ndarray, a: int, use: np.ndarray | None = None) -> np.ndarray:
    """``v`` minus its quadratic least-squares fit on ``condition`` (samples, channels), fitted on the samples before ``a``
    (only those marked in ``use``)."""
    past = np.arange(a) if use is None else np.flatnonzero(use[:a])
    mean, sd = condition[past].mean(0), condition[past].std(0)
    terms = _terms(condition, mean, np.where(sd > 0, sd, 1.0))
    centre = v[past].mean()
    coef = np.linalg.lstsq(terms[past], v[past] - centre, rcond=None)[0]
    return v - centre - terms @ coef


def late_shift(v: np.ndarray, a: int, b: int, before: int, avoid: np.ndarray | None = None) -> float:
    """Rarity of: mean of the second half of v[a:b] minus mean of the ``before`` samples before a. Past stretches that touch
    a sample marked in ``avoid``, in themselves or in the time before them, do not count."""
    n = b - a
    blocks = (min(a, MAX_PAST) - before) // n
    if blocks < 1:
        return 0.0
    s = a - n * np.arange(blocks, -1, -1)  # the last one is the event itself
    c = np.r_[0.0, np.cumsum(v[:b] - v[a - 1])]
    half = s + n // 2
    move = np.abs((c[s + n] - c[half]) / (n - n // 2) - (c[s] - c[s - before]) / before)
    ok = np.ones(blocks, bool)
    if avoid is not None:
        m = np.r_[0, np.cumsum(avoid[:a])]
        ok = m[s[:-1] + n] == m[s[:-1] - before]
    return rarity(float(move[-1]), move[:-1][ok])


def adjusted_score(v: np.ndarray, condition: np.ndarray, a: int, b: int, before: int, avoid: np.ndarray | None = None) -> tuple[float, float]:
    """(EXP-047's score B, its late shift alone) of a channel for the event v[a:b]; nothing after b is looked at."""
    q = left_over(v[:b], condition[:b], a, None if avoid is None else ~avoid)
    shift = late_shift(q, a, b, before, avoid)
    return max(plant_score(q, a, b, avoid), shift), shift
