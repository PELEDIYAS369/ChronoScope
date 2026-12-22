"""
EXP-041: which control loop to check first in a fault of minutes, on a real test plant (HAI, github.com/icsdataset/hai).

CLI (``--data`` = a clone of the repository):
    python -m src.chronoscope.spacecraft.plant_attacks practice --data <hai> --json p.json   # HAI 20.07
    python -m src.chronoscope.spacecraft.plant_attacks test --data <hai> --json t.json       # HAI 21.03, run once
"""

from __future__ import annotations

import argparse
import json
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.short_faults import plant_score

SEED = 41
N_BOOT = 10_000
SD_MIN = 1e-6
TOLERANCE = pd.Timedelta(minutes=5)
METHODS = ("new", "S", "B")
MIN_RIGHT = 0.70

_BOILER = {"P1-PC": "P1_B2016 P1_PIT01 P1_PCV01D P1_PCV01Z P1_PCV02D P1_PCV02Z",
           "P1-LC": "P1_B3004 P1_LIT01 P1_LCV01D P1_LCV01Z",
           "P1-FC": "P1_B3005 P1_FT03 P1_FT03Z P1_FCV03D P1_FCV03Z"}
LOOPS = {
    "20.07": {**_BOILER, "P2-SC": "P2_SD01 P2_SIT01", "P3-LC": "P3_LH P3_LL P3_LCP01D P3_LCV01D P3_LT01"},
    "21.03": {**_BOILER, "P2-SC": "P2_ASD P2_MSD P2_CO_rpm P2_SIT01 P2_SIT02",
              "P2-TC": "P2_VTR01 P2_VTR02 P2_VTR03 P2_VTR04 P2_RTR P2_Emerg P2_TripEx P2_SIT01 P2_VXT02 P2_VXT03 "
                       "P2_VYT02 P2_VYT03",
              "P3-LC": "P3_LH P3_LL P3_LCP01D P3_LCV01D P3_LIT01"},
}
LOOPS = {v: {k: frozenset(c.split()) for k, c in loops.items()} for v, loops in LOOPS.items()}

