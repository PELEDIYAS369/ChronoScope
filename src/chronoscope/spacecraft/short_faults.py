"""
EXP-033's rule R: how unusual was one channel inside a short fault, at the data's own sampling?

Two errors from past samples only, as in the live alerts of EXP-032: jump (distance from the mean of the JUMP samples
before) and envelope (distance outside the min..max of the ENVELOPE samples before). The largest of each inside the
fault is compared with the largest in every back-to-back stretch of the same length in the channel's past. The score is
the larger of the two rarities. EXP-012's method does this on 5-minute bins, too coarse for faults lasting minutes.
"""

from __future__ import annotations

import numpy as np

from src.chronoscope.spacecraft.nasa_smap import (
    ENVELOPE,
    JUMP,
    envelope_error,
    jump_error,
)

MAX_PAST = 1_000_000
STILL = 1.0  # EXP-055 (failed, not in use): a channel that never moved before counts as at most ten times beyond its past


def rarity(x: float, past: np.ndarray, least: float = 0.0) -> float:
    """-log10 of the share of ``past`` at least as large as x, plus log10 of the excess over its largest value.

    The excess is counted from ``least`` where the largest value is smaller than that.
    """
    if x < 0 or not len(past):
        return 0.0
    k, top = int((past >= x).sum()), max(float(past.max()), least)
    return float(-np.log10((1 + k) / (1 + len(past))) + (np.log10(max(1.0, x / max(top, 1e-9))) if k == 0 else 0.0))


def score(v: np.ndarray, a: int, b: int) -> float:
    """The channel's score for the fault v[a:b] (b excluded), against at most MAX_PAST samples before it."""
    lo, n = max(0, a - MAX_PAST), b - a
    v, a = np.asarray(v[lo:b], float), a - lo
    best, blocks = 0.0, a // n
    for e in (jump_error(v, JUMP), envelope_error(v, ENVELOPE)):
        past = e[a - blocks * n:a].reshape(blocks, n).max(axis=1) if blocks else e[:0]
        best = max(best, rarity(float(e[a:].max()), past[past >= 0]))  # -1: too few samples before it
    return best


def plant_score(v: np.ndarray, a: int, b: int, known: np.ndarray | None = None, by_range: bool = True,
                still: float | None = None) -> float:
    """EXP-041's score: ``score``'s two sizes and how far the channel moved (highest minus lowest value) in the fault.

    ``known`` marks samples of known faults: past stretches that touch one are left out.
    ``by_range`` (EXP-054): how far outside its envelope a channel went counts in widths of its past range. Without it (as
    in EXP-041 to EXP-053), a channel that never left its envelope before gets a score that depends on its unit.
    ``still`` (tried in EXP-055 and EXP-056, both failed, not in use): a channel that never moved at all before has no size to compare a move with, so its
    excess is held at this. Without it, the size in the channel's own unit decides.
    """
    lo, n = max(0, a - MAX_PAST), b - a
    v, a = np.asarray(v[lo:b], float), a - lo
    blocks = a // n
    if not blocks:
        return 0.0
    first = a - blocks * n
    ok = np.ones(blocks, bool) if known is None else ~known[lo + first:lo + a].reshape(blocks, n).any(axis=1)
    past = v[first:a].reshape(blocks, n)[ok]
    best = rarity(float(np.ptp(v[a:])), np.ptp(past, axis=1))
    width = float(np.ptp(past)) if by_range and past.size else 0.0
    for e, least in ((jump_error(v, JUMP), 0.0), (envelope_error(v, ENVELOPE), width)):
        top = e[first:a].reshape(blocks, n)[ok].max(axis=1)
        best = max(best, rarity(float(e[a:].max()), top[top >= 0], least))
    if still is not None and past.size and np.ptp(past) == 0:
        best = min(best, float(np.log10(1 + len(past))) + still)
    return best
