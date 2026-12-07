"""
Pool storm-vs-quiet reset rates over several satellites (DEC-017, EXP-011).

One satellite has too few resets during storms for a firm answer (EXP-009). A
naive pool would be biased: satellites differ in reset rate, and each one's rate
drifts over its mission while storms become more common towards solar maximum.
So storm and quiet time are compared only WITHIN a stratum (satellite x month).

Model: in stratum i the reset rate is r_i in quiet time and theta * r_i in
storms. Given the stratum's total n_i, the storm count is
Binomial(n_i, theta*e1 / (theta*e1 + e2)), which no longer depends on r_i. The sum
over strata has an exact distribution, giving an exact CI for theta.

HONEST LIMITS
- Resets come in bursts, which makes a Poisson interval too narrow. The
  ``decluster`` option keeps one reset per satellite per 24 h as a check.
- Only strata with both storm and quiet time and at least one reset inform theta.
- A gap counts as storm time if Kp reached the threshold anywhere in it (as in
  EXP-009), which pulls theta towards 1 for satellites with long gaps.

CLI:
    python -m src.chronoscope.spacecraft.storm_pool --config sats.json --kp kp_ap.parquet [--json out.json]

config: [{"name": "GRBAlpha", "hk": "x.parquet", "counter": "reset_count",
          "kind": "counter" | "uptime", "start": "2021-04-10", "end": null,
          "uptime_scale": 1.0, "max_jump": null, "skip_run_h": null}, ...]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import binom

from src.chronoscope.spacecraft.satnogs import _rate_ratio_ci, detect_resets, load_kp

MAX_GAP = pd.Timedelta(hours=12)


# --------------------------------------------------------------------------- #
# Per-satellite resets
# --------------------------------------------------------------------------- #


def clean_counter(s: pd.Series, max_jump: float | None = None) -> pd.Series:
    """Drop missing readings and, with max_jump, readings far from their 5-point rolling median."""
    s = s.dropna().astype(float).sort_index()
    if max_jump is not None and len(s) >= 5:
        med = s.rolling(5, center=True, min_periods=3).median()
        s = s[(s - med).abs() <= max_jump]
    return s


def uptime_to_counter(uptime: pd.Series, *, scale: float = 1.0,
                      tol: pd.Timedelta = pd.Timedelta(minutes=15),
                      skip_run_h: tuple[float, float] | None = None) -> pd.Series:
    """
    Turn an uptime clock (``scale`` seconds per unit) into a reset counter.

    Boot time = frame time - uptime. A reset is a boot time later than the current
    one by more than ``tol``; unlike "uptime dropped", this ignores frames that are
    slightly out of order. Two kinds of bad reading are not resets:
    - a lone reading whose neighbours agree with each other (corrupt frame);
    - a new uptime longer than the gap since the last reading: a real reboot in that
      gap cannot have run for longer, so the clock jumped.

    ``skip_run_h`` (low, high): do not count resets whose run length, in hours on the
    satellite's own clock, falls in this range (scheduled reboots).
    """
    up = uptime.dropna().astype(float).sort_index() * scale
    up = up[(up >= 0) & (up < 1e9)]  # 1e9 s = 32 years
    if len(up) >= 3:
        boot = pd.Series(up.index - pd.to_timedelta(up.to_numpy(), unit="s"))
        off = (boot - boot.shift()).abs() > tol
        lone = off & off.shift(-1, fill_value=False) & ((boot.shift(-1) - boot.shift()).abs() <= tol)
        up = up[~lone.to_numpy()]
    boot = up.index - pd.to_timedelta(up.to_numpy(), unit="s")
    count = np.zeros(len(up))
    n, prev = 0, None
    for i, b in enumerate(boot):
        if prev is None:
            prev = b
        elif b - prev > tol:
            run_h = (b - prev).total_seconds() / 3600 / scale
            timer = skip_run_h is not None and skip_run_h[0] <= run_h <= skip_run_h[1]
            if b >= up.index[i - 1] - tol and not timer:
                n += 1
            prev = b
        elif abs(b - prev) <= tol:
            prev = b  # follow slow clock drift
        count[i] = n
    return pd.Series(count, index=up.index, name=uptime.name)


def satellite_gaps(counter: pd.Series, kp: pd.Series, *, storm_kp: float, name: str = "sat",
                   max_gap: pd.Timedelta = MAX_GAP, decluster: bool = False) -> pd.DataFrame:
    """One row per usable gap between readings: sat, month, storm, hours, reset (0/1)."""
    s = counter.dropna()
    cols = ["sat", "month", "storm", "hours", "reset"]
    if len(s) < 2 or kp.empty:
        return pd.DataFrame(columns=cols)
    resets = detect_resets(s.to_frame("c"), uptime_cols=[], reset_cols=["c"])
    hit = np.zeros(len(s), dtype=bool)
    pos = {}
    for i, t in enumerate(s.index):
        pos[(s.index[i - 1], t)] = i
    last = None
    for a, b in zip(resets["t_prev"], resets["t"]):
        if decluster and last is not None and b - last < pd.Timedelta(hours=24):
            continue
        last = b
        hit[pos[(a, b)]] = True
    t0, t1 = s.index[:-1], s.index[1:]
    first = kp.index.searchsorted(t0, side="right") - 1
    stop = np.maximum(kp.index.searchsorted(t1, side="left"), first + 1)
    vals = kp.to_numpy()
    keep = ((t1 - t0) <= max_gap) & (first >= 0) & ((t1 - kp.index[-1]) <= pd.Timedelta(hours=3))
    rows = []
    for i in np.flatnonzero(keep):
        k = vals[first[i]:stop[i]]
        if np.isnan(k).all():
            continue
        rows.append((name, t0[i].strftime("%Y-%m"), bool(np.nanmax(k) >= storm_kp),
                     (t1[i] - t0[i]).total_seconds() / 3600, int(hit[i + 1])))
    return pd.DataFrame(rows, columns=cols)


# --------------------------------------------------------------------------- #
# Pooling
# --------------------------------------------------------------------------- #


def strata_table(gaps: pd.DataFrame, by: tuple[str, ...] = ("sat", "month")) -> pd.DataFrame:
    """Per stratum: storm/quiet resets (c1, c2) and hours (e1, e2)."""
    if gaps.empty:
        return pd.DataFrame(columns=[*by, "c1", "c2", "e1", "e2"])
    g = gaps.assign(c1=gaps["reset"].where(gaps["storm"], 0), c2=gaps["reset"].where(~gaps["storm"], 0),
                    e1=gaps["hours"].where(gaps["storm"], 0.0), e2=gaps["hours"].where(~gaps["storm"], 0.0))
    return g.groupby(list(by))[["c1", "c2", "e1", "e2"]].sum().reset_index()


def _sum_pmf(n: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Distribution of a sum of independent binomials."""
    pmf = np.array([1.0])
    for ni, pi in zip(n, p):
        pmf = np.convolve(pmf, binom.pmf(np.arange(ni + 1), ni, pi))
    return pmf