# The manual's timetables: start, then "loop: points" per tampered loop. The manual's point names are turned into the files'.
TIMETABLE = {
    "20.07": """
2019-10-29 13:40 P1-LC: P1_B3004 P1_LIT01
2019-10-29 14:35 P1-LC: P1_LCV01D
2019-10-29 15:45 P1-LC: P1_LCV01D P1_LIT01
2019-10-29 16:30 P1-FC: P1_B3005
2019-10-30 08:50 P1-LC: P1_B3004
2019-10-30 09:40 P1-PC: P1_B2016
2019-10-30 10:35 P1-PC: P1_B2016 P1_PIT01
2019-10-30 11:37 P1-PC: P1_PCV01D
2019-10-30 12:30 P1-PC: P1_PCV01D P1_PIT01
2019-10-30 14:30 P2-SC: P2_SD01 P2_SIT01
2019-10-30 15:35 P3-LC: P3_LH P3_LCP01D
2019-10-30 16:33 P3-LC: P3_LL P3_LCV01D
2019-10-31 08:42 P2-SC: P2_SD01
2019-10-31 10:30 P2-SC: P2_SD01 P2_SIT01; P1-PC: P1_B2016 P1_PIT01
2019-10-31 11:33 P2-SC: P2_SD01; P1-PC: P1_PCV01D
2019-10-31 13:25 P2-SC: P2_SD01 P2_SIT01
2019-10-31 14:30 P2-SC: P2_SD01 P2_SIT01; P1-LC: P1_LCV01D P1_LIT01
2019-10-31 15:41 P2-SC: P2_SD01; P1-FC: P1_B3005
2019-10-31 16:29 P3-LC: P3_LH P3_LCP01D; P1-PC: P1_B2016
2019-11-01 09:29 P3-LC: P3_LH P3_LCP01D; P1-LC: P1_B3004 P1_LIT01
2019-11-01 10:41 P3-LC: P3_LH P3_LCP01D; P1-LC: P1_LCV01D
2019-11-01 11:23 P3-LC: P3_LH P3_LCP01D
2019-11-01 12:31 P1-LC: P1_B3004; P1-FC: P1_B3005 P1_FT03
2019-11-01 13:41 P1-PC: P1_PCV01D; P1-FC: P1_B3005 P1_FT03
2019-11-01 14:23 P1-PC: P1_B2016
2019-11-01 15:31 P1-PC: P1_B2016 P1_PIT01; P1-FC: P1_B3005
2019-11-01 16:18 P1-FC: P1_B3005 P1_FT03
2019-11-01 17:20 P3-LC: P3_LL P3_LCV01D; P1-PC: P1_B2016 P1_PIT01
2019-11-04 15:31 P1-PC: P1_B2016; P1-FC: P1_B3005
2019-11-04 17:20 P3-LC: P3_LL P3_LCV01D; P1-PC: P1_B2016
2019-11-05 09:30 P3-LC: P3_LL P3_LCV01D; P1-LC: P1_LCV01D
2019-11-05 10:20 P3-LC: P3_LL P3_LCV01D; P1-FC: P1_B3005
2019-11-05 11:23 P2-SC: P2_SD01
2019-11-05 12:30 P2-SC: P2_SD01; P3-LC: P3_LL P3_LCV01D
2019-11-05 14:45 P2-SC: P2_SD01; P1-LC: P1_B3004
2019-11-05 16:20 P1-LC: P1_B3004; P1-PC: P1_B2016
2019-11-05 17:23 P1-LC: P1_LCV01D
2019-11-06 08:58 P1-LC: P1_LCV01D; P1-PC: P1_PCV01D
""",
    "21.03": """
2020-07-07 15:35 P1-PC: P1_B2016
2020-07-07 17:28 P1-FC: P1_B3005
2020-07-07 18:59 P1-LC: P1_LCV01D
2020-07-07 20:21 P2-SC: P2_CO_rpm
2020-07-07 21:03 P2-SC: P2_ASD
2020-07-09 15:47 P2-TC: P2_VTR02
2020-07-09 17:38 P1-PC: P1_B2016 P1_PIT01
2020-07-09 18:59 P1-LC: P1_LCV01D
2020-07-09 20:10 P1-FC: P1_B3005 P1_FT03
2020-07-09 21:15 P1-PC: P1_B2016
2020-07-09 23:02 P1-FC: P1_FCV03D P1_FT03
2020-07-10 01:08 P2-TC: P2_VTR01
2020-07-10 01:33 P1-LC: P1_B3004 P1_LIT01
2020-07-10 03:03 P1-LC: P1_B3004
2020-07-10 05:29 P1-PC: P1_PCV01D P1_PIT01
2020-07-10 07:51 P2-SC: P2_ASD
2020-07-10 09:13 P2-SC: P2_ASD P2_SIT01
2020-07-10 10:49 P1-LC: P1_LCV01D P1_LIT01
2020-07-10 12:51 P1-PC: P1_PCV01D
2020-07-10 15:11 P2-SC: P2_CO_rpm P2_SIT01
2020-07-10 15:40 P1-FC: P1_FCV03D
2020-07-10 16:22 P2-TC: P2_RTR
2020-07-10 18:21 P1-FC: P1_FCV03D
2020-07-10 21:25 P3-LC: P3_LCP01D
2020-07-10 22:56 P3-LC: P3_LCV01D
2020-07-13 13:51 P1-LC: P1_LCV01D; P1-FC: P1_B3005
2020-07-13 15:21 P1-PC: P1_B2016 P1_PIT01; P1-FC: P1_B3005
2020-07-13 18:11 P1-PC: P1_PCV01D; P1-LC: P1_LCV01D
2020-07-13 20:53 P2-SC: P2_ASD; P2-TC: P2_VTR01
2020-07-13 21:23 P2-SC: P2_CO_rpm; P2-TC: P2_VTR02
2020-07-13 23:55 P1-PC: P1_B2016; P2-SC: P2_ASD
2020-07-14 01:51 P1-FC: P1_FCV03D; P2-TC: P2_VTR01
2020-07-14 03:53 P1-LC: P1_LCV01D P1_LIT01; P2-SC: P2_ASD
2020-07-28 12:43 P1-PC: P1_PCV01D; P1-LC: P1_B3004 P1_LIT01
2020-07-28 13:45 P1-FC: P1_B3005 P1_FT03; P3-LC: P3_LCV01D
2020-07-28 15:57 P1-LC: P1_B3004 P1_LIT01; P3-LC: P3_LCV01D
2020-07-28 17:45 P2-SC: P2_CO_rpm P2_SIT01; P1-LC: P1_LCV01D P1_LIT01
2020-07-28 20:47 P2-SC: P2_ASD; P3-LC: P3_LCV01D
2020-07-30 11:16 P1-PC: P1_PCV01D; P2-TC: P2_VTR02
2020-07-30 13:30 P1-FC: P1_FCV03D P1_FT03; P2-SC: P2_CO_rpm
2020-07-30 16:05 P1-LC: P1_B3004 P1_LIT01; P2-SC: P2_CO_rpm
2020-07-30 17:45 P1-FC: P1_FCV03D; P3-LC: P3_LCV01D
2020-07-30 18:38 P1-LC: P1_B3004; P2-SC: P2_ASD
2020-07-30 20:42 P2-SC: P2_CO_rpm P2_SIT01; P3-LC: P3_LCV01D
2020-07-30 23:13 P2-SC: P2_ASD; P2-TC: P2_VTR01
2020-07-31 01:15 P1-FC: P1_FCV03D; P1-LC: P1_LCV01D
2020-07-31 02:01 P1-PC: P1_B2016 P1_PCV01D
2020-07-31 09:54 P1-LC: P1_B3004 P1_LCV01D P1_LIT01
2020-07-31 10:40 P2-TC: P2_RTR; P3-LC: P3_LCV01D
2020-07-31 11:21 P1-FC: P1_B3005 P1_FCV03D P1_FT03
""",
}


