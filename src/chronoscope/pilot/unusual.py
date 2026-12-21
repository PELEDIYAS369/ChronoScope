"""
Unusual-change alerts for live mode (``channels.unusual: true`` in the mapping file). Off by default.

The rule tested in EXP-032: per numeric channel, each new sample gets two errors from the samples before it,
  jump      distance from the mean of the JUMP samples before it,
  envelope  how far it lies outside the min..max of the ENVELOPE samples before it (0 inside),
and each error a rarity, -log10 of how often an error that large occurred in the channel's past (plus log10 of the
excess over the largest past one). An alert is raised at rarity T or more. Settings were frozen on NASA's SMAP and
MSL data and passed once on the CATS simulated system (EXP-032: 153 of 200 faults, 58 false alerts, against 101 and
169 for a frozen threshold). They failed in other forms on real ESA and NASA data (EXP-015, EXP-025, EXP-031), and
have not been tested on a team's own telemetry, so these alerts stay marked unvalidated.

The past is the channel's last MAX_REF samples within the baseline, before the new samples. Left out of it: known
events, and GUARD samples either side of the rule's own earlier alerts. Without that, faults become "normal" and
later ones are missed: on CATS the rule then finds 51 faults instead of 153. If more than MAX_LEFT_OUT of the past would
go because of the rule's own alerts, the channel has changed for good and nothing of theirs is left out. Only the TOP
largest past errors are kept (a rarity of 6 needs only the top millionth), with the alert times, in
``unusual/<channel id>.npz``, rebuilt once a day of data time.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.nasa_smap import envelope_error, jump_error

T = 6.0
JUMP = 10
ENVELOPE = 250
MAX_REF = 1_000_000
TOP = 10_000
GUARD = 1_000  # samples left out of the past on each side of an alert (4 x ENVELOPE)
MAX_LEFT_OUT = 0.25
MIN_REF = 1_000  # samples before the rule says anything
REBUILD = pd.Timedelta(days=1)
FOLDER = "unusual"


def rarity(x: np.ndarray, top: np.ndarray, n: int) -> np.ndarray:
    """-log10 tail probability of x among n past errors, of which ``top`` (sorted) are the largest."""
    x = np.asarray(x, float)
    k = len(top) - np.searchsorted(top, x, "left")  # past errors at least as large, up to len(top)
    p = -np.log10((1 + k) / (1 + n))
    z = k == 0
    p[z] += np.log10(np.maximum(1.0, x[z] / max(top[-1], 1e-9)))  # as in detect.rarities
    p[x < 0] = 0.0  # not enough samples before it
    return p


def _errors(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return jump_error(v, JUMP), envelope_error(v, ENVELOPE)


def _near(times: np.ndarray, spans: np.ndarray) -> np.ndarray:
    """Which of the sorted ``times`` lie inside any of the (k, 2) inclusive ``spans``."""
    d = np.zeros(len(times) + 1, int)
    np.add.at(d, np.searchsorted(times, spans[:, 0], "left"), 1)
    np.add.at(d, np.searchsorted(times, spans[:, 1], "right"), -1)
    return np.cumsum(d)[:-1] > 0


class Reference:
    """A channel's past, summed up; ``alerts`` holds the first and last time of each run of its own alerts."""

    def __init__(self, until: int, spacing: float, n: tuple[int, int], top: tuple[np.ndarray, np.ndarray],
                 alerts: np.ndarray) -> None:
        self.until, self.spacing, self.n, self.top, self.alerts = until, spacing, n, top, alerts

    @classmethod
    def build(cls, values: pd.Series, until: pd.Timestamp, alerts: np.ndarray, known: np.ndarray) -> "Reference | None":
        v = values.dropna().iloc[-MAX_REF:]
        if len(v) < MIN_REF:
            return None
        t = v.index.as_unit("ns").asi8
        spacing = float(np.median(np.diff(t)))
        keep = ~_near(t, known)
        own = _near(t, alerts + np.array([-1, 1]) * int(GUARD * spacing))
        if own.mean() <= MAX_LEFT_OUT:
            keep &= ~own
        errs = [e[keep & (e >= 0)] for e in _errors(v.to_numpy(float))]
        if min(map(len, errs)) < MIN_REF - ENVELOPE:
            return None
        top = tuple(np.sort(np.partition(e, max(0, len(e) - TOP))[-TOP:]) for e in errs)
        return cls(until.value, spacing, (len(errs[0]), len(errs[1])), top, alerts)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")
        np.savez(tmp, until=self.until, spacing=self.spacing, n=np.array(self.n), top_jump=self.top[0],
                 top_envelope=self.top[1], alerts=self.alerts)
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Reference | None":
        try:
            with np.load(path) as z:
                return cls(int(z["until"]), float(z["spacing"]), tuple(int(x) for x in z["n"]),
                           (z["top_jump"], z["top_envelope"]), z["alerts"].reshape(-1, 2))
        except Exception:  # missing or unreadable: build it again
            return None


