"""
EXP-012: which channel(s) does a known-time spacecraft anomaly affect?

Method ("rarity"), learned from nominal data only. Per channel, on 5-minute bins:
- jump: largest distance of a sample from the median of the previous 2 h;
- envelope: how far a sample lies outside the previous 3 days' min-max range,
  relative to that range.
For an event window, the largest value of each is compared with the largest
values in random NOMINAL development windows of at least the same length on the
same channel. The score is -log10 of that empirical tail probability (plus log10
of the excess when nothing in the sample was as large), summed over both errors.
Channels are ranked by score.

The label says which windows are nominal; which channels were labelled is never
used by the method (only by the "usual suspects" baseline B3).

HONEST LIMITS
- This finds the AFFECTED channels once the event time is known. It neither
  detects events nor proves a root cause.

CLI:
    python -m src.chronoscope.spacecraft.root_channel --root <ESA-Mission1> --half dev --json dev.json
    python -m src.chronoscope.spacecraft.root_channel --root <ESA-Mission1> --half test --threshold T --json test.json
The test half refuses to run if its output file exists (EXP-012: run once).
"""

from __future__ import annotations

import argparse
import json
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.spacecraft.esa_adb import AnomalyEvent, ESAMission, onset_order

SPLIT = pd.Timestamp("2007-01-01")
BIN = pd.Timedelta(minutes=5)
BEFORE = pd.Timedelta(hours=2)
CAP = pd.Timedelta(hours=24)
JUMP_BINS = 24  # 2 h
ENV_BINS = 864  # 3 days
WARMUP_BINS = 8640  # 30 days, not used for calibration
N_NULL = 1500
LENGTHS = (25, 27, 30, 40, 60, 80, 100, 130, 160, 200, 250, 320)
SEED = 12


# --------------------------------------------------------------------------- #
# Windows and per-channel errors
# --------------------------------------------------------------------------- #


def event_window(ev: AnomalyEvent) -> tuple[pd.Timestamp, pd.Timestamp]:
    return ev.start - BEFORE, min(ev.end, ev.start + CAP)


