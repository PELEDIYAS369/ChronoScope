"""
EXP-015: automatic anomaly alarms on ESA-AD missions, scored with ESA-ADB's metric.

Per channel, on 5-minute bins, EXP-012's two errors (2 h jump, 3-day envelope; past data only)
are turned into rarities: -log10 of how often an error that large occurred in NOMINAL
development bins of that channel. A channel's rarity is the larger of the two. A bin raises
an alarm when three channels reach T3, two reach T2, or one reaches T1 (more than ten
times anything nominal); alarms at most MERGE bins
apart are one alarm. The reference is the development half only and never updated.

Scoring is ESA-ADB's corrected event-wise F0.5, on 5-minute bins: an event is found if an
alarm overlaps any labelled fragment; a false alarm overlaps no label; precision is
found / (found + false alarms) x the share of unlabelled time without an alarm.

HONEST LIMITS
- Says that something unusual happened, not whether it matters or why.
- Misses faults that stay modest and touch only one or two channels.

CLI:
    python -m src.chronoscope.spacecraft.detect --root <ESA-Mission1> --half dev --json dev.json
    python -m src.chronoscope.spacecraft.detect --root <ESA-Mission1> --half test --json test.json
The test half refuses to run if its output file exists (EXP-015: run once).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.esa_adb import ESAMission
from src.chronoscope.spacecraft.root_channel import BIN, SPLIT, WARMUP_BINS, ChannelErrors, bin_series

T3, T2, T1 = 4.0, 5.0, 7.0  # frozen on the development half
MERGE = 12  # bins, 1 h
B1T = 25.0  # GlobalSTD threshold tuned the same way: middle of its best plateau, 17.5-33 (no merge)
B1_AGREE = 3.5  # GlobalSTD with our three-channel rule, tuned the same way; reported only
GUARD = 24  # bins around a label kept out of the nominal reference
SEED = 15


# --------------------------------------------------------------------------- #
# Alarms
# --------------------------------------------------------------------------- #


def rarities(x: np.ndarray, ref_sorted: np.ndarray) -> np.ndarray:
    """-log10 empirical tail probability of each x, plus log10(x / largest reference) beyond it."""
    n = len(ref_sorted) - np.searchsorted(ref_sorted, x, "left")
    p = -np.log10((1 + n) / (1 + len(ref_sorted)))
    z = n == 0
    p[z] += np.log10(np.maximum(1.0, x[z] / max(ref_sorted[-1], 1e-9)))
    p[x < 0] = 0.0  # undefined error
    return p


def channel_rarity(err: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Larger rarity of the two errors per bin; ``reference`` marks the nominal development bins."""
    out = np.zeros(err.shape[1])
    for e in err:
        ref = np.sort(e[:len(reference)][reference & (e[:len(reference)] >= 0)])
        if len(ref):
            out = np.maximum(out, rarities(e, ref))
    return out


def push_top(top: np.ndarray, x: np.ndarray) -> None:
    """Insert x into ``top`` (k, n), the k largest values per bin, in place, largest first."""
    for row in top:
        row[:], x = np.maximum(row, x), np.minimum(row, x)


def alarm_bins(top: np.ndarray) -> np.ndarray:
    return (top[2] >= T3) | (top[1] >= T2) | (top[0] >= T1)


def intervals(trigger: np.ndarray, merge: int) -> np.ndarray:
    """(k, 2) inclusive bin ranges; triggers with at most ``merge`` quiet bins between are joined."""
    t = np.flatnonzero(trigger)
    if not len(t):
        return np.zeros((0, 2), dtype=int)
    cut = np.flatnonzero(np.diff(t) > merge + 1)
    return np.c_[t[np.r_[0, cut + 1]], t[np.r_[cut, len(t) - 1]]]


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


def corrected_f(tp, n, fp, tnr):
    """Corrected event-wise F0.5 (works on arrays)."""
    tp, n, fp, tnr = (np.asarray(v, float) for v in (tp, n, fp, tnr))
    p = np.divide(tp, tp + fp, out=np.zeros_like(tp), where=tp + fp > 0) * tnr
    r = np.divide(tp, n, out=np.zeros_like(tp), where=n > 0)
    d = 0.25 * p + r
    return np.divide(1.25 * p * r, d, out=np.zeros_like(d), where=d > 0)


