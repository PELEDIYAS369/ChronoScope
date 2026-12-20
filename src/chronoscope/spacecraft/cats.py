"""
EXP-032: root cause ranking and live alerts on the CATS simulated system (Solenix, Zenodo 8338435, CC BY 4.0).

Test A: every fault is ranked by the pilot's ``rank`` exactly as shipped (EXP-012's frozen method on 5-minute bins),
from a pilot store holding the 10 telemetry channels. Baseline B ranks by the largest |value - mean| / SD inside the
fault, against the first million (nominal) rows. Scored against the root cause channel in ``metadata.csv``.

Test B: EXP-031's jump + envelope rarity (no shape score), frozen on SMAP and MSL, against a k-SD threshold. The
reference is the first million rows; the rest is run live; the system alerts when any channel does.

CLI:
    python -m src.chronoscope.spacecraft.cats store --data data.parquet --store <dir>
    python -m src.chronoscope.spacecraft.cats rank --store <dir> --data data.parquet --meta metadata.csv --json a.json
    python -m src.chronoscope.spacecraft.cats alerts --data data.parquet --meta metadata.csv --json b.json
``rank`` and ``alerts`` refuse to run if their output file exists (run once).
"""

from __future__ import annotations

import argparse
import ast
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import nasa_smap as ns
from src.chronoscope.spacecraft.detect import corrected_f, intervals

TELEMETRY = ("bed1", "bed2", "bfo1", "bfo2", "bso1", "bso2", "bso3", "ced1", "cfo1", "cso1")
NOMINAL_ROWS = 1_000_000
BASELINE_DAYS = 14
SD_MIN = 1e-6
T_FROZEN = 6.0  # jump + envelope rarity, frozen on SMAP and MSL after EXP-031
K_FROZEN = 7.0  # threshold, frozen the same way
SEED = 32
N_BOOT = 10_000


@dataclass
class Fault:
    start: pd.Timestamp
    end: pd.Timestamp
    root: str
    affected: list[str]
    category: int


def read_faults(path: str) -> list[Fault]:
    m = pd.read_csv(path)
    return [Fault(pd.Timestamp(r.start_time, tz="UTC"), pd.Timestamp(r.end_time, tz="UTC"), r.root_cause,
                  list(ast.literal_eval(r.affected)), int(r.category)) for r in m.itertuples()]


def read_data(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path, columns=list(TELEMETRY))
    idx = pd.DatetimeIndex(df.index)
    df.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return df


def _refuse_if_exists(path: str) -> Path:
    p = Path(path)
    if p.exists():
        raise SystemExit(f"{p} exists: the test is run once")
    return p


# --------------------------------------------------------------------------- #
# Test A: ranking
# --------------------------------------------------------------------------- #


def build_store(df: pd.DataFrame, root: str) -> None:
    from src.chronoscope.pilot.store import Store

    store = Store(root, create=True)
    with store.writer():
        for c in df.columns:  # the store keeps UTC times without a zone, as ingest does
            store.append({c: df[c].tz_convert("UTC").tz_localize(None)})


def baseline_order(df: pd.DataFrame, f: Fault, mean: pd.Series, sd: pd.Series) -> list[str]:
    w = df.loc[f.start:f.end]
    z = ((w - mean).abs() / sd.clip(lower=SD_MIN)).max()
    return list(z.sort_values(ascending=False, kind="stable").index)


def onset_order(ranked) -> list[str]:
    """Flagged channels by their first unusual 5-minute bin (earliest first), then by score."""
    flagged = [r for r in ranked if r.flagged and r.onset is not None]
    return [r.channel for r in sorted(flagged, key=lambda r: (r.onset, -r.score))]


def hit_rates(orders: list[list[str]], faults: list[Fault]) -> dict:
    def rate(ok):
        return float(np.mean(ok))

    return {"root_top1": rate([o[:1] == [f.root] for o, f in zip(orders, faults)]),
            "root_top3": rate([f.root in o[:3] for o, f in zip(orders, faults)]),
            "root_or_affected_top1": rate([bool(o[:1]) and o[0] in [f.root, *f.affected] for o, f in zip(orders, faults)]),
            "root_or_affected_top3": rate([bool({f.root, *f.affected} & set(o[:3])) for o, f in zip(orders, faults)]),
            "affected_top1": rate([bool(o[:1]) and o[0] in f.affected for o, f in zip(orders, faults)])}


