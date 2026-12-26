"""
EXP-063: a real sensor fails by itself, often by standing still. Does the ranking name it?

    python -m src.chronoscope.spacecraft.stuck_sensor --root LRO_data --part practice
    python -m src.chronoscope.spacecraft.stuck_sensor --root LRO_data --part test --json out.json   # run once

Logan River Observatory (github.com/AmberSJones/pyhydroqc, BSD 3-Clause; Jones et al. 2022, doi 10.1016/j.envsoft.2022.105364): six
stations along a river in Utah with six sensors each, a value every 15 minutes. Technicians went through every sensor's record with the
field notes and marked what is wrong. Few of these troubles are a sensor that stands still for two hours, so the same data are also used
with freezes put in: at an ordinary moment one sensor keeps its last value for two hours.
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

STATIONS = ("FranklinBasin", "TonyGrove", "WaterLab", "MainStreet", "Mendon", "BlackSmithFork")
SENSORS = ("temp", "cond", "ph", "do", "turb", "stage")
STEP = pd.Timedelta("15min")
SHORTEST, LONGEST = 4, 8  # samples: a mark of at least an hour; its first two hours are looked at
PAST = 60 * 96  # samples: 60 days
APART = 96  # samples: a mark that begins within a day of the last one on the same sensor is the same trouble
HELD = 0.1  # a channel with more of its past missing is left out
CHANNELS = 15  # with only a few channels the first three are right by themselves
PARTS = {"practice": ("2014-01-01", "2017-01-01"), "test": ("2017-01-01", "2021-01-01")}
METHODS = ("new", "now", "stillness alone", "z of the mean", "largest z", "BARO")
SIMPLE = ("z of the mean", "largest z", "BARO")
FLAG, MORE_FLAGS, WORSE = 3.29, 0.02, 0.02
SEED, TIES, QUIET, REPEATS = 63, 100, 300, 5
BEST_STUCK, BEST_NATURAL, BEST_STAGED = 0.37, 0.64, 0.73  # EXP-062 for stuck sensors, EXP-059, EXP-062 for all staged faults


def table(root: Path, first: str, last: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The values as they came from the sensors, and what the technicians marked. Nothing after ``last`` is kept."""
    values, marks = {}, {}
    for station in STATIONS:
        parts = [pd.read_csv(p, low_memory=False) for p in sorted(root.glob(f"{station}20[0-9][0-9].csv"))]
        d = pd.concat(parts)
        d.index = pd.to_datetime(d["datetime"], format="ISO8601").dt.round(STEP)
        d = d[~d.index.duplicated(keep="last")].sort_index()
        for s in SENSORS:
            x = pd.to_numeric(d[s], errors="coerce")
            values[f"{station}/{s}"], marks[f"{station}/{s}"] = x.where(x > -9000), d[f"{s}_qual"].notna()
    index = pd.date_range(pd.Timestamp(first) - PAST * STEP, pd.Timestamp(last), freq=STEP, inclusive="left")
    return pd.DataFrame(values).reindex(index), pd.DataFrame(marks).reindex(index).fillna(False).astype(bool)


def troubles(v: pd.DataFrame, marked: pd.DataFrame) -> list[tuple[int, int, int]]:
    """(start, end, channel) of every mark that is on one sensor of its station only, with the values that this sensor gave."""
    out, m, x = [], marked.to_numpy(), v.to_numpy()
    for c, name in enumerate(v):
        same = [i for i, n in enumerate(v) if n != name and n.split("/")[0] == name.split("/")[0]]
        edge = np.flatnonzero(np.diff(np.r_[False, m[:, c], False].astype(int))).reshape(-1, 2)
        last = -APART
        for a, b in edge:
            new, last = a - last >= APART, b
            e = min(b, a + LONGEST)
            if new and a >= PAST and b - a >= SHORTEST and np.isfinite(x[a:e, c]).all() and not m[a:e, same].any():
                out.append((int(a), int(e), c))
    return sorted(out)


def scored(v: np.ndarray, a: int) -> dict[str, np.ndarray]:
    """Every method's score per channel for the samples from ``a`` on."""
    b, avoid, past, now = len(v), np.zeros(len(v), dtype=bool), v[:a], v[a:]
    alone = np.array([plant_score(v[:, c], a, b, avoid) for c in range(v.shape[1])])
    shipped = np.maximum(unexplained.order(unexplained.scores(v, a, b, avoid), alone), unexplained.levels(v, a, b, avoid))
    still = unexplained.stillness(v, a, b, avoid)
    mean, sd = past.mean(0), np.maximum(past.std(0), 1e-9)
    return {"new": np.maximum(shipped, still), "now": shipped, "stillness alone": still, "z of the mean": np.abs(now.mean(0) - mean) / sd,
            "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(past, now)}


_data: list = []


def _open(root: Path, part: str) -> None:
    v, marked = table(root, *PARTS[part])
    _data[:] = [v, marked]


def one(job: tuple) -> dict | None:
    """One trouble, a freeze put in, or with channel -1 an ordinary moment. Other channels that are marked or silent at the time are left out."""
    a, e, c, *staged = job
    v, marked = _data
    x, m = v.to_numpy()[a - PAST:e].copy(), marked.to_numpy()[a:e]
    keep = np.isfinite(x[PAST:]).all(0) & (np.isnan(x[:PAST]).mean(0) <= HELD) & ~m.any(0)
    if c >= 0:
        keep[c] = np.isnan(x[:PAST, c]).mean() <= HELD
        if not keep[c]:
            return None
    if staged:
        if not np.isfinite(x[PAST - 1, c]):
            return None
        x[PAST:, c] = x[PAST - 1, c]
    x = pd.DataFrame(x[:, keep]).ffill().bfill().to_numpy()
    moves = np.ptp(x[:PAST], axis=0) > 0
    keep[np.flatnonzero(keep)[~moves]] = False
    x, good, rng = x[:, moves], np.flatnonzero(keep) == c, np.random.default_rng(SEED + a)
    if x.shape[1] < CHANNELS or c >= 0 and not good.any():
        return None
    row = {"start": str(v.index[a]), "channel": v.columns[c] if c >= 0 else None, "samples": e - a, "channels": int(keep.sum()),
           "kind": "none" if c < 0 else "staged" if staged else "stuck" if np.ptp(x[PAST:, good]) == 0 else "other"}
    for method, s in scored(x, PAST).items():
        top = np.array([good[np.lexsort((rng.permutation(len(s)), -s))[:3]] for _ in range(TIES)])
        row[method] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "top": float(s.max()),
                       "names": [v.columns[i] for i in np.flatnonzero(keep)[np.argsort(-s, kind="stable")[:3]]]}
    return row


