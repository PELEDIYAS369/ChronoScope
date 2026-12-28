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

from src.chronoscope.spacecraft.short_faults import plant_score, rarity

LAGS = (1, 5, 30)  # samples; chosen on HAI 22.04, CATS and a distillation plant (all used before) and the practice days of EXP-059
RIDGE = 1e-3
CLIP = 20.0  # standard deviations
MOST_ROWS = 40_000
LEVEL_RIDGE = 1e-2
MEASURED_TWICE = 0.9  # EXP-062: a channel's level is judged only where the others explain this share of it
SECOND_LOOK = float(np.log10(2))  # EXP-062: two scores are looked at, so the added one has to be twice as rare
THIRD_LOOK = float(np.log10(3))  # EXP-063: with this score three are looked at
SHORTEST_RUN = 3  # samples
CALM = 100  # EXP-064: samples before the event that say how much a channel moves at the moment
CALM_LEAST = 0.05  # of its usual step; a channel at rest does not make every step look large
CALM_KNOWN = 30  # samples of CALM that must be there
CALM_WEIGHT = 0.25  # of the smaller of the two scores
CLOSEST = 3  # EXP-072: channels that a channel is compared with
ORDINARY = 5  # samples just before an event or a stretch that say where a channel was
FEWEST_STRETCHES = 1000  # EXP-072: with fewer earlier stretches the added scores hardly tell channels apart
MOST_STRETCHES = 60_000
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


