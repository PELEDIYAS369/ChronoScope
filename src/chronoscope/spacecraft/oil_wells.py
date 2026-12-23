"""
EXP-040: does the most similar fault at another oil well have the same kind? (3W dataset 2.0.0, github.com/petrobras/3W)

A fault's fingerprint is how far each channel went from its normal part just before, with the direction. Two faults are
compared with EXP-036's likeness. Only faults at other wells are looked at: most wells only ever had one kind of fault.

    python -m src.chronoscope.spacecraft.oil_wells --root "<3W>/dataset" --half practice
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from collections.abc import Callable
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.seen_before import similarity

# wells sorted by most frequent kind, then number, and dealt out in turn (from the file names alone)
PRACTICE = frozenset((2, 5, 6, 9, 10, 12, 14, 16, 19, 21, 23, 26, 28, 30, 32, 34, 36, 38, 40, 42))
KINDS = {1: "abrupt increase of BSW", 2: "spurious closure of DHSV", 3: "severe slugging", 4: "flow instability", 5: "rapid productivity loss",
         6: "quick restriction in PCK", 7: "scaling in PCK", 8: "hydrate in production line", 9: "hydrate in service line"}
MINUTE = 60
NORMAL, FAULT = 600, 3  # samples of normal and minutes of fault that a recording needs
FLOOR = 1e-3  # least SD, as a share of the median
CLOSE = 0.4
N_BOOT, SEED = 10_000, 40
SIMPLE = ("most common", "same channels", "same length")


def fault(path: Path) -> dict | None:
    """One recording's fault: kind, well, length in minutes and each channel's signed score. None if it does not count."""
    kind, well = int(path.parent.name), int(re.match(r"WELL-(\d+)_", path.name)[1])  # type: ignore[index]
    x = pd.read_parquet(path)
    label = x.pop("class").astype(float).to_numpy()
    x = x.drop(columns="state").astype(float)
    during = np.isin(label, (kind, 100 + kind))
    before = (label == 0) & (np.cumsum(during) == 0)
    minute = np.arange(len(x)) // MINUTE
    x = x[[c for c in x if x[c].notna().mean() > 0.5]].groupby(minute).mean()
    normal, bad = (x[pd.Series(m).groupby(minute).mean().to_numpy() > 0.5] for m in (before, during))
    if before.sum() < NORMAL or len(bad) < FAULT:
        return None
    return {"file": path.name, "kind": kind, "well": well, "minutes": len(bad), "channels": sorted(x), "scores": scores(normal, bad)}


def scores(normal: pd.DataFrame, bad: pd.DataFrame) -> dict[str, float]:
    """log10(1 + the largest distance from the normal median, in SDs), negative if that was downwards."""
    out = {}
    for c in normal:
        a, b = normal[c].dropna(), bad[c].dropna()
        if len(a) < 5 or b.empty:
            continue
        middle = a.median()
        z = ((b - middle) / max(a.std(), FLOOR * abs(middle), 1e-9)).to_numpy()
        far = z[np.abs(z).argmax()]
        out[c] = float(np.sign(far) * np.log10(1 + abs(far)))
    return out


def _nearest(likeness: np.ndarray, others: np.ndarray) -> int:
    return int(others[np.argmax(likeness[others])])


def compare(faults: list[dict], asked: Callable[[int], bool]) -> list[dict]:
    """For every fault at a well that is ``asked`` about: what each rule answers from the faults at the other wells."""
    names = sorted({c for f in faults for c in f["scores"]})
    x = np.array([[f["scores"].get(c, 0.0) for c in names] for f in faults])
    kind, well = np.array([f["kind"] for f in faults]), np.array([f["well"] for f in faults])
    length = np.log([f["minutes"] for f in faults])
    out = []
    for i, f in enumerate(faults):
        others = np.flatnonzero(well != well[i])
        if not asked(f["well"]) or not len(others):
            continue
        like = similarity(x[i], x, "shared")
        own = set(f["channels"])
        same = np.array([len(own & set(g["channels"])) / len(own | set(g["channels"])) for g in faults])
        pairs = Counter(k for k, _ in {(int(kind[j]), int(well[j])) for j in others})
        best = _nearest(like, others)
        out.append({"file": f["file"], "kind": f["kind"], "well": f["well"], "answerable": bool((kind[others] == kind[i]).any()),
                    "nearest": faults[best]["file"], "likeness": round(float(like[best]), 3), "nearest kind": int(kind[best]),
                    "most common": min(pairs, key=lambda k: (-pairs[k], k)), "same channels": int(kind[_nearest(same, others)]),
                    "same length": int(kind[_nearest(-np.abs(length - length[i]), others)])})
    return out


def table(rows: list[dict]) -> pd.DataFrame:
    """Share of right answers per well and kind, answerable faults only."""
    d = pd.DataFrame([{"well": r["well"], "kind": r["kind"], **{k: r[k] == r["kind"] for k in ("nearest kind", *SIMPLE)}}
                      for r in rows if r["answerable"]])
    return d.groupby(["well", "kind"]).mean().reset_index()


def gain(pairs: pd.DataFrame) -> float:
    return float(pairs["nearest kind"].mean() - max(pairs[k].mean() for k in SIMPLE))


def summary(rows: list[dict]) -> dict:
    pairs = table(rows)
    groups, rng = [g for _, g in pairs.groupby("well")], np.random.default_rng(SEED)
    boot = [gain(pd.concat([groups[i] for i in rng.integers(0, len(groups), len(groups))])) for _ in range(N_BOOT)]
    ci = [round(float(v), 3) for v in np.quantile(boot, [0.025, 0.975])]
    close = [r for r in rows if r["likeness"] >= CLOSE]
    right = sum(r["nearest kind"] == r["kind"] for r in close)
    plain = [r for r in rows if r["answerable"]]
    return {"faults": len(rows), "answerable": len(plain), "wells": len(groups), "pairs": len(pairs),
            "right": {k: round(float(pairs[k].mean()), 3) for k in ("nearest kind", *SIMPLE)},
            "right, every fault equal": {k: sum(r[k] == r["kind"] for r in plain) for k in ("nearest kind", *SIMPLE)},
            "by kind": {KINDS[int(k)]: [round(float(g["nearest kind"].mean()), 2), len(g)] for k, g in pairs.groupby("kind")},
            "gain": round(gain(pairs), 3), "ci": ci, "close": [right, len(close)],
            "pass": {"better than simple answers": ci[0] > 0, "close matches": bool(close) and right / len(close) >= 0.7 and len(close) / len(rows) >= 0.3}}


def run(root: Path, half: str, processes: int = 4) -> tuple[dict, list[dict]]:
    paths = sorted(p for k in KINDS for p in (root / str(k)).glob("WELL-*.parquet"))
    with Pool(processes) as pool:
        faults = [f for f in pool.map(fault, paths, chunksize=4) if f]
    rows = compare(faults, lambda well: (well in PRACTICE) == (half == "practice"))
    return summary(rows), rows


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-040: the most similar fault at another oil well.")
    p.add_argument("--root", type=Path, required=True, help="the dataset folder of the 3W repository")
    p.add_argument("--half", choices=["practice", "test"], required=True)
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    result, rows = run(a.root, a.half)
    print(json.dumps(result, indent=1))
    if a.out:
        a.out.write_text(json.dumps({"summary": result, "faults": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
