"""
EXP-024: a "heads-up" feed. Live alerts that try to catch what a tuned limit alarm misses, within an alert budget.

Three changes to EXP-015's detector (``detect.py``):

1. Rolling reference. Each calendar month, each channel's reference is rebuilt from its own previous R months.
   Bins near the channel's own very rare values (rarity >= CLEAN, +/- 2 h) are left out, so a fault does not
   become "normal". No labels are used, not even past ones: it runs the same way on an archive with no labels.
   The first WARMUP_MONTHS give no alerts.
2. Shape score. Every 15 minutes, the last S bins of the channel are summarised by EXP-018's shape features,
   turned into normal scores against a sample of reference windows, and scored by the mean distance to the 5
   nearest. Its rarity is read off the same distance for other reference windows, with an exponential
   tail fitted above their 99th percentile.
3. Agreement rule and budget. A channel's rarity is the largest of its jump, envelope and shape rarities; alerts
   use EXP-015's rule (3 channels >= T3, 2 >= T2 or 1 >= T1), merged when at most 1 h apart. Thresholds are set on
   development data to stay within an alert budget.

Baseline B1r: GlobalSTD on the same rolling reference (mean and SD of reference bin means; bins near the channel's
own z >= 5 left out), alert when any channel's bin leaves mean +/- k SD.

Status channels (words, not numbers) become one 0/1 series per state, as in EXP-016; the channel's value is the
largest over its states.

Every step uses past data only. Labels are used for scoring only.

CLI:
    python -m src.chronoscope.spacecraft.headsup cache --root <ESA-MissionN> --until 2007-01-01 --out <dir>
    python -m src.chronoscope.spacecraft.headsup tune --mission <dir> [--mission <dir> ...] --json tune.json
    python -m src.chronoscope.spacecraft.headsup test --root <ESA-Mission3> --cache <dir> --json test.json
The test refuses to run if its output file exists (run once).
"""

from __future__ import annotations

import argparse
import itertools
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d
from scipy.stats import norm

from src.chronoscope.spacecraft.detect import Truth, corrected_f, intervals, push_top, rarities
from src.chronoscope.spacecraft.esa_adb import ESAMission
from src.chronoscope.spacecraft.root_channel import BIN, ChannelErrors, bin_series

WARMUP_MONTHS = 6
CLEAN = 4.0  # rarity at which a bin is kept out of later references
Z_CLEAN = 5.0  # the same for B1r, in SDs
GUARD = 24  # bins (2 h) around such a bin
STEP = 3  # shape score every 3 bins (15 min), held until the next
K = 5
N_BASIS = 1000  # reference windows the distances are measured to
N_NULL = 10_000  # other reference windows that give the distance's tail probability
MERGE = 12  # bins, 1 h
REFS = (6, 12)  # months of rolling reference tried
Z_REFS = (6, 12, "all")  # B1r's references: rolling, or everything since the start
SHAPES = (12, 24, 72)  # window lengths tried, in bins (1 h, 2 h, 6 h)
BUDGET_DEV = 2.0  # false alerts a month allowed while tuning
BUDGET_TEST = 4.35  # one a week
MIN_TNR = 0.999  # and alerts may cover at most 0.1% of unlabelled time (about 45 min a month)
SEED = 24


# --------------------------------------------------------------------------- #
# Time
# --------------------------------------------------------------------------- #