def pooled_rate_ratio(strata: pd.DataFrame, level: float = 0.95) -> dict:
    """Common storm/quiet rate ratio across strata: conditional MLE, exact CI, Mantel-Haenszel."""
    st = strata[(strata["e1"] > 0) & (strata["e2"] > 0) & (strata["c1"] + strata["c2"] > 0)]
    c1, c2 = st["c1"].to_numpy(dtype=int), st["c2"].to_numpy(dtype=int)
    e1, e2 = st["e1"].to_numpy(dtype=float), st["e2"].to_numpy(dtype=float)
    n, obs = c1 + c2, int(c1.sum())
    out = {"strata_informative": int(len(st)), "resets_informative": int(n.sum()), "storm_resets": obs,
           "storm_resets_expected": None, "ratio": None, "ci95": None, "mh_ratio": None}
    if not len(st):
        return out
    out["storm_resets_expected"] = float((n * e1 / (e1 + e2)).sum())

    def prob(log_t):
        # logistic form stays finite at extreme theta
        return 1 / (1 + np.exp(-(log_t + np.log(e1) - np.log(e2))))

    def mean_gap(x):
        return float((n * prob(x)).sum() - obs)

    def upper_tail(x):  # P(S >= obs)
        return float(_sum_pmf(n, prob(x))[obs:].sum())

    def lower_tail(x):  # P(S <= obs)
        return float(_sum_pmf(n, prob(x))[:obs + 1].sum())

    a, lim, total = (1 - level) / 2, 30.0, int(n.sum())
    out["ratio"] = 0.0 if obs == 0 else float("inf") if obs == total else float(np.exp(brentq(mean_gap, -lim, lim)))
    lo = 0.0 if obs == 0 else float(np.exp(brentq(lambda x: upper_tail(x) - a, -lim, lim)))
    hi = float("inf") if obs == total else float(np.exp(brentq(lambda x: lower_tail(x) - a, -lim, lim)))
    out["ci95"] = [lo, hi]
    den = float((c2 * e1 / (e1 + e2)).sum())
    out["mh_ratio"] = float((c1 * e2 / (e1 + e2)).sum()) / den if den > 0 else None
    return out