def level(rest: np.ndarray, a: int, b: int, avoid: np.ndarray) -> float:
    """How unusual is the largest mean over half the event, compared with every earlier stretch as long as the event?"""
    n, w = b - a, max(1, (b - a) // 2)
    blocks = a // n
    if not blocks:
        return 0.0
    first = a - blocks * n
    total = np.concatenate([[0.0], np.cumsum(rest[first:b], dtype=float)])
    size = np.abs(total[w:] - total[:-w]) / w  # size[i]: the mean of the w samples from first + i
    top = np.lib.stride_tricks.sliding_window_view(size, n - w + 1)[::n].max(axis=1)  # only means that lie inside one stretch
    return rarity(float(top[blocks]), top[:blocks][~avoid[first:a].reshape(blocks, n).any(axis=1)])


def levels(v: np.ndarray, a: int, b: int, avoid: np.ndarray, starts: np.ndarray | None = None) -> np.ndarray:
    """EXP-062: the score per channel of a steady difference to what the other channels show at the same moment. ``scores`` also knows
    the channel's own past, so a wrong but steady value is new to it for one sample only, and a slow drift never is.

    0 where the others do not measure nearly the same (MEASURED_TWICE) and where the difference does not stand out."""
    out = np.zeros(v.shape[1])
    normal = ~avoid[:b]
    normal[a:] = False
    for s in (0, *(starts if starts is not None else ())):
        normal[s:s + max(LAGS)] = False
    rows = np.flatnonzero(normal)
    if not len(rows) or v.shape[1] < 2:
        return out
    if len(rows) > MOST_ROWS:
        rows = np.sort(np.random.default_rng(0).choice(rows, MOST_ROWS, replace=False))
    z = np.empty((b, v.shape[1] + 1), dtype=np.float32)
    z[:, -1] = 1.0
    for c in range(v.shape[1]):
        x = np.asarray(v[:b, c], float)
        middle, sd = np.median(x[rows]), x[rows].std()
        least = 1e-9 * max(abs(middle), 1)
        spread = 1.4826 * np.median(np.abs(x[rows] - middle))  # a storm or a rare switch in the past does not hide a small shift
        z[:, c] = np.clip((x - middle) / (spread if spread > least else sd if sd > least else 1.0), -CLIP, CLIP)
    x = z[rows].astype(float)
    square = x.T @ x
    square[np.diag_indices_from(square)] += LEVEL_RIDGE * len(rows)
    inverse = np.linalg.inv(square)
    for c in range(v.shape[1]):
        weights = inverse[:, c] / inverse[c, c]  # 1 for the channel itself, minus its regression on the others
        if (x @ weights).var() <= (1 - MEASURED_TWICE) * x[:, c].var():
            s = level(z @ weights.astype(np.float32), a, b, avoid[:b]) - SECOND_LOOK
            out[c] = s if s >= STANDS_OUT else 0.0
    return out


def stillness(v: np.ndarray, a: int, b: int, avoid: np.ndarray) -> np.ndarray:
    """EXP-063: the score per channel of standing still. How rare is the longest run of equal samples in the event, compared with every
    earlier stretch as long as the event? A value that does not change is an ordinary value to every other score.

    0 where the run is shorter than half the event or than SHORTEST_RUN samples, and where it does not stand out: a channel that often
    stands still (a switch, a tank at rest) has many such stretches."""
    n, blocks, out = b - a, a // (b - a), np.zeros(v.shape[1])
    if not blocks:
        return out
    first = a - blocks * n
    normal, begin = ~avoid[first:a].reshape(blocks, n).any(axis=1), np.arange(blocks + 1)[:, None] * n
    at = np.arange(b - first)
    for c in range(v.shape[1]):
        x = v[first:b, c]
        change = np.maximum.accumulate(np.where(np.r_[True, x[1:] != x[:-1]], at, 0)).reshape(blocks + 1, n)
        longest = (at.reshape(blocks + 1, n) - np.maximum(change, begin)).max(axis=1) + 1.0
        if longest[-1] >= max(SHORTEST_RUN, n / 2):
            s = rarity(float(longest[-1]), longest[:-1][normal]) - THIRD_LOOK
            out[c] = s if s >= STANDS_OUT else 0.0
    return out


def out_of_calm(v: np.ndarray, a: int, b: int, avoid: np.ndarray) -> np.ndarray:
    """EXP-064 (not shown to be better, not in use): the score per channel of moving away from its last value before the event, counted in its usual step of the CALM samples
    before, compared with every earlier stretch as long as the event. A channel that had wild days in the past hides a jump that comes
    out of a calm spell from ``plant_score``."""
    n, blocks, out = b - a, a // (b - a), np.zeros(v.shape[1])
    if not blocks:
        return out
    first = a - blocks * n
    starts = first + n * np.arange(blocks + 1)
    before = np.maximum(starts - CALM, 0)
    if a - before[-1] < CALM_KNOWN or avoid[before[-1]:a].mean() > 0.5:  # after a gap a channel only seems to have been calm
        return out
    normal = ~avoid[first:a].reshape(blocks, n).any(axis=1) & (starts[:-1] >= min(CALM, a // 4))
    for c in range(v.shape[1]):
        x = np.asarray(v[:b, c], float)
        total = np.r_[0.0, np.cumsum(np.abs(np.diff(x, prepend=x[0])))]
        usual = (total[starts] - total[before]) / np.maximum(starts - before, 1)
        away = np.abs(x[first:].reshape(blocks + 1, n) - x[np.maximum(starts - 1, 0)][:, None]).max(axis=1) / np.maximum(usual, max(CALM_LEAST * total[a] / a, 1e-12))
        out[c] = rarity(float(away[-1]), away[:-1][normal])
    return out


def with_calm(shipped: np.ndarray, calm: np.ndarray) -> np.ndarray:
    """What the order goes by: mostly the larger of the two scores, and a little of the smaller, so that one score alone counts less than both."""
    return (1 - CALM_WEIGHT) * np.maximum(shipped, calm) + CALM_WEIGHT * np.minimum(shipped, calm)


def stretches(a: int, b: int, avoid: np.ndarray) -> np.ndarray:
    """Where the earlier stretches as long as the event begin, back to back and the latest first: those with ORDINARY normal samples before them."""
    n = b - a
    s = a - n * np.arange(1, a // n + 1)
    s = s[s >= max(LAGS)]
    bad = np.r_[0, np.cumsum(avoid[:a])]
    return s[bad[s + n] == bad[s - ORDINARY]][:MOST_STRETCHES]


def _rarities(size: np.ndarray) -> np.ndarray:
    """The first row is the event, the others are earlier stretches."""
    return np.array([rarity(float(x[0]), x[1:]) for x in size.T.astype(float)])


def off_closest(v: np.ndarray, a: int, b: int, avoid: np.ndarray, begin: np.ndarray) -> np.ndarray:
    """EXP-072: the score per channel of a move of its difference to the CLOSEST channels that it usually goes along with most: how far the
    difference spreads, or gets from its mean just before. ``begin``: the ``stretches`` to compare with."""
    normal = np.flatnonzero(~avoid[:a])
    if len(normal) > MOST_ROWS:
        normal = np.sort(np.random.default_rng(0).choice(normal, MOST_ROWS, replace=False))
    z = np.array(v[:b], float)  # changed in place: with many samples every copy counts
    middle, sd = np.median(z[normal], axis=0), z[normal].std(axis=0)
    z -= middle
    z /= np.where(sd > 1e-9 * np.maximum(np.abs(middle), 1), sd, 1.0)
    np.clip(z, -CLIP, CLIP, out=z)
    known = z[normal] - z[normal].mean(axis=0)
    square = known.T @ known / len(normal)
    size = np.sqrt(np.diag(square))
    alike = np.abs(square / np.maximum(np.outer(size, size), 1e-12))
    np.fill_diagonal(alike, -1.0)
    square[np.diag_indices_from(square)] += RIDGE
    s = np.r_[a, begin]
    rest, before = np.empty_like(z), np.empty((len(s), v.shape[1]))
    for c in range(v.shape[1]):
        k = np.argsort(-alike[c], kind="stable")[:min(CLOSEST, v.shape[1] - 1)]
        rest[:, c] = z[:, c] - z[:, k] @ np.linalg.solve(square[np.ix_(k, k)], square[k, c])
        total = np.r_[0.0, np.cumsum(rest[:, c])]
        before[:, c] = (total[s] - total[s - ORDINARY]) / ORDINARY
    del z
    top, low = rest[s], rest[s]
    away = np.abs(top - before)
    for i in range(1, b - a):
        now = rest[s + i]
        top, low, away = np.maximum(top, now), np.minimum(low, now), np.maximum(away, np.abs(now - before))
    return np.maximum(_rarities(top - low), _rarities(away))


def repeats(v: np.ndarray, a: int, b: int, begin: np.ndarray) -> np.ndarray:
    """EXP-072: the score per channel of sending the same value again and again, from the second time on. 0 where that lasts for less than half the event.
    Unlike ``stillness`` it is meant to be added to other scores, so a small one is kept."""
    same = np.concatenate([np.zeros((1, v.shape[1]), dtype=bool), v[1:b] == v[:b - 1]])
    s = np.r_[a, begin]
    longest = now = np.zeros((len(s), v.shape[1]), dtype=np.int32)
    for i in range(1, b - a):
        now = (now + 1) * same[s + i]
        longest = np.maximum(longest, now)
    return np.where(longest[0] >= max(1, (b - a) / 2 - 1), _rarities(longest), 0.0)
