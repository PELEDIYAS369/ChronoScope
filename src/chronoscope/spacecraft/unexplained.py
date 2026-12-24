"""
What a channel does that the others do not explain (EXP-059): to tell the cause of a trouble from the parts that react to it.

In normal operation every channel is predicted from the other channels now and from the recent past of ALL channels, a ridge
regression on the values LAGS samples ago. What is left over is the part that nothing else explains. A part that only reacts follows from the others, so
little of it is left; the cause does not follow from anything. The short-event score then runs on what is left over.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from src.chronoscope.spacecraft.short_faults import plant_score

LAGS = (1, 5, 30)  # samples; chosen on HAI 22.04, CATS and a distillation plant (all used before) and the practice days of EXP-059
RIDGE = 1e-3
CLIP = 20.0  # standard deviations
MOST_ROWS = 40_000
STANDS_OUT = 1.3  # EXP-060: a channel does this much in 1 of 20 ordinary stretches; without one there is nothing to explain


def left_over(v: np.ndarray, normal: np.ndarray, others_now: bool = True, rng: np.random.Generator | None = None) -> np.ndarray:
    """What the others and the past do not explain, in standard deviations, for (samples, channels) ``v``. It is learned from the
    samples marked in ``normal``; a sample there must have ``max(LAGS)`` samples of the same recording before it.
    ``others_now`` False: from the past alone."""
    rows = np.flatnonzero(normal)
    rows = rows[rows >= max(LAGS)]
    out = np.zeros(v.shape, dtype=np.float32)
    if not len(rows):
        return out
    if len(rows) > MOST_ROWS:
        rows = np.sort((rng or np.random.default_rng(0)).choice(rows, MOST_ROWS, replace=False))
    z = np.empty(v.shape, dtype=np.float32)  # one channel at a time: a long history fills the memory otherwise
    for c in range(v.shape[1]):
        x = np.asarray(v[:, c], float)
        mean, sd = x[rows].mean(), x[rows].std()
        z[:, c] = np.clip((x - mean) / (sd if sd > 1e-9 * max(abs(mean), 1) else 1.0), -CLIP, CLIP)
    lags = (0, *LAGS) if others_now else LAGS

    def known(i: np.ndarray) -> np.ndarray:
        return np.concatenate([z[i - lag] for lag in lags] + [np.ones((len(i), 1))], axis=1, dtype=float)

    x, n = known(rows), v.shape[1]
    square = x.T @ x
    square[np.diag_indices_from(square)] += RIDGE * len(rows)
    if others_now:  # every channel on all the rest: one inverse holds all these regressions
        inverse, own = np.linalg.inv(square), np.arange(n)
        weights = -inverse[:, :n] / inverse[own, own]
        weights[own, own] = 0.0
    else:
        weights = np.linalg.solve(square, x.T @ z[rows])
    for s in range(max(LAGS), len(v), MOST_ROWS):
        i = np.arange(s, min(len(v), s + MOST_ROWS))
        out[i] = z[i] - known(i) @ weights
    return out


def scores(v: np.ndarray, a: int, b: int, avoid: np.ndarray, starts: np.ndarray | None = None,
           others_now: bool = True) -> np.ndarray:
    """The score per channel of what is left over in the samples a to b. ``avoid``: samples that are not normal. ``starts``: where
    recordings begin in ``v``, when it is put together from several."""
    normal = ~avoid[:b]
    normal[a:] = False
    for s in (0, *(starts if starts is not None else ())):
        normal[s:s + max(LAGS)] = False
    rest = left_over(v[:b], normal, others_now)
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        return np.array(list(pool.map(lambda c: plant_score(rest[:, c], a, b, avoid[:b]), range(v.shape[1]))))


def order(rest: np.ndarray, alone: np.ndarray) -> np.ndarray:
    """The scores to put channels in order by: ``rest`` (what the others do not explain), but ``alone`` where no channel stands out
    by itself. Small differences between ordinary channels are then left as they are."""
    return rest if len(alone) and alone.max() >= STANDS_OUT else alone