def share(rows: list[dict], what: str = "in3") -> dict[str, float]:
    chance = {"chance": float(np.mean([(3 if what == "in3" else 1) / r["channels"] for r in rows]))} if rows else {}
    return {m: float(np.mean([r[m][what] for r in rows])) for m in METHODS} | chance if rows else {}


def lead(rows: list[dict], other: str, draws: int = 10_000) -> list[float]:
    """The lead of ``new`` in the first three, 2.5%, middle and 97.5%, with whole weeks drawn."""
    d = pd.Series([r["new"]["in3"] - r[other]["in3"] for r in rows])
    weeks = d.groupby(pd.to_datetime([r["start"] for r in rows]).to_period("W")).agg(["sum", "size"]).to_numpy()
    total = weeks[np.random.default_rng(SEED).integers(0, len(weeks), (draws, len(weeks)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def quiet_moments(v: pd.DataFrame, marked: pd.DataFrame) -> list[tuple[int, int, int]]:
    """Moments at which enough channels send and nothing is marked anywhere, nor in the day before and after."""
    near = marked.any(axis=1).astype(int).rolling(2 * APART + LONGEST, min_periods=1, center=True).max().to_numpy() > 0
    free = np.flatnonzero(~near[: len(near) - LONGEST])
    sends = v.notna().sum(axis=1).to_numpy() >= CHANNELS
    free = free[(free >= PAST) & sends[free]]
    pick = np.random.default_rng(SEED).choice(free, min(QUIET, len(free)), replace=False)
    return [(int(a), int(a) + LONGEST, -1) for a in np.sort(pick)]


def run(root: Path, part: str, workers: int = 4) -> dict:
    v, marked = table(root, *PARTS[part])
    calm = quiet_moments(v, marked)
    pick = np.random.default_rng(SEED).integers(len(calm), size=v.shape[1] * REPEATS)
    jobs = troubles(v, marked) + calm + [(*calm[k][:2], i % v.shape[1], True) for i, k in enumerate(pick)]
    with ProcessPoolExecutor(workers, initializer=_open, initargs=(root, part)) as pool:
        rows = [r for r in pool.map(one, jobs, chunksize=4) if r]
    quiet, staged = [r for r in rows if r["kind"] == "none"], [r for r in rows if r["kind"] == "staged"]
    rows = [r for r in rows if r["kind"] not in ("none", "staged")]
    stuck, other = [r for r in rows if r["kind"] == "stuck"], [r for r in rows if r["kind"] == "other"]
    flags = {m: float(np.mean([r[m]["top"] >= FLAG for r in quiet])) for m in ("new", "now")} if quiet else {}
    frozen, all_of_them = ({m: lead(x, m) for m in ("now", *SIMPLE)} for x in (staged, rows))
    out = {"part": part, "troubles": len(rows), "of these stuck": len(stuck), "freezes put in": len(staged), "ordinary moments": len(quiet),
           "channels": float(np.median([r["channels"] for r in rows])),
           "in3": {"troubles": share(rows), "of these stuck": share(stuck), "others": share(other), "freezes put in": share(staged)},
           "first": {"troubles": share(rows, "first"), "of these stuck": share(stuck, "first"), "freezes put in": share(staged, "first")},
           "troubles by sensor": {s: {"troubles": len(p)} | share(p) for s in SENSORS for p in [[r for r in rows if r["channel"].endswith("/" + s)]]},
           "freezes by sensor": {s: {"freezes": len(p)} | share(p) for s in SENSORS for p in [[r for r in staged if r["channel"].endswith("/" + s)]]},
           "lead, freezes": frozen, "lead, troubles": all_of_them, "ordinary moments with a flag": flags,
           "troubles: at least as often as staged faults of all kinds before": share(rows)["new"] >= BEST_STAGED}
    out["question 1"] = {"freezes: more often than the best so far": share(staged)["new"] > BEST_STUCK, "freezes: more often than the order now": frozen["now"][0] > 0,
                         "freezes: more often than every simple method": min(frozen[m][0] for m in SIMPLE) > 0}
    out["question 2"] = {"troubles: at least as often as the best so far": share(rows)["new"] >= BEST_NATURAL,
                         "troubles: not worse than the order now": all_of_them["now"][0] > -WORSE,
                         "troubles: more often than every simple method": min(all_of_them[m][0] for m in SIMPLE) > 0,
                         "ordinary moments are not flagged more": flags["new"] <= flags["now"] + MORE_FLAGS}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out | {"cases": rows, "quiet": quiet}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-063: which sensor failed?")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--part", choices=PARTS, default="practice")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    out = run(a.root, a.part)
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: x for k, x in out.items() if k not in ("cases", "quiet")}, indent=1))


if __name__ == "__main__":
    main()