@dataclass
class Attack:
    start: pd.Timestamp  # the manual's, to the minute
    loops: tuple[str, ...]
    points: frozenset[str]
    rows: tuple[int, int] | None = None  # first and last labelled row in its recording


@dataclass
class Recording:
    """Values in time order, ending with a test file; ``labelled`` marks every attack in it."""

    name: str
    channels: list[str]
    values: np.ndarray
    times: pd.DatetimeIndex
    labelled: np.ndarray
    attacks: list[Attack] = field(default_factory=list)


def timetable(version: str) -> list[Attack]:
    out = []
    for line in TIMETABLE[version].strip().splitlines():
        parts = [p.split(":") for p in line[17:].split(";")]
        out.append(Attack(pd.Timestamp(line[:16]), tuple(p[0].strip() for p in parts),
                          frozenset(w for p in parts for w in p[1].split())))
    return out


def runs(label: np.ndarray) -> list[tuple[int, int]]:
    """First and last row of every unbroken run of ones."""
    d = np.diff(np.r_[0, (np.asarray(label) > 0).astype(int), 0])
    return list(zip(np.flatnonzero(d == 1).tolist(), (np.flatnonzero(d == -1) - 1).tolist()))


def match(found: list[tuple[int, int]], times: pd.DatetimeIndex, attacks: list[Attack]) -> list[Attack]:
    """Attacks with the labelled run that starts nearest to the manual's time, at most TOLERANCE away; each run once."""
    out, left = [], list(found)
    for a in attacks:
        near = [(abs(times[i] - a.start), (i, j)) for i, j in left if abs(times[i] - a.start) <= TOLERANCE]
        if near:
            rows = min(near)[1]
            left.remove(rows)
            out.append(Attack(a.start, a.loops, a.points, rows))
    return out


def read(path: Path) -> pd.DataFrame:
    with pd.io.common.get_handle(path, "r", compression="gzip") as h:
        sep = ";" if ";" in h.handle.readline() else ","
    df = pd.read_csv(path, sep=sep)
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time")))
    return df


def recording(root: str, version: str, name: str) -> Recording:
    """20.07: all four files in time order. 21.03: the normal files, then the test file ``name``, put end to end."""
    folder, attacks = Path(root) / f"hai-{version}", timetable(version)
    names = ["train1", "test1", "train2", "test2"] if version == "20.07" else ["train1", "train2", "train3", name]
    parts = [read(folder / f"{n}.csv.gz") for n in names]
    df = pd.concat(parts)
    if version == "20.07":
        times = df.index
    else:  # the test file keeps its own times, the normal files are moved to end where it starts
        times = parts[-1].index[0] + pd.to_timedelta(np.arange(len(df)) - (len(df) - len(parts[-1])), unit="s")
    return _recording(name, df, times, attacks)


def _recording(name: str, df: pd.DataFrame, times: pd.DatetimeIndex, attacks: list[Attack]) -> Recording:
    label = df["attack"].to_numpy() > 0
    values = df.drop(columns=[c for c in df if c.startswith("attack")])
    return Recording(name, list(values), values.to_numpy(float), pd.DatetimeIndex(times), label,
                     match(runs(label), pd.DatetimeIndex(times), attacks))


def z_score(v: np.ndarray, a: int, b: int, known: np.ndarray) -> float:
    past = v[:a][~known[:a]]
    return float(np.abs(v[a:b] - past.mean()).max() / max(past.std(), SD_MIN))


def simple_scores(r: Recording) -> dict[str, np.ndarray]:
    """(attacks, channels) for the new score and the z-score."""
    out = {m: np.zeros((len(r.attacks), len(r.channels))) for m in ("new", "B")}
    for c in range(len(r.channels)):
        v = r.values[:, c].copy()
        for e, x in enumerate(r.attacks):
            a, b = x.rows[0], x.rows[1] + 1
            out["new"][e, c] = plant_score(v, a, b, r.labelled)
            out["B"][e, c] = z_score(v, a, b, r.labelled)
    return out


