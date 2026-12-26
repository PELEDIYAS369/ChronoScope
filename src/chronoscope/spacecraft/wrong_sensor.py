"""
EXP-062: a sensor shows a wrong but steady value. Does the ranking name it?

    python -m src.chronoscope.spacecraft.wrong_sensor --root edeniss2020 --part practice
    python -m src.chronoscope.spacecraft.wrong_sensor --root edeniss2020 --part test --json out.json   # run once

EDEN ISS (zenodo 11485183, CC BY 4.0, German Aerospace Center): 97 sensors of a greenhouse for space missions, run in Antarctica in 2020,
a value every 5 minutes. Every sensor is broken for two hours in four ways, each at a random moment. The rest stays as recorded.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import unexplained
from src.chronoscope.spacecraft.plant_troubles import baro
from src.chronoscope.spacecraft.short_faults import plant_score

STEP = pd.Timedelta("5min")
EVENT = 24  # samples: two hours
PAST = 60 * 288  # samples: 60 days
PARTS = {"practice": ("2020-03-01", "2020-07-01"), "test": ("2020-07-01", "2020-12-31")}  # the moments of the faults
FAULTS = ("shift", "drift", "stuck", "noise")
STEADY = ("shift", "drift")
SIZE = 1.0  # standard deviations of the channel in its past
METHODS = ("new", "now", "before", "level alone", "z of the mean", "largest z", "BARO")
SIMPLE = ("z of the mean", "largest z", "BARO")
BEST_SO_FAR = 0.64  # EXP-059
FLAG = 3.29
MORE_FLAGS = 0.05
SEED, TIES = 62, 100


def table(root: Path) -> pd.DataFrame:
    """All sensors side by side; a value that is missing is the last one before it."""
    out = {}
    for p in sorted(root.glob("*/*.csv")):
        d = pd.read_csv(p, usecols=[0, 1])
        s = pd.Series(pd.to_numeric(d.iloc[:, 1], errors="coerce").to_numpy(float), pd.to_datetime(d.iloc[:, 0]).dt.round(STEP))
        out[f"{p.parent.name}/{p.stem}"] = s[~s.index.duplicated(keep="last")]
    return pd.DataFrame(out).asfreq(STEP).ffill()


def broken(x: np.ndarray, kind: str, size: float, rng: np.random.Generator) -> np.ndarray:
    """The last EVENT samples of ``x`` as a failed sensor would show them; ``size`` in the sensor's unit."""
    x = x.copy()
    if kind == "stuck":
        x[-EVENT:] = x[-EVENT - 1]
    elif kind == "noise":
        x[-EVENT:] += rng.normal(0, size, EVENT)
    else:
        x[-EVENT:] += rng.choice([-1.0, 1.0]) * size * (1.0 if kind == "shift" else np.arange(1, EVENT + 1) / EVENT)
    return x


def scored(v: np.ndarray) -> dict[str, np.ndarray]:
    """Every method's score per channel for the last EVENT samples."""
    b, a = len(v), len(v) - EVENT
    avoid, past, now = np.zeros(b, dtype=bool), v[:a], v[a:]
    alone = np.array([plant_score(v[:, c], a, b, avoid) for c in range(v.shape[1])])
    shipped = unexplained.order(unexplained.scores(v, a, b, avoid), alone)
    level = unexplained.levels(v, a, b, avoid)
    mean, sd = past.mean(0), np.maximum(past.std(0), 1e-9)
    return {"new": np.maximum(shipped, level), "now": shipped, "before": alone, "level alone": level,
            "z of the mean": np.abs(now.mean(0) - mean) / sd, "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(past, now)}


_data: list = []


def _open(root: Path) -> None:
    d = table(root)
    _data[:] = [d.index, d.to_numpy(float), list(d)]


def one(job: tuple) -> dict | None:
    """One fault, or with kind "none" an ordinary moment."""
    end, c, kind, seed, size = job
    index, values, names = _data
    v = values[end - PAST - EVENT:end]
    keep = np.isfinite(v).all(0) & (np.ptp(v[:-EVENT], axis=0) > 0)
    row = {"start": str(index[end - EVENT]), "channel": names[c], "kind": kind}
    if kind != "none" and not keep[c]:
        return None
    if kind != "none":
        v = v.copy()
        v[:, c] = broken(v[:, c], kind, size * v[:-EVENT, c].std(), np.random.default_rng(seed))
    s = scored(v[:, keep])
    good, rng = np.flatnonzero(keep) == c, np.random.default_rng(seed)
    for m, x in s.items():
        top = np.array([good[np.lexsort((rng.permutation(len(x)), -x))[:3]] for _ in range(TIES)])
        row[m] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "top": float(x.max()),
                  "names": [names[i] for i in np.flatnonzero(keep)[np.argsort(-x, kind="stable")[:3]]]}
    return row | {"channels": int(keep.sum())}


