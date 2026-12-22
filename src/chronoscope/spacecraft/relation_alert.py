"""
A live alert for a system of channels (EXP-035's rule R): a channel leaves its past range, or the channels stop moving
together the way they did.

Two views, and either one alerts. Level: ``range_alert`` with a margin of LEVEL. Relation: every channel is predicted
from the others at the same moment, with weights fitted on the first half of the past; ``range_alert`` watches what the
prediction leaves over, averaged over SMOOTH samples, against its range in the second half of the past.

All channels must be sampled together. A fault that moves every channel the way normal operation does stays invisible.
"""

from __future__ import annotations

import numpy as np

from src.chronoscope.spacecraft.range_alert import alerts

LEVEL = 0.1
RELATION = 0.2
SMOOTH = 50
RIDGE = 0.1
CUT = 20.0


def leftover(past: np.ndarray, new: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What each channel shows beyond its prediction from the others, in SDs, for ``past`` and ``new``."""
    mean, sd = past.mean(0), past.std(0)
    sd = np.where(sd > 0, sd, 1.0)
    a, b = (np.clip((x - mean) / sd, -CUT, CUT) for x in (past, new))
    fit = a[: len(a) // 2]
    inverse = np.linalg.inv(fit.T @ fit / len(fit) + RIDGE * np.eye(a.shape[1]))
    weights = -inverse / np.diag(inverse)  # column c: how the others predict channel c
    np.fill_diagonal(weights, 0.0)
    return a - a @ weights, b - b @ weights


def system_alerts(past: np.ndarray, new: np.ndarray) -> np.ndarray:
    """Which samples of ``new`` alert, given ``past`` before them (both samples x channels)."""
    past, new = np.asarray(past, float), np.asarray(new, float)
    out = np.zeros(len(new), bool)
    for c in range(new.shape[1]):
        out |= alerts(past[:, c], new[:, c], beyond=LEVEL)
    if new.shape[1] > 1:
        a, b = leftover(past, new)
        for c in np.flatnonzero(np.ptp(past, axis=0) > 0):  # the level view covers a channel that never moved
            out |= alerts(a[:, c], b[:, c], smooth=SMOOTH, beyond=RELATION, since=len(past) // 2)
    return out