def paired_ci(a: np.ndarray, b: np.ndarray, n: int = N_BOOT, seed: int = SEED) -> list[float]:
    idx = np.random.default_rng(seed).integers(0, len(a), size=(n, len(a)))
    d = a[idx].mean(1) - b[idx].mean(1)
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))]


def test_rank(store_dir: str, df: pd.DataFrame, faults: list[Fault]) -> dict:
    from src.chronoscope.pilot.ranking import rank
    from src.chronoscope.pilot.store import Store

    store = Store(store_dir)
    nominal = df.iloc[:NOMINAL_ROWS]
    mean, sd = nominal.mean(), nominal.std(ddof=0)
    cs, bs, hint, flagged_root, rows = [], [], [], [], []
    for f in faults:
        r = rank(store, f.start, f.end, baseline_days=BASELINE_DAYS)
        order = [x.channel for x in r.ranked]
        cs.append(order)
        bs.append(baseline_order(df, f, mean, sd))
        hint.append(onset_order(r.ranked))
        flagged_root.append(any(x.channel == f.root and x.flagged for x in r.ranked))
        rows.append({"start": str(f.start), "root": f.root, "affected": f.affected, "category": f.category,
                     "chronoscope": order[:3], "baseline": bs[-1][:3], "hint": hint[-1][:3]})
    a = np.array([o[:1] == [f.root] for o, f in zip(cs, faults)], float)
    b = np.array([o[:1] == [f.root] for o, f in zip(bs, faults)], float)
    out = {"faults": len(faults), "chronoscope": hit_rates(cs, faults), "baseline": hit_rates(bs, faults),
           "hint_onset_order": hit_rates(hint, faults), "root_flagged": float(np.mean(flagged_root)),
           "root_top1_diff_ci": paired_ci(a, b), "chance_top1": 1 / len(TELEMETRY)}
    cats = {}
    for f, x, y in zip(faults, a, b):
        e = cats.setdefault(f.category, {"faults": 0, "chronoscope": 0, "baseline": 0})
        e["faults"] += 1
        e["chronoscope"] += int(x)
        e["baseline"] += int(y)
    out["by_category"] = dict(sorted(cats.items()))
    out["pass"] = {"rule1_top1_ci_above_0": out["root_top1_diff_ci"][0] > 0,
                   "rule2_top3_half": out["chronoscope"]["root_top3"] >= 0.5}
    out["pass"]["all"] = all(out["pass"].values())
    out["per_fault"] = rows
    return out


# --------------------------------------------------------------------------- #
# Test B: live alerts
# --------------------------------------------------------------------------- #


def system_triggers(df: pd.DataFrame, t: float = T_FROZEN, k: float = K_FROZEN) -> tuple[np.ndarray, np.ndarray]:
    """Method and threshold triggers on rows NOMINAL_ROWS.. (any channel), each step using past values only."""
    n = len(df) - NOMINAL_ROWS
    m, b = np.zeros(n, bool), np.zeros(n, bool)
    for c in df.columns:
        x = df[c].to_numpy(float)
        for err in (ns.jump_error(x), ns.envelope_error(x)):
            ref = np.sort(err[:NOMINAL_ROWS][err[:NOMINAL_ROWS] >= 0])
            if len(ref):
                m |= ns.rarities(err[NOMINAL_ROWS:], ref) >= t
        mu, sd = x[:NOMINAL_ROWS].mean(), max(x[:NOMINAL_ROWS].std(), SD_MIN)
        b |= np.abs(x[NOMINAL_ROWS:] - mu) / sd > k
    return m, b