def share(rows: list[dict], what: str = "in3") -> dict[str, float]:
    return {m: float(np.mean([r[m][what] for r in rows])) for m in METHODS} if rows else {}


def lead(rows: list[dict], other: str, draws: int = 10_000) -> list[float]:
    """The lead of ``new`` in the first three, 2.5%, middle and 97.5%, with whole days drawn."""
    d = pd.Series([r["new"]["in3"] - r[other]["in3"] for r in rows])
    days = d.groupby([r["start"][:10] for r in rows]).agg(["sum", "size"]).to_numpy()
    total = days[np.random.default_rng(SEED).integers(0, len(days), (draws, len(days)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def run(root: Path, part: str, size: float = SIZE, repeats: int = 2, workers: int = 4) -> dict:
    d = table(root)
    lo, hi = (int(d.index.searchsorted(pd.Timestamp(t))) for t in PARTS[part])
    lo, rng = max(lo, PAST), np.random.default_rng(SEED)
    jobs = [(c, k) for c in range(d.shape[1]) for k in FAULTS] * repeats
    ends = rng.integers(lo + EVENT, min(hi, len(d)), len(jobs) + 200)
    jobs = [(int(e), c, k, SEED + i, size) for i, (e, (c, k)) in enumerate(zip(ends, [*jobs, *[(0, "none")] * 200], strict=True))]
    with ProcessPoolExecutor(workers, initializer=_open, initargs=(root,)) as pool:
        rows = [r for r in pool.map(one, jobs, chunksize=4) if r]
    quiet, rows = [r for r in rows if r["kind"] == "none"], [r for r in rows if r["kind"] != "none"]
    ahead = {m: lead(rows, m) for m in ("now", *SIMPLE)}
    flags = {m: float(np.mean([r[m]["top"] >= FLAG for r in quiet])) for m in ("new", "now", "before")}
    out = {"part": part, "size": size, "faults": len(rows), "left out": len(FAULTS) * d.shape[1] * repeats - len(rows), "in3": share(rows), "first": share(rows, "first"),
           "by kind": {k: share([r for r in rows if r["kind"] == k]) for k in FAULTS},
           "by group": {g: {"faults": len(p)} | share(p) for g in sorted({r["channel"].split("/")[0] for r in rows}) for p in [[r for r in rows if r["channel"].startswith(g + "/")]]},
           "lead": ahead, "lead, steady faults": lead([r for r in rows if r["kind"] in STEADY], "now"), "ordinary moments with a flag": flags}
    out["question 1"] = {"first three at least as often as the best so far": out["in3"]["new"] >= BEST_SO_FAR}
    out["question 2"] = {"more often than the order now": ahead["now"][0] > 0, "more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0,
                         "ordinary moments are not flagged more": flags["new"] <= flags["now"] + MORE_FLAGS}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out | {"cases": rows, "quiet": quiet}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-062: which sensor shows a wrong value?")
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--part", required=True, choices=list(PARTS))
    p.add_argument("--size", type=float, default=SIZE)
    p.add_argument("--repeats", type=int, default=2, help="how often each of the 388 faults is made (default 2)")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.part == "test" and (not a.json or a.json.exists()):
        p.error("--json names a new file: the test is run once")
    out = run(a.root, a.part, a.size, a.repeats)
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("cases", "quiet")}, indent=1))


if __name__ == "__main__":
    main()