def bin_series(s: pd.Series, t0: pd.Timestamp, n: int) -> np.ndarray:
    """(mean, min, max) per bin, shape (3, n); NaN where the channel has no sample."""
    out = np.full((3, n), np.nan)
    b = ((s.index - t0) // BIN).to_numpy()
    ok = (b >= 0) & (b < n)
    b, v = b[ok], s.to_numpy(dtype=float)[ok]
    if len(b):
        cut = np.flatnonzero(np.diff(b, prepend=-1))
        u, cnt = b[cut], np.diff(np.append(cut, len(b)))
        out[0, u] = np.add.reduceat(v, cut) / cnt
        out[1, u] = np.minimum.reduceat(v, cut)
        out[2, u] = np.maximum.reduceat(v, cut)
    return out


class ChannelErrors:
    """Both error series of one channel. Every reference uses earlier bins only."""

    def __init__(self, bins: np.ndarray) -> None:
        mean, lo, hi = (pd.Series(x) for x in bins)
        self.med = mean.ffill().rolling(JUMP_BINS, min_periods=JUMP_BINS // 2).median().shift(1).to_numpy()
        self.up = hi.rolling(ENV_BINS, min_periods=ENV_BINS // 3).max().shift(1).to_numpy()
        self.dn = lo.rolling(ENV_BINS, min_periods=ENV_BINS // 3).min().shift(1).to_numpy()
        self.series = self.errors(slice(None), bins[1], bins[2])

    def errors(self, i, lo, hi) -> np.ndarray:
        """(jump, envelope) for bins ``i`` with sample range [lo, hi]; -1 where undefined."""
        med, up, dn = self.med[i], self.up[i], self.dn[i]
        jump = np.maximum(hi - med, med - lo)
        env = np.maximum(np.maximum(hi - up, dn - lo), 0) / np.maximum(up - dn, 1e-6)
        return np.nan_to_num(np.array([jump, env]), nan=-1.0)


def window_error(err: ChannelErrors, a: int, b: int, tail: pd.Series) -> np.ndarray:
    """Max (jump, envelope) over bins a..b; ``tail`` = samples of the last bin up to the window end."""
    best = err.series[:, a:b].max(axis=1) if b > a else np.full(2, -1.0)
    if len(tail):
        best = np.maximum(best, err.errors(b, tail.min(), tail.max()))
    return best


def rarity(x: float, null_sorted: np.ndarray) -> float:
    """-log10 empirical tail probability, extended by log10(x / largest null) beyond the sample."""
    n = len(null_sorted) - int(np.searchsorted(null_sorted, x, "left"))
    p = -np.log10((1 + n) / (1 + len(null_sorted)))
    if n == 0:
        p += np.log10(max(1.0, x / max(null_sorted[-1], 1e-9)))
    return float(p)


def null_starts(nominal: np.ndarray, w: int, lo: int, n: int = N_NULL, seed: int = SEED) -> np.ndarray:
    """Random start bins of fully nominal windows of w bins."""
    bad = np.r_[0, np.cumsum(~nominal)]
    s = np.arange(lo, len(nominal) - w)
    s = s[bad[s + w] - bad[s] == 0]
    return np.sort(np.random.default_rng(seed).choice(s, min(n, len(s)), replace=False))


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #


def ranking(score: np.ndarray, available: np.ndarray, rng: np.random.Generator) -> list[int]:
    """Channel indices, best first; unavailable last, ties in random order."""
    s = np.where(available, score, -np.inf)
    return list(np.lexsort((rng.random(len(s)), -s)))


def chance_hit(n_labelled: int, n_available: int, k: int = 3) -> float:
    return 1 - comb(n_available - n_labelled, k) / comb(n_available, k)


def poisson_binomial_tail(p: list[float], hits: int) -> float:
    """P(X >= hits) for a sum of independent Bernoulli(p_i)."""
    pmf = np.array([1.0])
    for q in p:
        pmf = np.convolve(pmf, [1 - q, q])
    return float(pmf[hits:].sum())


def paired_bootstrap(a: np.ndarray, b: np.ndarray, n: int = 10_000, seed: int = SEED) -> list[float]:
    """95% CI of mean(a) - mean(b), resampling events."""
    d = np.asarray(a, float) - np.asarray(b, float)
    i = np.random.default_rng(seed).integers(0, len(d), (n, len(d)))
    return [float(x) for x in np.percentile(d[i].mean(axis=1), [2.5, 97.5])]


def f_half(tp: int, fp: int, fn: int) -> float:
    return 1.25 * tp / (1.25 * tp + 0.25 * fn + fp) if tp else 0.0


# --------------------------------------------------------------------------- #
# Experiment
# --------------------------------------------------------------------------- #


def quiet_windows(mission: ESAMission, lo: pd.Timestamp, hi: pd.Timestamp, n: int = 60,
                  length: pd.Timedelta = pd.Timedelta(minutes=30),
                  guard: pd.Timedelta = pd.Timedelta(hours=12)) -> list[AnomalyEvent]:
    """Random pseudo-events whose window is at least ``guard`` from any label."""
    rng, lab, out = np.random.default_rng(SEED), mission._labels, []
    span = (hi - lo - pd.Timedelta(days=1)).total_seconds()
    for _ in range(100_000):
        if len(out) == n:
            break
        s = lo + pd.Timedelta(seconds=float(rng.uniform(0, span)))
        a, b = s - BEFORE - guard, s + length + guard
        if not ((lab["StartTime"] <= b) & (lab["EndTime"] >= a)).any():
            out.append(AnomalyEvent(f"quiet_{len(out) + 1}", "Quiet", (), s, s + length))
    return out


def run(mission: ESAMission, half: str, *, split: pd.Timestamp = SPLIT, threshold: float | None = None,
        onset_rule: bool = True, warmup: int = WARMUP_BINS) -> dict:
    """Score one half. Calibration always comes from the development half only."""
    targets = sorted(mission.target_channels(), key=lambda c: (len(c), c))
    events = [e for e in mission.events() if (e.start < split) == (half == "dev")]
    events = [e for e in events if set(e.channels) & set(targets)]
    real = len(events)
    dev_anoms = [e for e in mission.events(("Anomaly",)) if e.start < split]

    first = mission.read_channel(targets[0])
    t0 = first.index[0].floor("D")
    last = split if half == "dev" else first.index[-1].ceil("D")
    events += quiet_windows(mission, t0 + BIN * warmup if half == "dev" else split + BEFORE, last)
    n, n_dev = int((last - t0) // BIN), int((split - t0) // BIN)

    nominal = np.ones(n_dev, dtype=bool)
    for a, b in zip(mission._labels["StartTime"], mission._labels["EndTime"]):
        if a < split:
            nominal[max(0, int((a - t0) // BIN) - 24):int((b - t0) // BIN) + 25] = False
    starts = {w: null_starts(nominal, w, warmup) for w in LENGTHS}

    wins = [event_window(e) for e in events]
    ab = [(max(0, int((a - t0) // BIN)), int((b - t0) // BIN)) for a, b in wins]
    ne, nc = len(events), len(targets)
    score, z = np.full((ne, nc), -np.inf), np.full((ne, nc), -np.inf)
    avail = np.zeros((ne, nc), dtype=bool)
    frames: list[dict] = [{} for _ in events]
    for c, name in enumerate(targets):
        s = mission.read_channel(name, None, last - pd.Timedelta(milliseconds=1)).dropna()
        s = s[~s.index.duplicated(keep="last")]
        err = ChannelErrors(bin_series(s, t0, n))
        null = {}
        for w in LENGTHS:
            # forward-looking rolling max of length w, sampled at the null starts
            roll = maximum_filter1d(err.series[:, :n_dev], w, axis=1, origin=-(w // 2))
            null[w] = np.sort(roll[:, starts[w]], axis=1)
        dev = s[s.index < split]
        grid = pd.date_range(t0, split, freq="30s", inclusive="left")
        zoh = dev.to_numpy()[np.maximum(dev.index.searchsorted(grid, "right") - 1, 0)]
        mu, sd = float(zoh.mean()), float(zoh.std())
        for j, ((a, b), (ia, ib)) in enumerate(zip(wins, ab)):
            x = s.loc[a:b]
            avail[j, c] = len(x) > 0
            if not len(x):
                continue
            w = next(q for q in LENGTHS if q >= ib - ia + 1)
            e = window_error(err, ia, ib, s.loc[max(a, t0 + BIN * ib):b])
            score[j, c] = sum(rarity(e[k], null[w][k]) for k in range(2))
            z[j, c] = float(np.abs(x - mu).max() / sd) if sd > 0 else 0.0
            if onset_rule and j < real:
                g = pd.date_range(events[j].start.floor("30s") - pd.Timedelta(hours=6), b, freq="30s")
                i = s.index.searchsorted(g, "right") - 1
                frames[j][name] = pd.Series(np.where(i >= 0, s.to_numpy()[np.maximum(i, 0)], np.nan), index=g)
        print(f"{name} done", flush=True)

    counts = np.array([sum(t in e.channels for e in dev_anoms) for t in targets], dtype=float)
    methods = {"rarity": score, "B1_globalstd": z, "B3_usual_suspects": np.tile(counts, (ne, 1))}
    if onset_rule:
        for kind in ("time", "evidence"):
            m = np.full((ne, nc), -np.inf)
            for j in range(real):
                o = onset_order(pd.DataFrame(frames[j]), events[j].start, calibrate=True, rank=kind)
                for r, x in enumerate(o):
                    m[j, targets.index(x.channel)] = -r
            methods[f"B2_onset_{kind}"] = m

    lab = np.array([[t in e.channels for t in targets] for e in events]) & avail
    cat = np.array([e.category for e in events])
    flags = {"B1_globalstd_3sd": z > 3, "B1_globalstd_5sd": z > 5}
    if threshold is None:  # development only: pick the flag threshold with the best F0.5
        an = cat == "Anomaly"
        cand = np.unique(np.round(score[an & (lab.any(1))][np.isfinite(score[an & (lab.any(1))])], 2))
        threshold = float(max(cand, key=lambda q: _f_at(score[an] >= q, lab[an])))
    flags["rarity"] = score >= threshold

    out: dict = {"half": half, "split": str(split), "threshold": threshold, "channels": targets,
                 "null_windows": {str(w): int(len(s)) for w, s in starts.items()},
                 "results": {}, "false_alarms": {}}
    rng = np.random.default_rng(SEED)
    order = {m: [ranking(v[j], avail[j], rng) for j in range(ne)] for m, v in methods.items()}
    top3 = {}
    for group in ("Anomaly", "Rare Event"):
        js = [j for j in range(real) if cat[j] == group and lab[j].any()]
        if not js:
            continue
        chance = {k: [chance_hit(int(lab[j].sum()), int(avail[j].sum()), k) for j in js] for k in (1, 3, 5)}
        res: dict = {"events": len(js), "excluded_no_available_label": int((cat == group).sum() - len(js)),
                     "chance": {f"top{k}": sum(v) for k, v in chance.items()}}
        for m, o in order.items():
            first_hit = [next(r for r, c in enumerate(o[j], 1) if lab[j, c]) for j in js]
            hit = {k: sum(r <= k for r in first_hit) for k in (1, 3, 5)}
            top3[group, m] = np.array([r <= 3 for r in first_hit])
            res[m] = {**{f"top{k}": h for k, h in hit.items()}, "mrr": float(np.mean([1 / r for r in first_hit])),
                      "p_vs_chance_top3": poisson_binomial_tail(chance[3], hit[3])}
        res["few_channel_events"] = {"definition": "at most 3 labelled channels", **{
            m: f"{int(sum(h for h, j in zip(top3[group, m], js) if lab[j].sum() <= 3))}"
               f"/{sum(lab[j].sum() <= 3 for j in js)}" for m in order}}
        d = top3[group, "rarity"], top3[group, "B1_globalstd"]
        res["rarity_minus_B1_top3"] = {"diff": float(d[0].mean() - d[1].mean()), "ci95": paired_bootstrap(*d)}
        res["flags"] = {m: _counts(f[js], lab[js]) for m, f in flags.items()}
        out["results"][group] = res
    quiet = cat == "Quiet"
    out["false_alarms"] = {m: {"windows": int(quiet.sum()), "windows_with_a_flag": int(f[quiet].any(1).sum()),
                               "mean_channels_flagged": float(f[quiet].sum(1).mean())} for m, f in flags.items()}
    a = out["results"].get("Anomaly")
    if a:
        out["pass"] = {"beats_chance_p<0.01": a["rarity"]["p_vs_chance_top3"] < 0.01,
                       "beats_B1_ci_above_0": a["rarity_minus_B1_top3"]["ci95"][0] > 0}
        out["verdict"] = "PASS" if all(out["pass"].values()) else "FAIL"
    out["events"] = [{"id": events[j].event_id, "category": events[j].category, "labelled": int(lab[j].sum()),
                      "available": int(avail[j].sum()),
                      "top5": {m: [targets[c] for c in o[j][:5]] for m, o in order.items()},
                      "first_labelled_rank": {m: next((r for r, c in enumerate(o[j], 1) if lab[j, c]), None)
                                              for m, o in order.items()}} for j in range(real)]
    return out


def _counts(flag: np.ndarray, lab: np.ndarray) -> dict:
    tp, fp, fn = int((flag & lab).sum()), int((flag & ~lab).sum()), int((~flag & lab).sum())
    return {"tp": tp, "fp": fp, "fn": fn, "f0.5": f_half(tp, fp, fn)}


def _f_at(flag: np.ndarray, lab: np.ndarray) -> float:
    return _counts(flag, lab)["f0.5"]


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-012: affected-channel ranking on ESA-Mission1.")
    p.add_argument("--root", required=True)
    p.add_argument("--half", choices=["dev", "test"], required=True)
    p.add_argument("--threshold", type=float, default=None, help="Flag threshold (required for the test half).")
    p.add_argument("--split", default=str(SPLIT), help="First instant of the test half (default: ESA-Mission1's).")
    p.add_argument("--no-onset-rule", action="store_true", help="Skip baseline B2 (memory-hungry with many events).")
    p.add_argument("--json", required=True)
    args = p.parse_args(argv)
    if args.half == "test":
        if args.threshold is None:
            p.error("the test half needs the frozen --threshold")
        if Path(args.json).exists():
            p.error(f"{args.json} exists: the test half is run once")
    r = run(ESAMission(args.root), args.half, threshold=args.threshold, split=pd.Timestamp(args.split),
            onset_rule=not args.no_onset_rule)
    Path(args.json).write_text(json.dumps(r, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k not in ("events", "channels")}, indent=1))


if __name__ == "__main__":
    main()
