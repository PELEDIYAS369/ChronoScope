"""
EXP-018: is a stretch of one channel shaped abnormally?

A segment becomes a few shape features. Each is turned into a normal score through its rank
among normal reference segments of the same channel; the segment's score says how far the whole
set lies from them. Length and duration are not used.

CLI (the test, run once):
    python -m src.chronoscope.spacecraft.segment_shape --segments segments.csv --json out.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

FEATURES = ("mean", "sd", "min", "max", "range", "jump", "roughness", "curvature", "skew", "tails", "trend", "flat")
COMBINE = ("max", "sum", "mahalanobis", "neighbours")
K = 5
# frozen on Mission1 before 2007 (EXP-018)
FROZEN_FEATURES = [i for i, f in enumerate(FEATURES) if f != "flat"]
FROZEN_COMBINE = "neighbours"
MD5 = "1f4b6ffd0359efac96a6698ff557e0f9"
BAR = 0.779
SEED = 18


def features(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    d = np.diff(v) if len(v) > 1 else np.zeros(1)
    d2 = np.diff(d) if len(d) > 1 else np.zeros(1)
    m, sd = v.mean(), v.std()
    u = (v - m) / sd if sd > 0 else np.zeros_like(v)
    q = max(1, len(v) // 10)
    return np.array([m, sd, v.min(), v.max(), np.ptp(v), np.abs(d).max(), np.abs(d).mean(), d2.std(),
                     (u ** 3).mean(), (u ** 4).mean(), v[-q:].mean() - v[:q].mean(), (d == 0).mean()])


class Shape:
    """Reference: features of one channel's normal segments, one row each."""

    def __init__(self, ref: np.ndarray, columns: list[int] | None = None) -> None:
        self.columns = list(range(ref.shape[1])) if columns is None else columns
        ref = ref[:, self.columns]
        self.sorted = np.sort(ref, axis=0)
        self.scale = np.maximum(np.quantile(ref, 0.95, axis=0) - np.quantile(ref, 0.05, axis=0), 1e-9 * np.abs(ref).max(0) + 1e-12)
        self.ref = self._normal(ref)
        n, p = self.ref.shape
        cov = np.cov(self.ref, rowvar=False).reshape(p, p)
        self.inv = np.linalg.inv(0.9 * cov + 0.1 * np.eye(p))
        self.centre = self.ref.mean(0)

    def _normal(self, x: np.ndarray) -> np.ndarray:
        """Normal scores of mid-ranks; beyond the reference they keep growing with the log of the excess."""
        n, out = len(self.sorted), np.empty(x.shape)
        for j in range(x.shape[1]):
            s, c = self.sorted[:, j], x[:, j]
            mid = (np.searchsorted(s, c, "left") + np.searchsorted(s, c, "right")) / 2
            z = norm.ppf(np.clip(mid, 0.5, n - 0.5) / n)
            out[:, j] = z + np.log1p(np.maximum(c - s[-1], 0) / self.scale[j]) - np.log1p(np.maximum(s[0] - c, 0) / self.scale[j])
        return out

    def score(self, x: np.ndarray, how: str, leave_one_out: bool = False) -> np.ndarray:
        z = self._normal(x[:, self.columns])
        if how == "max":
            return np.abs(z).max(1)
        if how == "sum":
            return (z ** 2).sum(1)
        if how == "mahalanobis":
            d = z - self.centre
            return np.einsum("ij,jk,ik->i", d, self.inv, d)
        d = np.sort(np.linalg.norm(z[:, None] - self.ref[None], axis=2), axis=1)
        a = 1 if leave_one_out else 0
        return d[:, a:a + K].mean(1)


def average_precision(y: np.ndarray, s: np.ndarray) -> float:
    """AUC-PR as average precision; tied scores are one step."""
    o = np.argsort(-s, kind="stable")
    y, s = y[o].astype(float), s[o]
    end = np.r_[np.flatnonzero(np.diff(s)), len(s) - 1]
    tp = np.cumsum(y)[end]
    return float((np.diff(np.r_[0, tp]) * tp / (end + 1)).sum() / y.sum())


def roc_auc(y: np.ndarray, s: np.ndarray) -> float:
    r = pd.Series(s).rank().to_numpy()
    n1 = y.sum()
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1)))