def day_counts(trig: np.ndarray, faults: list[tuple[int, int]], day: np.ndarray, merge: int = ns.MERGE) -> dict:
    """Per-day counts (by start) of faults found, faults, false alerts, unlabelled steps and quiet ones."""
    n, nd = len(trig), int(day.max()) + 1
    iv = intervals(trig, merge)
    alarm = np.zeros(n + 1, int)
    np.add.at(alarm, iv[:, 0], 1)
    np.add.at(alarm, iv[:, 1] + 1, -1)
    alarm = np.cumsum(alarm)[:n] > 0
    lab = np.zeros(n + 1, int)
    for a, b in faults:
        lab[a] += 1
        lab[b + 1] -= 1
    labelled = np.cumsum(lab)[:n] > 0
    cl = np.r_[0, np.cumsum(labelled)]
    false = iv[cl[iv[:, 1] + 1] == cl[iv[:, 0]], 0]
    ca = np.r_[0, np.cumsum(alarm)]
    found = np.array([ca[b + 1] > ca[a] for a, b in faults], bool)
    starts = np.array([a for a, _ in faults], int)
    return {"tp": np.bincount(day[starts[found]], minlength=nd), "n": np.bincount(day[starts], minlength=nd),
            "fp": np.bincount(day[false], minlength=nd), "free": np.bincount(day[~labelled], minlength=nd),
            "quiet": np.bincount(day[~labelled & ~alarm], minlength=nd), "found": found}


def _f(c: dict) -> dict:
    s = {k: int(c[k].sum()) for k in ("tp", "n", "fp", "free", "quiet")}
    tnr = s["quiet"] / s["free"] if s["free"] else 1.0
    p = s["tp"] / (s["tp"] + s["fp"]) * tnr if s["tp"] + s["fp"] else 0.0
    return {"found": s["tp"], "faults": s["n"], "false_alerts": s["fp"], "tnr": tnr, "precision": p,
            "recall": s["tp"] / s["n"] if s["n"] else 0.0, "f": float(corrected_f(s["tp"], s["n"], s["fp"], tnr))}


def day_ci(x: dict, y: dict, n: int = N_BOOT, seed: int = SEED) -> list[float]:
    nd = len(x["n"])
    idx = np.random.default_rng(seed).integers(0, nd, size=(n, nd))

    def f(c):
        s = {k: c[k][idx].sum(1).astype(float) for k in ("tp", "n", "fp", "free", "quiet")}
        tnr = np.divide(s["quiet"], s["free"], out=np.ones(n), where=s["free"] > 0)
        return corrected_f(s["tp"], s["n"], s["fp"], tnr)

    d = f(x) - f(y)
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))]


def test_alerts(df: pd.DataFrame, faults: list[Fault]) -> dict:
    t = df.index[NOMINAL_ROWS:]
    rows = [(int(t.searchsorted(f.start)), int(t.searchsorted(f.end, "right")) - 1) for f in faults]
    day = np.asarray((t - t[0].floor("D")).days)
    m, b = system_triggers(df)
    cm, cb = day_counts(m, rows, day), day_counts(b, rows, day)
    out = {"settings": {"T": T_FROZEN, "k": K_FROZEN}, "method": _f(cm), "threshold": _f(cb),
           "f_diff_ci": day_ci(cm, cb), "days": int(day.max()) + 1,
           "found_by_method_only": int((cm["found"] & ~cb["found"]).sum()),
           "found_by_threshold_only": int((cb["found"] & ~cm["found"]).sum())}
    out["pass"] = {"rule1_f_ci_above_0": out["f_diff_ci"][0] > 0,
                   "rule2_half_found": out["method"]["found"] * 2 >= out["method"]["faults"]}
    out["pass"]["all"] = all(out["pass"].values())
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("store")
    s.add_argument("--data", required=True)
    s.add_argument("--store", required=True)
    r = sub.add_parser("rank")
    r.add_argument("--store", required=True)
    for p in (r, sub.add_parser("alerts")):
        p.add_argument("--data", required=True)
        p.add_argument("--meta", required=True)
        p.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "store":
        build_store(read_data(a.data), a.store)
        return
    out = _refuse_if_exists(a.json)
    df, faults = read_data(a.data), read_faults(a.meta)
    res = test_rank(a.store, df, faults) if a.cmd == "rank" else test_alerts(df, faults)
    out.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: v for k, v in res.items() if k != "per_fault"}, indent=1, default=str))


if __name__ == "__main__":
    main()