def shipped_scores(r: Recording) -> np.ndarray:
    """``pilot rank`` as shipped; a channel it does not rank comes last."""
    from src.chronoscope.pilot.ranking import rank
    from src.chronoscope.pilot.store import Store

    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder, create=True)
        store.meta["known_events"] = [[str(r.times[i]), str(r.times[j])] for i, j in runs(r.labelled)]
        store.append({c: pd.Series(r.values[:, k], index=r.times) for k, c in enumerate(r.channels)})
        out = []
        for x in r.attacks:
            got = {q.channel: q.score for q in rank(store, r.times[x.rows[0]], r.times[x.rows[1]], compare=False).ranked}
            out.append([got.get(c, -np.inf) for c in r.channels])
    return np.array(out).reshape(len(r.attacks), len(r.channels))


def judge(r: Recording, scores: dict[str, np.ndarray], loops: dict[str, frozenset], rng: np.random.Generator) -> list[dict]:
    rows = []
    for e, x in enumerate(r.attacks):
        inside = frozenset().union(*(loops[k] for k in x.loops)) & set(r.channels)
        tie, n = rng.permutation(len(r.channels)), len(r.channels)
        row = {"recording": r.name, "start": str(r.times[x.rows[0]]), "seconds": x.rows[1] - x.rows[0] + 1,
               "loops": list(x.loops), "points": sorted(x.points), "chance": len(inside) / n}
        for m, s in scores.items():
            top = [r.channels[i] for i in np.lexsort((tie, -s[e]))[:3]]
            row[m] = {"top3": top, "first": top[0] in inside, "in3": bool(inside & set(top)), "point3": bool(x.points & set(top))}
        rows.append(row)
    return rows


def lead(rows: list[dict], m: str, seed: int = SEED, n: int = N_BOOT) -> tuple[float, float, float]:
    """Right-first share of the new score minus method ``m``'s, with its 95% CI over attacks."""
    d = np.array([float(r["new"]["first"]) - float(r[m]["first"]) for r in rows])
    i = np.random.default_rng(seed).integers(0, len(d), (n, len(d)))
    lo, hi = np.percentile(d[i].mean(axis=1), [2.5, 97.5])
    return float(d.mean()), float(lo), float(hi)


def summary(rows: list[dict]) -> dict:
    out: dict = {"attacks": len(rows), "chance_first": float(np.mean([r["chance"] for r in rows]))}
    one = [r for r in rows if len(r["loops"]) == 1]
    for m in METHODS:
        out[m] = {k: sum(r[m][k] for r in rows) for k in ("first", "in3", "point3")}
        out[m]["first_one_loop"] = f"{sum(r[m]['first'] for r in one)}/{len(one)}"
    out["new_minus_S"], out["new_minus_B"] = lead(rows, "S"), lead(rows, "B")
    out["pass"] = {"beats shipped": out["new_minus_S"][1] > 0, "beats z-score": out["new_minus_B"][1] > 0,
                   "right for 70%": out["new"]["first"] >= MIN_RIGHT * len(rows)}
    out["verdict"] = "PASS" if all(out["pass"].values()) else "FAIL"
    return out


def _score(job: tuple[str, str, str, str]) -> dict:
    """One recording and one kind of score; the worker reads the files itself, to keep memory low."""
    root, version, name, kind = job
    r = recording(root, version, name)
    scores = {"S": shipped_scores(r)} if kind == "S" else simple_scores(r)
    r.values, r.labelled = np.empty((0, 0)), np.empty(0)
    return {"recording": r, "scores": scores}


def run(root: str, version: str, workers: int = 2) -> dict:
    names = ["all"] if version == "20.07" else [f"test{k}" for k in range(1, 6)]
    jobs = [(root, version, n, k) for n in names for k in ("S", "simple")]
    if workers:
        with ProcessPoolExecutor(workers, max_tasks_per_child=1) as ex:
            got = list(ex.map(_score, jobs))
    else:
        got = [_score(j) for j in jobs]
    rows, rng = [], np.random.default_rng(SEED)
    for s, simple in zip(got[::2], got[1::2]):
        rows += judge(simple["recording"], {**simple["scores"], **s["scores"]}, LOOPS[version], rng)
    return {"version": version, "unmatched": len(timetable(version)) - len(rows), **summary(rows), "rows": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-041: short-fault ranking on the HAI test plant.")
    p.add_argument("part", choices=["practice", "test"])
    p.add_argument("--data", required=True)
    p.add_argument("--json", required=True)
    args = p.parse_args(argv)
    if Path(args.json).exists():
        p.error(f"{args.json} exists: the test is run once")
    out = run(args.data, "20.07" if args.part == "practice" else "21.03")
    Path(args.json).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
