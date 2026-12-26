"""
EXP-066: a trouble of hours or days, compared with the day just before it.

    python -m src.chronoscope.spacecraft.calm_before --root poudre --count   # how many can be used; no value is judged
    python -m src.chronoscope.spacecraft.calm_before --root poudre --json out.json   # run once

EXP-065 asked how rare the restlessness of a sensor is among months of storms and calm days. A sensor that becomes restless on a calm day
looks ordinary there. ``unrest`` asks instead: how many times more restless than on the day before is it, and how often was that so in the
past? It takes the place of ``restless`` in the sum of EXP-065 and counts three times.

Test data: the river of EXP-065 (doi 10.4211/hs.63ede02dd7da44a5a3040fd9ad14ab15, CC BY 4.0), years 2024 and 2025, 16 stations.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import long_troubles as river

BLOCK, BEFORE = pd.Timedelta("2h"), pd.Timedelta("1D")
WEIGHT = 3
LEAST = 1e-3  # standard deviations per sample: a channel that stands still is not infinitely calm

YEARS = (2024, 2025)
METHODS = ("new", "before", "now", "first two hours", "z of the mean", "largest z", "BARO")  # before: EXP-065; now: EXP-012
SIMPLE = river.SIMPLE
TO_BEAT, TO_BEAT_DAYS = 0.52, 0.35  # EXP-065, all troubles and those longer than two days


def _rarities(past: np.ndarray, now: np.ndarray) -> np.ndarray:
    """``short_faults.rarity`` of every row of ``now`` among the rows of ``past``, column by column."""
    past, out = np.sort(past, axis=0), np.zeros_like(now)
    for c, p in enumerate(past.T):
        above = len(p) - np.searchsorted(p, now[:, c], "left")
        out[:, c] = -np.log10((1 + above) / (1 + len(p))) + np.where(above == 0, np.log10(np.maximum(1, now[:, c] / max(p[-1], 1e-9))), 0)
    return out


def unrest(z: np.ndarray, a: int, step: pd.Timedelta, busy: np.ndarray | None = None) -> np.ndarray:
    """The mean step from sample to sample in every two hours of ``z[a:]``, as a multiple of that on the day before ``a``: how rare is it among
    the same multiples in the past? The mean over the whole trouble. ``busy``: samples of earlier events, which no past stretch may touch."""
    n, m = len(z) - a, max(1, int(BLOCK / step))
    m, day = min(m, n), min(max(4, int(BEFORE / step)), a // 3)
    s = river._sums(np.abs(np.diff(z, axis=0, prepend=z[:1])))
    i = np.arange(0, a - m + 1, max(1, m // 4))
    i = i[i >= day]
    if busy is not None:
        b = np.r_[0, np.cumsum(busy[:a])]
        i = i[b[i + m] == b[i - day]]
    if day < 1 or len(i) < river.FEWEST:
        return np.zeros(z.shape[1])
    now = np.arange(a, a + n - m + 1, m)
    past = ((s[i + m] - s[i]) / m + LEAST) / ((s[i] - s[i - day]) / day + LEAST)
    return _rarities(past, ((s[now + m] - s[now]) / m + LEAST) / ((s[a] - s[a - day]) / day + LEAST)).mean(axis=0)


def scored(x: np.ndarray, a: int, times: pd.DatetimeIndex) -> dict[str, np.ndarray]:
    """Every method's score per channel for the samples from ``a`` on."""
    out = river.scored(x, a, times)
    z = river.standard(pd.DataFrame(x).ffill().bfill().to_numpy(float), a)
    out["before"] = out["new"]
    out["new"] = out["now"] + out["first two hours"] + river.shifted(z, a) + WEIGHT * unrest(z, a, times[1] - times[0])
    return {m: out[m] for m in METHODS}


def one(job: dict) -> dict | None:
    return river.one(job, scored)


def run(root: Path, workers: int = 4, years: tuple[int, ...] = YEARS) -> dict:
    jobs = river.troubles(river.table(root, years)[1].to_numpy())
    with ProcessPoolExecutor(workers, initializer=river._open, initargs=(root, years)) as pool:
        rows = [r for r in pool.map(one, jobs, chunksize=2) if r]
    ahead = {m: river.lead(rows, m) for m in METHODS[1:]}
    out = {"in3": river.share(rows, methods=METHODS), "first": river.share(rows, "first", METHODS), "lead": ahead, "groups": river.groups(rows, METHODS)}
    days, cloudy = out["groups"]["longer than 2 days"], out["groups"].get("Turbidity", {})
    out["question 1"] = {"more than 52% of all": out["in3"]["new"] > TO_BEAT, "more than 35% beyond two days": days.get("new", 0) > TO_BEAT_DAYS,
                         "more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0}
    out["question 2"] = {"more often than the order of EXP-065": ahead["before"][0] > 0}
    out["question 3"] = {"turbidity more often than with BARO": cloudy.get("new", 0) > cloudy.get("BARO", 1)}
    for q in ("question 1", "question 2", "question 3"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    turbid = [r for r in rows if r["named"].endswith("/Turbidity")]
    out["turbidity, lead over BARO"] = river.lead(turbid, "BARO") if turbid else None
    return out | {"cases": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-066: which sensor failed for hours or days, compared with the day before?")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--count", action="store_true")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.json and a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    out = river.count(a.root, YEARS) if a.count else run(a.root)
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: x for k, x in out.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