def flags(df: pd.DataFrame) -> pd.DataFrame:
    """One row per segment: channel, values, train, anomalous."""
    col = "anomaly" if "anomaly" in df.columns else "label"
    bad = df[col].astype(str).str.strip().str.lower()
    if not set(bad) <= {"anomaly", "normal", "nominal", "0", "1", "0.0", "1.0", "true", "false"}:
        raise ValueError(f"unexpected labels: {sorted(set(bad))[:10]}")
    df = df.assign(bad=bad.isin(["anomaly", "1", "1.0", "true"]),
                   learn=df["train"].astype(str).str.strip().str.lower().isin(["1", "1.0", "true"]))
    rows = []
    for (seg, ch), g in df.sort_values("timestamp", kind="stable").groupby(["segment", "channel"], sort=True):
        if g["bad"].nunique() > 1 or g["learn"].nunique() > 1:
            raise ValueError(f"segment {seg} mixes labels")
        rows.append((seg, ch, g["value"].to_numpy(dtype=float), bool(g["learn"].iloc[0]), bool(g["bad"].iloc[0])))
    return pd.DataFrame(rows, columns=["segment", "channel", "values", "train", "bad"])


def run(seg: pd.DataFrame, n_boot: int = 10_000) -> dict:
    x = np.array([features(v) for v in seg["values"]])
    score, simple, alarm = np.full((3, len(seg)), np.nan)
    train, bad, channel = seg["train"].to_numpy(), seg["bad"].to_numpy(), seg["channel"].to_numpy()
    test = ~train
    for c in np.unique(channel):
        ref, t = (channel == c) & train & ~bad, (channel == c) & test
        if not t.any():
            continue
        shape = Shape(x[ref], FROZEN_FEATURES)
        own = shape.score(x[ref], FROZEN_COMBINE, leave_one_out=True)
        score[t] = shape.score(x[t], FROZEN_COMBINE) / np.median(own)  # comparable between channels
        alarm[t] = score[t] > np.quantile(own, 0.95) / np.median(own)
        v = np.concatenate(list(seg["values"][ref]))
        simple[t] = [np.abs(q - v.mean()).max() / v.std() for q in seg["values"][t]]
    y, s, g, a = bad[test], score[test], simple[test], alarm[test].astype(bool)
    rng, boot = np.random.default_rng(SEED), []
    while len(boot) < n_boot:
        i = rng.integers(0, len(y), len(y))
        if y[i].any():
            p = average_precision(y[i], s[i])
            boot.append((p, p - average_precision(y[i], g[i])))
    ci, diff = (np.percentile(np.array(boot)[:, k], [2.5, 97.5]).tolist() for k in (0, 1))
    tp, fp, fn = int((a & y).sum()), int((a & ~y).sum()), int((~a & y).sum())
    out = {"test_segments": len(y), "anomalous": int(y.sum()), "train_normal": int((train & ~bad).sum()),
           "auc_pr": average_precision(y, s), "auc_pr_ci95": ci, "auc_roc": roc_auc(y, s),
           "globalstd_auc_pr": average_precision(y, g), "minus_globalstd_ci95": diff,
           "alarms": {"precision": tp / max(tp + fp, 1), "recall": tp / (tp + fn), "f1": 2 * tp / (2 * tp + fp + fn),
                      "tp": tp, "fp": fp, "fn": fn}, "channels": {}}
    for c in np.unique(channel[test]):
        k = channel[test] == c
        out["channels"][str(c)] = {"segments": int(k.sum()), "anomalous": int(y[k].sum()),
                                   "auc_pr": average_precision(y[k], s[k]) if y[k].any() else None}
    out["pass"] = {"above_0.779": ci[0] > BAR, "beats_globalstd": diff[0] > 0}
    out["verdict"] = "PASS" if all(out["pass"].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="EXP-018: one-channel anomaly detection on OPS-SAT-AD.")
    ap.add_argument("--segments", type=Path, required=True)
    ap.add_argument("--json", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.json.exists():
        ap.error(f"{args.json} exists: this is run once")
    if hashlib.md5(args.segments.read_bytes()).hexdigest() != MD5:
        ap.error("the file is not OPS-SAT-AD v1's segments.csv (wrong md5)")
    r = run(flags(pd.read_csv(args.segments)))
    args.json.write_text(json.dumps(r, indent=1), encoding="utf-8")
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
