"""
Alerts for a channel that keeps sending the same value: ``channels.unchanged`` in the mapping file, a time per channel.

The time is the team's own limit, like ``channels.limits``. ChronoScope does not choose it: a rule that did was tested on a
second spacecraft and did not pass (EXP-043). ``pilot rehearse`` shows which times would have stayed quiet on a team's history.

A gap longer than the limit starts the count again, since nobody knows what the channel did in it. Each stretch of equal
values is told once, when it passes the limit.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TRY = tuple(pd.Timedelta(x) for x in ("10min", "30min", "1h", "2h", "6h", "12h", "1D", "2D", "7D"))  # for ``quiet``


def crossings(s: pd.Series, limit: pd.Timedelta) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """(when a stretch of equal values passed the limit, when it began), for each such stretch of a sorted series."""
    if s.empty:
        return []
    t, v = s.index.as_unit("ns").asi8, s.to_numpy()
    first = np.flatnonzero(np.r_[True, (v[1:] != v[:-1]) | (np.diff(t) > limit.value)])
    last = np.r_[first[1:], len(t)] - 1
    out = []
    for a, b in zip(first[t[last] - t[first] > limit.value], last[t[last] - t[first] > limit.value]):
        at = a + int(np.searchsorted(t[a:b + 1], t[a] + limit.value, "right"))
        out.append((s.index[at], s.index[a]))
    return out


def step(s: pd.Series) -> pd.Timedelta:
    """The usual time between two samples."""
    return pd.Timedelta(int(np.median(np.diff(s.index.as_unit("ns").asi8)))) if len(s) > 1 else pd.Timedelta(0)


def quiet(s: pd.Series, known: list[tuple[pd.Timestamp, pd.Timestamp]]) -> pd.Timedelta | None:
    """The shortest time of ``TRY`` that would never have alerted outside the known events; None if none.
    Times under three usual steps are left out: they say nothing."""
    least = 3 * step(s)
    for limit in TRY:
        if limit >= least and all(any(began <= b and at >= a for a, b in known) for at, began in crossings(s, limit)):
            return limit
    return None


def words(d: pd.Timedelta) -> str:
    """'2 hours', '30 minutes', '1.5 days'."""
    for name in ("day", "hour", "minute"):
        n = d / pd.Timedelta(1, name)
        if n >= 1:
            return f"{n:.3g} {name}{'' if n == 1 else 's'}"
    return f"{d.total_seconds():.3g} seconds"


def check(store, c: str, new: pd.Series, prefix: str) -> str | None:
    """The alert line when samples of this round took a stretch of equal values past the channel's limit."""
    limit = pd.Timedelta(store.meta["unchanged"][c])
    # A stretch that had passed the limit before this round shows as such: it has samples in each of the limits before.
    _, s = store.load(c, start=new.index[0] - 3 * limit, end=new.index[-1])
    for at, began in crossings(s.dropna(), limit):
        if at in new.index:
            v = new.loc[at]
            return (f"{prefix} {at:%Y-%m-%d %H:%M:%S} UTC {c}: the same value ({v if isinstance(v, str) else f'{v:.6g}'}) since "
                    f"{began:%Y-%m-%d %H:%M:%S}, longer than your limit of {words(limit)}")
    return None