class Truth:
    """Labels of bins lo..hi: events (any category but communication gaps) and labelled time."""

    def __init__(self, mission: ESAMission, t0: pd.Timestamp, lo: int, hi: int) -> None:
        lab = mission._labels
        a = ((lab["StartTime"] - t0) // BIN).to_numpy()
        b = ((lab["EndTime"] - t0) // BIN).to_numpy()
        self.lo, self.hi = lo, hi
        self.labelled = np.zeros(hi, dtype=bool)
        for x, y in zip(a, b):
            self.labelled[max(0, x):max(0, y + 1)] = True
        targets = set(mission.target_channels())
        self.events: list[dict] = []
        for eid, idx in lab.groupby("ID", sort=False).indices.items():
            cat = mission._category.get(eid, "Unknown")
            start = int(a[idx].min())
            if cat in ("Anomaly", "Rare Event") and lo <= start < hi and targets & set(lab["Channel"].iloc[idx]):
                self.events.append({"id": eid, "category": cat, "start": start,
                                    "fragments": sorted({(int(a[i]), int(b[i])) for i in idx})})
        months = (t0 + pd.to_timedelta(np.arange(lo, hi) * BIN.total_seconds(), unit="s")).to_period("M")
        self.month = np.asarray(months.year * 12 + months.month)
        self.month -= self.month[0]
        self.n_months = int(self.month[-1]) + 1

    def score(self, trigger: np.ndarray, merge: int) -> dict:
        """Metrics, plus per-month counts under 'months' for the bootstrap."""
        lo, hi = self.lo, self.hi
        iv = intervals(trigger[lo:hi], merge) + lo
        alarm = np.zeros(hi + 1, dtype=int)
        np.add.at(alarm, iv[:, 0], 1)
        np.add.at(alarm, iv[:, 1] + 1, -1)
        alarm = np.cumsum(alarm)[:hi] > 0
        ca, cl = np.r_[0, np.cumsum(alarm)], np.r_[0, np.cumsum(self.labelled)]
        false = iv[cl[iv[:, 1] + 1] == cl[iv[:, 0]], 0]
        found = {e["id"]: any(ca[min(b + 1, hi)] > ca[a] for a, b in e["fragments"]) for e in self.events}
        free = ~self.labelled[lo:hi]
        def by_month(at):
            return np.bincount(self.month[np.asarray(at, int) - lo], minlength=self.n_months)
        m = {"fp": by_month(false),
             "free": np.bincount(self.month[free], minlength=self.n_months),
             "quiet": np.bincount(self.month[free & ~alarm[lo:hi]], minlength=self.n_months)}
        for c, key in (("Anomaly", "a"), ("Rare Event", "r")):
            ev = [e for e in self.events if e["category"] == c]
            m["n_" + key] = by_month([e["start"] for e in ev])
            m["tp_" + key] = by_month([e["start"] for e in ev if found[e["id"]]])
        s = {k: int(v.sum()) for k, v in m.items()}
        tnr = s["quiet"] / s["free"]
        return {"f": float(corrected_f(s["tp_a"] + s["tp_r"], s["n_a"] + s["n_r"], s["fp"], tnr)),
                "f_anomalies": float(corrected_f(s["tp_a"], s["n_a"], s["fp"], tnr)),
                "anomalies": [s["tp_a"], s["n_a"]], "rare": [s["tp_r"], s["n_r"]],
                "false_alarms": s["fp"], "false_per_month": s["fp"] / self.n_months, "tnr": tnr,
                "found": [k for k, v in found.items() if v], "months": m}


def month_bootstrap(x: dict, y: dict, n: int = 10_000, seed: int = SEED) -> list[float]:
    """95% CI of the main F0.5 of x minus y, resampling calendar months (same months for both)."""
    k = len(x["fp"])
    i = np.random.default_rng(seed).integers(0, k, (n, k))
    def f(m):
        s = {key: v[i].sum(axis=1) for key, v in m.items()}
        tnr = s["quiet"] / np.maximum(s["free"], 1)
        return corrected_f(s["tp_a"] + s["tp_r"], s["n_a"] + s["n_r"], s["fp"], tnr)
    return [float(v) for v in np.percentile(f(x) - f(y), [2.5, 97.5])]


# --------------------------------------------------------------------------- #
# Experiment
# --------------------------------------------------------------------------- #


def run(mission: ESAMission, half: str, *, split: pd.Timestamp = SPLIT, warmup: int = WARMUP_BINS) -> dict:
    """Score one half. Every reference comes from the development half; labels there say what is nominal."""
    targets = sorted(mission.target_channels(), key=lambda c: (len(c), c))
    first = mission.read_channel(targets[0])
    t0 = first.index[0].floor("D")
    last = split if half == "dev" else first.index[-1].ceil("D")
    n, n_dev = int((last - t0) // BIN), int((split - t0) // BIN)
    lo = warmup if half == "dev" else n_dev

    lab = mission._labels[mission._labels["StartTime"] < split]
    reference = np.ones(n_dev, dtype=bool)
    reference[:warmup] = False
    grid = pd.date_range(t0, split, freq="30s", inclusive="left")
    plain = np.ones(len(grid), dtype=bool)  # ESA's GlobalSTD: unlabelled time
    for a, b in zip(lab["StartTime"], lab["EndTime"]):
        reference[max(0, int((a - t0) // BIN) - GUARD):max(0, int((b - t0) // BIN) + GUARD + 1)] = False
        plain[grid.searchsorted(a):grid.searchsorted(b, "right")] = False

    top, ztop = np.zeros((3, n)), np.zeros((3, n))
    for name in targets:
        s = mission.read_channel(name, None, last - pd.Timedelta(milliseconds=1)).dropna()
        s = s[~s.index.duplicated(keep="last")]
        if s.empty:
            continue
        bins = bin_series(s, t0, n)
        push_top(top, channel_rarity(ChannelErrors(bins).series, reference))
        dev = s[s.index < split]
        if len(dev):
            v = dev.to_numpy(dtype=float)[np.maximum(dev.index.searchsorted(grid, "right") - 1, 0)][plain]
            if v.std() > 0:
                z = np.fmax(bins[2] - v.mean(), v.mean() - bins[1]) / v.std()
                push_top(ztop, np.nan_to_num(z))

    truth = Truth(mission, t0, lo, n)
    res = {"method": truth.score(alarm_bins(top), MERGE),
           "B1_3sd": truth.score(ztop[0] >= 3, 0), "B1_5sd": truth.score(ztop[0] >= 5, 0),
           "B1t": truth.score(ztop[0] >= B1T, 0), "B1_agreement": truth.score(ztop[2] >= B1_AGREE, 0)}
    months = {k: v.pop("months") for k, v in res.items()}
    best = max(("B1_3sd", "B1_5sd", "B1t"), key=lambda k: res[k]["f"])
    ci = month_bootstrap(months["method"], months[best])
    m = res["method"]
    checks = {"beats_best_baseline": ci[0] > 0, "few_false_alarms": m["false_per_month"] <= 4,
              "half_of_anomalies": 2 * m["anomalies"][0] >= m["anomalies"][1]}
    return {"half": half, "months": truth.n_months, "scores": res, "best_baseline": best,
            "difference": m["f"] - res[best]["f"], "difference_ci95": ci,
            "difference_vs_agreement_ci95": month_bootstrap(months["method"], months["B1_agreement"]),
            "checks": checks, "pass": all(checks.values()),
            "events": [{"id": e["id"], "category": e["category"], "start": str(t0 + BIN * e["start"]),
                        "found": e["id"] in m["found"]} for e in truth.events]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--root", required=True)
    ap.add_argument("--half", choices=("dev", "test"), required=True)
    ap.add_argument("--split", type=pd.Timestamp, default=SPLIT)
    ap.add_argument("--json", type=Path, required=True)
    args = ap.parse_args()
    if args.half == "test" and args.json.exists():
        raise SystemExit(f"{args.json} exists: the test half is run once.")
    res = run(ESAMission(args.root), args.half, split=args.split)
    args.json.write_text(json.dumps(res, indent=1))
    for k, v in res["scores"].items():
        print(f"{k:<13} F0.5 {v['f']:.3f} (anomalies only {v['f_anomalies']:.3f})  anomalies {v['anomalies']}  "
              f"rare {v['rare']}  false/month {v['false_per_month']:.2f}  TNR {v['tnr']:.4f}")
    print(f"vs {res['best_baseline']}: {res['difference']:+.3f}, 95% CI {res['difference_ci95']}; "
          f"vs B1_agreement 95% CI {res['difference_vs_agreement_ci95']}")
    print(res["checks"], "PASS" if res["pass"] else "FAIL")


if __name__ == "__main__":
    main()