def crude(gaps: pd.DataFrame) -> dict:
    """Unstratified totals and rate ratio (the EXP-009 number)."""
    s, q = gaps[gaps["storm"].astype(bool)], gaps[~gaps["storm"].astype(bool)]
    c1, c2, e1, e2 = int(s["reset"].sum()), int(q["reset"].sum()), float(s["hours"].sum()), float(q["hours"].sum())
    ok = e1 > 0 and e2 > 0 and c2 > 0
    return {"resets_storm": c1, "resets_quiet": c2, "hours_storm": round(e1, 1), "hours_quiet": round(e2, 1),
            "ratio": (c1 / e1) / (c2 / e2) if ok else None,
            "ci95": list(_rate_ratio_ci(c1, e1, c2, e2)) if ok else None}


def load_counter(cfg: dict) -> pd.Series:
    """Counter series for one config entry (see module docstring)."""
    df = pd.read_parquet(cfg["hk"], columns=[cfg["counter"]])
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    s = df[cfg["counter"]].sort_index()
    if cfg.get("start"):
        s = s[s.index >= pd.Timestamp(cfg["start"], tz="UTC")]
    if cfg.get("end"):
        s = s[s.index < pd.Timestamp(cfg["end"], tz="UTC")]
    s = s.dropna()
    s = s[~s.index.duplicated(keep="first")]
    if cfg.get("kind", "counter") == "uptime":
        return uptime_to_counter(s, scale=cfg.get("uptime_scale", 1.0), skip_run_h=cfg.get("skip_run_h"))
    return clean_counter(s, cfg.get("max_jump"))


def analyze(counters: dict[str, pd.Series], kp: pd.Series, *, storm_kp: float, decluster: bool = False) -> dict:
    """Per-satellite and pooled results at one Kp threshold."""
    gaps = {n: satellite_gaps(s, kp, storm_kp=storm_kp, name=n, decluster=decluster) for n, s in counters.items()}
    frames = [g for g in gaps.values() if not g.empty]
    tables = {n: strata_table(g) for n, g in gaps.items() if not g.empty}
    pooled = strata_table(pd.concat(frames, ignore_index=True)) if frames else strata_table(pd.DataFrame())
    return {
        "storm_kp": storm_kp, "decluster": decluster,
        "satellites": {n: {"crude": crude(gaps[n]), "within_month": pooled_rate_ratio(t)} for n, t in tables.items()},
        "pooled": pooled_rate_ratio(pooled),
        "pooled_leave_one_out": {n: pooled_rate_ratio(pooled[pooled["sat"] != n]) for n in tables}
        if len(tables) > 1 else {},
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _fmt(d: dict) -> str:
    if d["ratio"] is None:
        return "n/a"
    return f"{d['ratio']:.2f} ({d['ci95'][0]:.2f}-{d['ci95'][1]:.2f})"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Pooled storm-vs-quiet reset rates over several satellites.")
    p.add_argument("--config", required=True, help="JSON list of satellites (see module docstring).")
    p.add_argument("--kp", required=True, help="labels/geomagnetic/kp_ap.parquet from the corpus")
    p.add_argument("--storm-kp", default="5,6", help="Comma-separated Kp thresholds (default 5,6).")
    p.add_argument("--json", default=None)
    args = p.parse_args(argv)
    cfgs = json.loads(Path(args.config).read_text(encoding="utf-8"))
    kp = load_kp(args.kp)
    counters = {c["name"]: load_counter(c) for c in cfgs}
    results = []
    for k in (float(x) for x in args.storm_kp.split(",")):
        for dec in (False, True):
            r = analyze(counters, kp, storm_kp=k, decluster=dec)
            results.append(r)
            print(f"== Kp >= {k:g}{' (one reset per 24 h)' if dec else ''}")
            for n, d in r["satellites"].items():
                c = d["crude"]
                print(f"  {n:<18} storm {c['resets_storm']}/{c['hours_storm']:g} h  quiet {c['resets_quiet']}/"
                      f"{c['hours_quiet']:g} h  crude {_fmt(c)}  within-month {_fmt(d['within_month'])}")
            q = r["pooled"]
            print(f"  POOLED {_fmt(q)}  storm resets {q['storm_resets']} vs expected {q['storm_resets_expected'] or 0:.1f}")
    if args.json:
        Path(args.json).write_text(json.dumps({"config": cfgs, "results": results}, indent=2), encoding="utf-8")
        print(f"saved -> {args.json}")


if __name__ == "__main__":
    main()
