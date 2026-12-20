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

The past is the channel's last MAX_REF samples within the baseline, before the new samples. Only its TOP largest
errors are kept (a rarity of 6 needs only the top millionth), in ``unusual/<channel id>.npz``, rebuilt once a day
of data time.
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
MIN_REF = 1_000  # samples before the rule says anything
REBUILD = pd.Timedelta(days=1)
FOLDER = "unusual"


def rarity(x: np.ndarray, top: np.ndarray, n: int) -> np.ndarray:
    """-log10 tail probability of x among n past errors, of which ``top`` (sorted) are the largest."""
    x = np.asarray(x, float)
    k = len(top) - np.searchsorted(top, x, "left")  # past errors at least as large, up to len(top)
    p = -np.log10((1 + k) / (1 + n))
    z = k == 0
    p[z] += np.log10(np.maximum(1.0, x[z] / max(top[-1], 1e-12))) if len(top) else 0.0
    p[x < 0] = 0.0  # not enough samples before it
    return p


def _errors(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return jump_error(v, JUMP), envelope_error(v, ENVELOPE)


class Reference:
    def __init__(self, until: int, spacing: float, n: tuple[int, int], top: tuple[np.ndarray, np.ndarray]) -> None:
        self.until, self.spacing, self.n, self.top = until, spacing, n, top

    @classmethod
    def build(cls, values: pd.Series, until: pd.Timestamp) -> "Reference | None":
        v = values.dropna()
        v = v.iloc[-MAX_REF:]
        if len(v) < MIN_REF:
            return None
        errs = [e[e >= 0] for e in _errors(v.to_numpy(float))]
        spacing = float(np.median(np.diff(v.index.asi8))) if len(v) > 1 else 0.0
        return cls(until.value, spacing, (len(errs[0]), len(errs[1])), tuple(np.sort(e)[-TOP:] for e in errs))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")
        np.savez(tmp, until=self.until, spacing=self.spacing, n=np.array(self.n), top_jump=self.top[0],
                 top_envelope=self.top[1])
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Reference | None":
        try:
            with np.load(path) as z:
                return cls(int(z["until"]), float(z["spacing"]), tuple(int(x) for x in z["n"]),
                           (z["top_jump"], z["top_envelope"]))
        except Exception:  # missing or unreadable: build it again
            return None


def reference(store, c: str, first: pd.Timestamp, baseline_days: float) -> Reference | None:
    """The channel's reference for samples from ``first`` on: cached if built from data before it, within a day."""
    path = store.root / FOLDER / f"{store.meta['channels'][c]}.npz"
    ref = Reference.load(path)
    if ref is not None and ref.until < first.value and first.value - ref.until <= REBUILD.value:
        return ref
    end = first - pd.Timedelta(1)
    _, past = store.load(c, start=first - pd.Timedelta(days=baseline_days), end=end)
    ref = Reference.build(pd.to_numeric(past, errors="coerce"), end)
    if ref is not None:
        ref.save(path)
    return ref


def check(store, c: str, new: pd.Series, baseline_days: float, prefix: str) -> str | None:
    """The alert line for the first new sample at rarity T or more; None if none."""
    new = pd.to_numeric(new, errors="coerce").dropna()
    if new.empty:
        return None
    first = new.index[0]
    ref = reference(store, c, first, baseline_days)
    if ref is None:
        return None
    look = pd.Timedelta(int(ref.spacing * (ENVELOPE + 10)) + 1)
    _, ctx = store.load(c, start=first - look, end=first - pd.Timedelta(1))
    ctx = pd.to_numeric(ctx, errors="coerce").dropna()
    both = pd.concat([ctx.iloc[-(ENVELOPE + 1):], new])
    jump, env = (e[len(both) - len(new):] for e in _errors(both.to_numpy(float)))
    rj, re = rarity(jump, ref.top[0], ref.n[0]), rarity(env, ref.top[1], ref.n[1])
    hit = np.flatnonzero(np.maximum(rj, re) >= T)
    if not len(hit):
        return None
    i = int(hit[0])
    is_jump = rj[i] >= re[i]
    err, n = (jump[i], ref.n[0]) if is_jump else (env[i], ref.n[1])
    top = ref.top[0] if is_jump else ref.top[1]
    what = (f"jumped by {err:.4g} from its last {JUMP} samples" if is_jump
            else f"went {err:.4g} beyond its range over the last {ENVELOPE} samples")
    rare = (f"larger than for any of its {n:,} past samples" if len(top) and err > top[-1]
            else "rarer than 1 in a million of its past samples")
    return f"{prefix} {new.index[i]:%Y-%m-%d %H:%M:%S} UTC {c}: unusual change, {new.iloc[i]:.4g} {what} ({rare})"