def month_starts(t0: pd.Timestamp, n: int) -> np.ndarray:
    """First bin of each calendar month from t0's month, with n appended."""
    end = t0 + BIN * n
    edges = pd.date_range(t0.to_period("M").to_timestamp(), end, freq="MS")
    lo = np.clip(((edges - t0) // BIN).to_numpy(), 0, n)
    return np.unique(np.r_[0, lo[lo > 0], n])


def dilate(flag: np.ndarray, guard: int = GUARD) -> np.ndarray:
    return maximum_filter1d(flag.astype(np.uint8), 2 * guard + 1) > 0 if flag.any() else flag


# --------------------------------------------------------------------------- #
# Rolling rarities
# --------------------------------------------------------------------------- #


def rolling_rarity(err: np.ndarray, lo: np.ndarray, ref_months: int, warm: int = WARMUP_MONTHS) -> np.ndarray:
    """Rarity of each bin's error against the channel's previous ``ref_months`` (err < 0: undefined, rarity 0)."""
    out = np.zeros(len(err), np.float32)
    keep = err >= 0
    for m in range(warm, len(lo) - 1):
        a, b, c = lo[max(0, m - ref_months)], lo[m], lo[m + 1]
        ref = np.sort(err[a:b][keep[a:b]])
        if len(ref) < 100:
            continue
        r = rarities(err[b:c].astype(float), ref)
        out[b:c] = r
        bad = dilate(r >= CLEAN)
        keep[b:c] &= ~bad
    return out


FEATURE_NAMES = ("mean", "sd", "min", "max", "range", "jump", "roughness", "curvature", "skew", "tails", "trend")


def window_features(mean: np.ndarray, s: int) -> np.ndarray:
    """EXP-018's eleven shape features of the last ``s`` bin means, at every bin (n, 11); NaN if under half filled."""
    x = pd.Series(mean)
    r = x.rolling(s, min_periods=s // 2)
    d = x.diff()
    d2 = d.diff()
    q = max(1, s // 10)
    f = np.column_stack([
        r.mean(), r.std(ddof=0), r.min(), r.max(), r.max() - r.min(),
        d.abs().rolling(s - 1, min_periods=1).max(), d.abs().rolling(s - 1, min_periods=1).mean(),
        d2.rolling(s - 2, min_periods=2).std(ddof=0), r.skew(), r.kurt(),
        x.rolling(q, min_periods=1).mean() - x.shift(s - q).rolling(q, min_periods=1).mean(),
    ])
    f[~np.isfinite(f).all(axis=1)] = np.nan
    f[r.count().to_numpy() < s // 2] = np.nan
    return f.astype(np.float32)


class _Normal:
    """EXP-018's normal scores of mid-ranks against a basis; beyond it they grow with the log of the excess."""

    def __init__(self, basis: np.ndarray) -> None:
        self.sorted = np.sort(basis, axis=0)
        span = np.quantile(basis, 0.95, axis=0) - np.quantile(basis, 0.05, axis=0)
        self.scale = np.maximum(span, 1e-9 * np.abs(basis).max(0) + 1e-12)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        n, out = len(self.sorted), np.empty(x.shape)
        for j in range(x.shape[1]):
            s, c = self.sorted[:, j], x[:, j]
            mid = (np.searchsorted(s, c, "left") + np.searchsorted(s, c, "right")) / 2
            z = norm.ppf(np.clip(mid, 0.5, n - 0.5) / n)
            out[:, j] = (z + np.log1p(np.maximum(c - s[-1], 0) / self.scale[j])
                         - np.log1p(np.maximum(s[0] - c, 0) / self.scale[j]))
        return out


def tail_rarity(x: np.ndarray, null_sorted: np.ndarray, q: float = 0.99) -> np.ndarray:
    """-log10 tail probability: empirical below the null's q-quantile, an exponential tail fitted above it.

    With 10,000 null windows the empirical value stops near 4; the fitted tail lets a far-out shape reach the
    levels jump and envelope reach with their much larger references."""
    u = null_sorted[int(q * (len(null_sorted) - 1))]
    excess = null_sorted[null_sorted > u] - u
    beta = max(excess.mean() if len(excess) else 0.0, 1e-9)
    emp = rarities(x, null_sorted)
    fit = -np.log10(1 - q) + (x - u) / beta / np.log(10)
    return np.where(x > u, fit, emp)


def knn_distance(x: np.ndarray, basis: np.ndarray, k: int = K, chunk: int = 20_000) -> np.ndarray:
    """Mean Euclidean distance from each row of x to its k nearest rows of basis."""
    out = np.empty(len(x))
    bb = (basis ** 2).sum(1)
    for i in range(0, len(x), chunk):
        xi = x[i:i + chunk]
        d2 = np.maximum((xi ** 2).sum(1)[:, None] + bb[None] - 2 * xi @ basis.T, 0)
        out[i:i + chunk] = np.sqrt(np.partition(d2, k - 1, axis=1)[:, :k]).mean(1)
    return out


def rolling_shape_rarity(feat: np.ndarray, lo: np.ndarray, ref_months: int, seed: int,
                         warm: int = WARMUP_MONTHS) -> np.ndarray:
    """Rarity of each 15-minute window's shape against the channel's previous ``ref_months``."""
    n = len(feat)
    out = np.zeros(n, np.float32)
    at = np.arange(0, n, STEP)
    ok = np.isfinite(feat[at]).all(1)
    keep = ok.copy()
    for m in range(warm, len(lo) - 1):
        a, b, c = (np.searchsorted(at, lo[i]) for i in (max(0, m - ref_months), m, m + 1))
        pool = a + np.flatnonzero(keep[a:b])
        if len(pool) < 2 * N_BASIS:
            continue
        rng = np.random.default_rng([seed, m])
        pick = rng.permutation(pool)
        basis_i, null_i = pick[:N_BASIS], pick[N_BASIS:N_BASIS + N_NULL]
        normal = _Normal(feat[at[basis_i]].astype(float))
        basis = normal(feat[at[basis_i]].astype(float))
        null = np.sort(knn_distance(normal(feat[at[null_i]].astype(float)), basis))
        cur = np.arange(b, c)[ok[b:c]]
        if not len(cur):
            continue
        r = tail_rarity(knn_distance(normal(feat[at[cur]].astype(float)), basis), null).astype(np.float32)
        step_r = np.zeros(c - b, np.float32)
        step_r[cur - b] = r
        bad = dilate(step_r >= CLEAN, GUARD // STEP)
        keep[b:c] &= ~bad
        for j in range(STEP):  # hold each score until the next one
            idx = at[b:c] + j
            idx = idx[idx < n]
            out[idx] = step_r[:len(idx)]
    return out


def rolling_z(bins: np.ndarray, lo: np.ndarray, ref_months: int | None, warm: int = WARMUP_MONTHS) -> np.ndarray:
    """B1r: how many reference SDs each bin's min or max lies from the reference mean (0 where undefined).

    ``ref_months`` None: the reference is everything since the start (ESA's GlobalSTD learns from all past data)."""
    mean, low, high = bins
    out = np.zeros(len(mean), np.float32)
    keep = np.isfinite(mean)
    for m in range(warm, len(lo) - 1):
        a = 0 if ref_months is None else lo[max(0, m - ref_months)]
        b, c = lo[m], lo[m + 1]
        ref = mean[a:b][keep[a:b]]
        if len(ref) < 100:
            continue
        mu, sd = ref.mean(), max(ref.std(), 1e-9)  # SD floored as in EXP-016: any change on a constant channel counts
        z = np.nan_to_num(np.fmax(high[b:c] - mu, mu - low[b:c]) / sd, nan=0.0)
        out[b:c] = z
        keep[b:c] &= ~dilate(z >= Z_CLEAN)
    return out


# --------------------------------------------------------------------------- #
# Per-channel cache
# --------------------------------------------------------------------------- #


def _series(mission: ESAMission, name: str, until: pd.Timestamp | None, status: bool) -> list[pd.Series]:
    if status:
        from src.chronoscope.spacecraft.status_channels import indicators, read_states
        s = read_states(mission, name)
        if until is not None:
            s = s[s.index < until]
        return indicators(s) if len(s) else []
    s = mission.read_channel(name, None, None if until is None else until - pd.Timedelta(milliseconds=1)).dropna()
    return [s[~s.index.duplicated(keep="last")]] if len(s) else []


def channel_components(bins_list: list[np.ndarray], lo: np.ndarray, seed: int) -> dict[str, np.ndarray]:
    """All rolling rarities of one channel (largest over its 0/1 states for a status channel)."""
    out: dict[str, np.ndarray] = {}
    def take(key, v):
        out[key] = np.maximum(out[key], v) if key in out else v
    for bins in bins_list:
        for r in Z_REFS:
            take(f"z_{r}", rolling_z(bins, lo, None if r == "all" else r))
        err = ChannelErrors(bins).series
        f = {s: window_features(bins[0], s) for s in SHAPES}
        for r in REFS:
            take(f"jump_{r}", rolling_rarity(err[0], lo, r))
            take(f"env_{r}", rolling_rarity(err[1], lo, r))
            for s in SHAPES:
                take(f"shape_{r}_{s}", rolling_shape_rarity(f[s], lo, r, seed))
    return out


def _cache_one(job: tuple) -> str:
    root, name, t0, n, until, status, out_dir = job
    path = Path(out_dir) / f"{name}.npz"
    if path.exists():
        return name
    mission = ESAMission(root)
    lo = month_starts(t0, n)
    bins_list = [bin_series(s, t0, n) for s in _series(mission, name, until, status)]
    comp = channel_components(bins_list, lo, SEED + int(name.rsplit("_", 1)[-1]))
    np.savez_compressed(path, **{k: v.astype(np.float32 if k.startswith("z_") else np.float16) for k, v in comp.items()})
    return name


def _zcache_one(job: tuple) -> str:
    root, name, t0, n, until, status, out_dir = job
    path = Path(out_dir) / f"{name}.npz"
    with np.load(path) as z:
        comp = {k: z[k] for k in z.files if not k.startswith("z_")}
    lo = month_starts(t0, n)
    for s in _series(ESAMission(root), name, until, status):
        bins = bin_series(s, t0, n)
        for r in Z_REFS:
            v = rolling_z(bins, lo, None if r == "all" else r).astype(np.float32)
            comp[f"z_{r}"] = np.maximum(comp[f"z_{r}"], v) if f"z_{r}" in comp else v
    np.savez_compressed(path, **comp)
    return name


def zcache(out_dir: str, workers: int = 4) -> None:
    """Recompute only B1r's z series of an existing cache (all three references, float32)."""
    meta = json.loads((Path(out_dir) / "meta.json").read_text())
    until = None if meta["until"] is None else pd.Timestamp(meta["until"])
    jobs = [(meta["root"], p.stem, pd.Timestamp(meta["t0"]), meta["n"], until, meta["status"], out_dir)
            for p in sorted(Path(out_dir).glob("channel_*.npz"))]
    with ProcessPoolExecutor(workers) as ex:
        for name in ex.map(_zcache_one, jobs):
            print("z cached", name, flush=True)


def mission_grid(mission: ESAMission, until: pd.Timestamp | None) -> tuple[pd.Timestamp, int]:
    """t0 (first day of the first target channel, as EXP-015) and number of bins up to ``until`` or the data end."""
    targets = sorted(mission.target_channels(), key=lambda c: (len(c), c))
    first = mission.read_channel(targets[0])
    t0 = first.index[0].floor("D")
    last = until if until is not None else first.index[-1].ceil("D")
    return t0, int((last - t0) // BIN)


def cache(root: str, out_dir: str, until: pd.Timestamp | None, status: bool, workers: int = 4) -> None:
    mission = ESAMission(root)
    t0, n = mission_grid(mission, until)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "meta.json").write_text(json.dumps({"root": str(root), "t0": str(t0), "n": n,
                                               "until": None if until is None else str(until), "status": status}))
    jobs = [(root, c, t0, n, until, status, out_dir) for c in mission.target_channels()]
    with ProcessPoolExecutor(workers) as ex:
        for name in ex.map(_cache_one, jobs):
            print("cached", name, flush=True)


# --------------------------------------------------------------------------- #
# Alerts and scoring
# --------------------------------------------------------------------------- #


class Cached:
    """A mission's cached per-channel rarities, with its scoring truth."""

    def __init__(self, cache_dir: str | Path) -> None:
        self.dir = Path(cache_dir)
        meta = json.loads((self.dir / "meta.json").read_text())
        self.mission = ESAMission(meta["root"])
        self.t0, self.n = pd.Timestamp(meta["t0"]), meta["n"]
        self.channels = sorted((p.stem for p in self.dir.glob("channel_*.npz")), key=lambda c: (len(c), c))
        self.lo = month_starts(self.t0, self.n)
        self.start = int(self.lo[WARMUP_MONTHS])
        self.truth = Truth(self.mission, self.t0, self.start, self.n)
        self._cache: dict[str, dict] = {}

    def load(self, name: str) -> dict:
        if name not in self._cache:
            with np.load(self.dir / f"{name}.npz") as z:
                self._cache[name] = {k: z[k].astype(np.float32) for k in z.files}
        return self._cache[name]

    def channel_rarity(self, name: str, ref: int, shape: int | None) -> np.ndarray:
        c = self.load(name)
        r = np.maximum(c[f"jump_{ref}"], c[f"env_{ref}"])
        return r if shape is None else np.maximum(r, c[f"shape_{ref}_{shape}"])

    def tops(self, ref: int, shape: int | None) -> tuple[np.ndarray, np.ndarray]:
        """Three largest channel rarities per bin, and which channel has the largest."""
        top, who = np.zeros((3, self.n), np.float32), np.full(self.n, -1)
        for i, name in enumerate(self.channels):
            r = self.channel_rarity(name, ref, shape)
            who[r > top[0]] = i
            push_top(top, r)
        return top, who

    def zmax(self, ref) -> np.ndarray:
        z = np.zeros(self.n, np.float32)
        for name in self.channels:
            z = np.maximum(z, self.load(name)[f"z_{ref}"])
        return z


def alerts(top: np.ndarray, t: tuple[float, float, float]) -> np.ndarray:
    t1, t2, t3 = t
    return (top[2] >= t3) | (top[1] >= t2) | (top[0] >= t1)


def score(truth: Truth, trigger: np.ndarray, merge: int) -> dict:
    s = truth.score(trigger, merge)
    s["recall_sum"] = (s["anomalies"][0] / max(s["anomalies"][1], 1)) + (s["rare"][0] / max(s["rare"][1], 1))
    return s


OFF = 99.0  # a rule level no rarity reaches: that part of the agreement rule is switched off
THRESHOLDS = list(itertools.product((8.0, 9.0, 10.0, 12.0, 15.0, OFF), (5.5, 6.0, 7.0, 8.0, 10.0, OFF),
                                     (4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 8.0, OFF)))
KS = (5.0, 7.5, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 60.0, 80.0, 100.0, 150.0, 200.0)
_KEEP = ("anomalies", "rare", "false_per_month", "recall_sum", "f", "tnr")


def _within(row: dict, budget: float) -> bool:
    return all(p["false_per_month"] <= budget and p["tnr"] >= MIN_TNR for p in row["missions"])


def tune(missions: list[Cached]) -> dict:
    """Every setting on every development mission.

    The heads-up feed is the tuned limit alarm (B1r at k) plus ChronoScope's agreement alerts; it is compared with
    B1r alone. Each is chosen as the setting with the largest summed recall within BUDGET_DEV on every mission."""
    rows = []
    zs = {zr: [m.zmax(zr) for m in missions] for zr in Z_REFS}
    for zr in Z_REFS:
        for k in KS:
            per = [score(m.truth, z >= k, 0) for m, z in zip(missions, zs[zr])]
            rows.append({"method": "B1r", "zref": zr, "k": k, "missions": [{x: p[x] for x in _KEEP} for p in per]})
    b1 = {(r["zref"], r["k"]) for r in rows if _within(r, BUDGET_DEV)}
    for ref in REFS:
        for shape in (None, *SHAPES):
            tops = [m.tops(ref, shape)[0] for m in missions]
            for t in THRESHOLDS:
                if t == (OFF, OFF, OFF):
                    continue
                ours = [alerts(top, t) for top in tops]
                for zr, k in sorted(b1, key=str):  # only limit alarms that are within budget on their own
                    per = [score(m.truth, (z >= k) | a, MERGE) for m, z, a in zip(missions, zs[zr], ours)]
                    rows.append({"method": "headsup" if shape else "headsup_no_shape", "ref": ref, "shape": shape,
                                 "t": t, "zref": zr, "k": k, "missions": [{x: p[x] for x in _KEEP} for p in per]})
    def best(method):
        ok = [r for r in rows if r["method"] == method and _within(r, BUDGET_DEV)]
        return max(ok, key=lambda r: (sum(p["recall_sum"] for p in r["missions"]),
                                      -sum(p["false_per_month"] for p in r["missions"]))) if ok else None
    return {"settings_tried": len(rows), "best": {m: best(m) for m in ("headsup", "headsup_no_shape", "B1r")},
            "rows": rows}


def month_diff_ci(x: np.ndarray, y: np.ndarray, n: int = 10_000, seed: int = SEED) -> list[float]:
    """95% CI of sum(x) - sum(y), resampling calendar months (same months for both)."""
    i = np.random.default_rng(seed).integers(0, len(x), (n, len(x)))
    return [float(v) for v in np.percentile(x[i].sum(1) - y[i].sum(1), [2.5, 97.5])]


def found_by_month(truth: Truth, s: dict) -> np.ndarray:
    m = s["months"]
    return m["tp_a"] + m["tp_r"]


def first_alerts(truth: Truth, trigger: np.ndarray, merge: int) -> dict:
    """For each found event: bins from labelled start to the first alert touching it (negative: early)."""
    iv = intervals(trigger[truth.lo:truth.hi], merge) + truth.lo
    out = {}
    for e in truth.events:
        hits = [a for a, b in iv for fa, fb in e["fragments"] if a <= fb and b >= fa]
        if hits:
            out[e["id"]] = int(min(hits))
    return out


def evaluate(m: Cached, ref: int, shape: int, t: tuple, zref, k: float, budget: float) -> dict:
    """The frozen detector and B1r on one mission, with the EXP-024 checks."""
    top, who = m.tops(ref, shape)
    zt = m.zmax(zref) >= k
    trig = zt | alerts(top, t)
    res = {"headsup": score(m.truth, trig, MERGE), "B1r": score(m.truth, zt, 0),
           "headsup_no_shape": score(m.truth, zt | alerts(m.tops(ref, None)[0], t), MERGE)}
    fm, fb = found_by_month(m.truth, res["headsup"]), found_by_month(m.truth, res["B1r"])
    ci = month_diff_ci(fm, fb)
    lab = m.mission._labels
    first = first_alerts(m.truth, trig, MERGE)
    detail = []
    for e in m.truth.events:
        row = {"id": e["id"], "category": e["category"], "start": str(m.t0 + BIN * e["start"]),
               "headsup": e["id"] in res["headsup"]["found"], "B1r": e["id"] in res["B1r"]["found"]}
        if e["id"] in first:
            a = first[e["id"]]
            row["lead_minutes"] = int((e["start"] - a) * 5)
            row["pointer"] = m.channels[who[a]] if who[a] >= 0 else None
            row["pointer_labelled"] = row["pointer"] in set(lab.loc[lab["ID"] == e["id"], "Channel"])
        detail.append(row)
    months = {k2: v.pop("months") for k2, v in res.items()}
    f_ci = _f_ci(months["headsup"], months["B1r"])
    h = res["headsup"]
    checks = {"more_events_than_B1r": ci[0] > 0,
              "within_budget": h["false_per_month"] <= budget and h["tnr"] >= MIN_TNR,
              "half_of_anomalies": 2 * h["anomalies"][0] >= h["anomalies"][1]}
    return {"scores": res, "events_found_difference": int(fm.sum() - fb.sum()), "difference_ci95": ci,
            "f05_difference_ci95": f_ci, "checks": checks, "pass": all(checks.values()), "events": detail,
            "only_headsup": [d["id"] for d in detail if d["headsup"] and not d["B1r"]],
            "only_B1r": [d["id"] for d in detail if d["B1r"] and not d["headsup"]]}


def _f_ci(x: dict, y: dict, n: int = 10_000, seed: int = SEED) -> list[float]:
    k = len(x["fp"])
    i = np.random.default_rng(seed).integers(0, k, (n, k))
    def f(m):
        s = {key: v[i].sum(axis=1) for key, v in m.items()}
        tnr = s["quiet"] / np.maximum(s["free"], 1)
        return corrected_f(s["tp_a"] + s["tp_r"], s["n_a"] + s["n_r"], s["fp"], tnr)
    return [float(v) for v in np.percentile(f(x) - f(y), [2.5, 97.5])]


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="EXP-024 heads-up feed")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cache")
    c.add_argument("--root", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--until", type=pd.Timestamp)
    c.add_argument("--status", action="store_true", help="channels hold status words (Mission3)")
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--only", type=int, nargs=2, metavar=("REF", "SHAPE"),
                   help="compute only these settings (the frozen ones), to save time")
    zc = sub.add_parser("zcache")
    zc.add_argument("--out", required=True)
    t = sub.add_parser("tune")
    t.add_argument("--mission", action="append", required=True)
    t.add_argument("--json", type=Path, required=True)
    e = sub.add_parser("evaluate")
    e.add_argument("--mission", required=True)
    e.add_argument("--ref", type=int, required=True)
    e.add_argument("--shape", type=int, required=True)
    e.add_argument("--t", type=float, nargs=3, required=True)
    e.add_argument("--zref", required=True, help="B1r reference: 6, 12 or all")
    e.add_argument("--k", type=float, required=True)
    e.add_argument("--budget", type=float, default=BUDGET_TEST)
    e.add_argument("--json", type=Path, required=True)
    e.add_argument("--once", action="store_true", help="refuse to overwrite the output (the test is run once)")
    a = ap.parse_args(argv)
    if a.cmd == "cache":
        if a.only:
            global REFS, SHAPES
            REFS, SHAPES = (a.only[0],), (a.only[1],)
        cache(a.root, a.out, a.until, a.status, a.workers)
    elif a.cmd == "zcache":
        zcache(a.out)
    elif a.cmd == "tune":
        res = tune([Cached(p) for p in a.mission])
        a.json.write_text(json.dumps(res, indent=1, default=float))
        print(json.dumps({"settings_tried": res["settings_tried"], "best": res["best"]}, indent=1, default=float))
    else:
        if a.once and a.json.exists():
            raise SystemExit(f"{a.json} exists: the test is run once.")
        zref = a.zref if a.zref == "all" else int(a.zref)
        res = evaluate(Cached(a.mission), a.ref, a.shape, tuple(a.t), zref, a.k, a.budget)
        a.json.write_text(json.dumps(res, indent=1, default=float))
        print(json.dumps({k: v for k, v in res.items() if k != "events"}, indent=1, default=float))


if __name__ == "__main__":
    main()