def _path(store, c: str) -> Path:
    return store.root / FOLDER / f"{store.meta['channels'][c]}.npz"


def reference(store, c: str, first: pd.Timestamp, baseline_days: float) -> Reference | None:
    """The channel's reference for samples from ``first`` on: cached if built from data before it, within a day."""
    ref = Reference.load(_path(store, c))
    if ref is not None and ref.until < first.value and first.value - ref.until <= REBUILD.value:
        return ref
    alerts = ref.alerts if ref is not None else np.zeros((0, 2), np.int64)
    known = np.array([[pd.Timestamp(a).value, pd.Timestamp(b).value] for a, b in store.meta.get("known_events") or []],
                     np.int64).reshape(-1, 2)
    start, end = first - pd.Timedelta(days=baseline_days), first - pd.Timedelta(1)
    _, past = store.load(c, start=start, end=end)
    ref = Reference.build(pd.to_numeric(past, errors="coerce"), end, alerts[alerts[:, 1] >= start.value], known)
    if ref is not None:
        ref.save(_path(store, c))
    return ref


def score(store, c: str, new: pd.Series, baseline_days: float):
    """
    (reference, errors, rarities) of the new samples, errors and rarities as (jump, envelope); None without enough past.
    Samples at rarity T or more are remembered, to be left out of later references.
    """
    first = new.index[0]
    ref = reference(store, c, first, baseline_days)
    if ref is None:
        return None
    look = pd.Timedelta(int(ref.spacing * (ENVELOPE + 10)) + 1)
    _, ctx = store.load(c, start=first - look, end=first - pd.Timedelta(1))
    ctx = pd.to_numeric(ctx, errors="coerce").dropna()
    both = pd.concat([ctx.iloc[-(ENVELOPE + 1):], new])
    errs = [e[len(both) - len(new):] for e in _errors(both.to_numpy(float))]
    rare = [rarity(e, top, n) for e, top, n in zip(errs, ref.top, ref.n)]
    hit = np.maximum(*rare) >= T
    if hit.any():
        t = new.index.as_unit("ns").asi8
        edge = np.flatnonzero(np.diff(np.r_[0, hit.astype(int), 0]))
        ref.alerts = np.unique(np.concatenate([ref.alerts, np.c_[t[edge[::2]], t[edge[1::2] - 1]]]), axis=0)
        ref.save(_path(store, c))
    return ref, errs, rare


def check(store, c: str, new: pd.Series, baseline_days: float, prefix: str) -> str | None:
    """The alert line for the first new sample at rarity T or more; None if none."""
    new = pd.to_numeric(new, errors="coerce").dropna()
    if new.empty or (found := score(store, c, new, baseline_days)) is None:
        return None
    ref, errs, rare = found
    hit = np.flatnonzero(np.maximum(*rare) >= T)
    if not len(hit):
        return None
    i = int(hit[0])
    k = 0 if rare[0][i] >= rare[1][i] else 1
    err, top = errs[k][i], ref.top[k]
    what = (f"jumped by {err:.4g} from its last {JUMP} samples" if k == 0
            else f"went {err:.4g} beyond its range over the last {ENVELOPE} samples")
    than = (f"larger than for any of its {ref.n[k]:,} past samples" if err > top[-1]
            else "rarer than 1 in a million of its past samples")
    return f"{prefix} {new.index[i]:%Y-%m-%d %H:%M:%S} UTC {c}: unusual change, {new.iloc[i]:.4g} {what} ({than})"
