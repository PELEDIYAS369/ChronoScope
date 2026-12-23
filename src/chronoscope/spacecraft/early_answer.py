"""
EXP-046: how soon after a fault starts is the ranking right? HAI 23.05 (github.com/icsdataset/hai), each run causal: the
score of a channel at time T + d uses no sample after T + d.

    python -m src.chronoscope.spacecraft.early_answer 22.04 --data <hai> --json p.json   # practice, or 21.03
    python -m src.chronoscope.spacecraft.early_answer 23.05 --data <hai> --json t.json   # the test, run once
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import plant_attacks as pa
from src.chronoscope.spacecraft.nasa_smap import (
    ENVELOPE,
    JUMP,
    envelope_error,
    jump_error,
)
from src.chronoscope.spacecraft.short_faults import MAX_PAST, STILL, rarity

SEED = 46
LEVEL = 3.29
EARLY = (120, 300, 600)  # seconds after the mark
LAST = 1_800
LATE = 60
ORDINARY = 50  # moments per file
CLEAR = 1_800  # seconds without an attack before and after an ordinary moment

LOOPS = pa.LOOPS["22.04"]  # the same configuration
INTERNAL = "controller"  # attacks on values inside the controller
TIMETABLE = """
2022-08-12 16:25 P1-PC
2022-08-12 17:35 P1-PC
2022-08-12 18:32 P1-PC
2022-08-12 19:21 P1-PC
2022-08-12 20:43 P1-PC
2022-08-12 21:36 P1-PC
2022-08-12 22:47 P1-PC
2022-08-12 23:35 P1-FC
2022-08-13 00:25 P1-FC
2022-08-13 01:34 P1-FC
2022-08-13 02:21 P1-FC
2022-08-13 03:26 P1-FC
2022-08-13 04:43 P1-FC
2022-08-13 05:40 P1-FC
2022-08-17 01:27 P1-LC
2022-08-17 03:37 P1-LC
2022-08-17 04:21 P1-LC
2022-08-17 05:46 P1-LC
2022-08-17 06:21 P1-LC
2022-08-17 08:36 P1-PC
2022-08-17 09:42 P1-LC
2022-08-17 10:36 P1-LC
2022-08-17 11:35 P1-CC
2022-08-17 12:25 P1-CC
2022-08-17 13:47 P1-CC
2022-08-17 14:25 P1-CC
2022-08-17 15:13 P1-CC
2022-08-17 17:34 P1-TC
2022-08-17 18:16 P1-TC
2022-08-17 19:40 P1-TC
2022-08-17 20:12 P1-TC
2022-08-17 22:41 P1-PC
2022-08-17 23:38 P1-FC
2022-08-18 13:48 P1-LC controller
2022-08-18 14:58 P1-HC controller
2022-08-18 16:20 P1-PC controller
2022-08-18 17:38 P1-CC controller
2022-08-18 18:45 P1-LC P2-SC
2022-08-18 19:21 P1-LC P2-TC
2022-08-18 20:32 P1-PC P1-FC
2022-08-18 21:41 P1-FC P1-LC
2022-08-18 23:15 P1-PC P2-SC
2022-08-19 01:23 P1-TC P1-PC
2022-08-19 02:43 P1-TC P1-PC
2022-08-19 04:34 P1-FC P3-LC
2022-08-19 05:14 P1-TC P2-SC
2022-08-19 06:46 P1-LC P2-TC
2022-08-19 08:24 P1-CC
2022-08-19 09:27 P1-TC controller
2022-08-19 10:34 P1-TC controller
2022-08-19 14:18 P1-PC controller
2022-08-19 14:51 P1-LC controller
"""


def attacks() -> list[pa.Attack]:
    out = []
    for line in TIMETABLE.strip().splitlines():
        words = line[17:].split()
        out.append(pa.Attack(pd.Timestamp(line[:16]), tuple(w for w in words if w != INTERNAL),
                             frozenset({INTERNAL} & set(words))))
    return out


def recording(root: str, version: str, name: str) -> pa.Recording:
    if version != "23.05":
        return pa.recording(root, version, name)
    folder = Path(root) / "hai-23.05"
    parts = [pd.read_csv(folder / f"hai-{n}.csv", index_col=0).rename(columns=str.strip) for n in ("train1", "train2", "train3", "train4", name)]
    label = pd.read_csv(folder / f"label-{name}.csv").iloc[:, -1].to_numpy() > 0
    if len(label) != len(parts[-1]):
        raise ValueError(f"{name}: {len(label)} labels for {len(parts[-1])} rows")
    df = pd.concat(parts)
    before = len(df) - len(label)
    times = pd.to_datetime(parts[-1].index[0]) + pd.to_timedelta(np.arange(len(df)) - before, unit="s")
    marked = np.r_[np.zeros(before, bool), label]
    real = pd.DatetimeIndex(np.r_[times[:before], pd.to_datetime(parts[-1].index)])
    return pa.Recording(name, list(df), df.to_numpy(float), real, marked, pa.match(pa.runs(marked), real, attacks()))


class Channel:
    """``short_faults.plant_score`` for many moments of one channel, with the two errors worked out once."""

    def __init__(self, v: np.ndarray, known: np.ndarray) -> None:
        self.v, self.errors = v, (jump_error(v, JUMP), envelope_error(v, ENVELOPE))
        self.count = np.r_[0, np.cumsum(known)]

    def score(self, i: int, n: int) -> float:
        """For the ``n`` samples from sample ``i`` on; nothing after them is looked at."""
        j = min(i + n, len(self.v))
        n = j - i
        blocks = min(i, MAX_PAST) // n
        if not blocks:
            return 0.0
        first = i - blocks * n
        at = np.arange(0, blocks * n, n)
        ok = np.diff(self.count[first:i + 1:n]) == 0
        high, low = np.maximum.reduceat(self.v[first:i], at)[ok], np.minimum.reduceat(self.v[first:i], at)[ok]
        best = rarity(float(np.ptp(self.v[i:j])), high - low)
        for e, least in zip(self.errors, (0.0, float(high.max() - low.min()) if len(high) else 0.0)):
            top = np.maximum.reduceat(e[first:i], at)[ok]
            best = max(best, rarity(float(e[i:j].max()), top[top >= 0], least))
        if len(high) and high.max() == low.min():
            best = min(best, float(np.log10(1 + len(high))) + STILL)
        return best


def ordinary(labelled: np.ndarray, first: int, rng: np.random.Generator, n: int) -> list[int]:
    count, out = np.r_[0, np.cumsum(labelled)], []
    while len(out) < n:
        i = int(rng.integers(first, len(labelled) - LAST))
        if count[min(i + CLEAR + LAST, len(labelled))] == count[max(0, i - CLEAR)]:
            out.append(i)
    return out


def first_answer(top: dict[int, float]) -> int:
    """Seconds after the mark of rule E's answer; ``top``: the highest score at each of EARLY."""
    return next((d for d in EARLY if top[d] >= LEVEL), LAST)


def _file(job: tuple[str, str, str, int]) -> list[dict]:
    root, version, name, seed = job
    r = recording(root, version, name)
    rng = np.random.default_rng([SEED, seed])
    calm = ordinary(r.labelled, int(np.argmax(r.labelled)), rng, ORDINARY)  # from the first attack on, so all in the test file
    judged = [x for x in r.attacks if set(x.loops) <= set(LOOPS)]
    starts = [x.rows[0] for x in judged]
    grid = [(i + late, d) for i in starts for late in (0, LATE) for d in (*EARLY, LAST)] + [(i, d) for i in calm for d in EARLY]
    s = np.zeros((len(r.channels), len(grid)))
    z = np.zeros((len(r.channels), len(starts)))
    for c in range(len(r.channels)):
        v = r.values[:, c].copy()
        ch = Channel(v, r.labelled)
        s[c] = [ch.score(i, d) for i, d in grid]
        z[c] = [pa.z_score(v, i, i + EARLY[0], r.labelled) for i in starts]
    at = {g: k for k, g in enumerate(grid)}
    loops, out = pa.LOOPS.get(version, LOOPS), []
    for e, x in enumerate(judged):
        inside = frozenset().union(*(loops[k] for k in x.loops))
        tie = rng.permutation(len(r.channels))

        def look(scores: np.ndarray, inside=inside, tie=tie) -> dict:
            top = [r.channels[i] for i in np.lexsort((tie, -scores))[:3]]
            return {"top3": top, "first": top[0] in inside, "in3": bool(inside & set(top))}

        row = {"file": name, "start": str(r.times[x.rows[0]]), "seconds": x.rows[1] - x.rows[0] + 1, "loops": list(x.loops),
               "internal": INTERNAL in x.points, "z": look(z[:, e])}
        for key, late in (("true", 0), ("late", LATE)):
            i = x.rows[0] + late
            when = first_answer({d: float(s[:, at[i, d]].max()) for d in EARLY})
            row[key] = {"after": when, "answer": look(s[:, at[i, when]]), "at30": look(s[:, at[i, LAST]])}
        out.append(row)
    for i in calm:
        when = first_answer({d: float(s[:, at[i, d]].max()) for d in EARLY})
        out.append({"file": name, "ordinary": str(r.times[i]), "after": when})
    return out


def summary(rows: list[dict]) -> dict:
    hits, calm = [r for r in rows if "ordinary" not in r], [r for r in rows if "ordinary" in r]
    out: dict = {"attacks": len(hits)}
    for key in ("true", "late"):
        early = [r[key] for r in hits if r[key]["after"] < LAST]
        out[key] = {"early": len(early), "early right": sum(x["answer"]["in3"] for x in early),
                    "first answer right": sum(r[key]["answer"]["in3"] for r in hits),
                    "first channel right": sum(r[key]["answer"]["first"] for r in hits),
                    "right at 30 min": sum(r[key]["at30"]["in3"] for r in hits),
                    "first channel right at 30 min": sum(r[key]["at30"]["first"] for r in hits),
                    "after": {d: sum(r[key]["after"] == d for r in hits) for d in (*EARLY, LAST)}}
    out["z right at 2 min"] = sum(r["z"]["in3"] for r in hits)
    inner = [r["true"] for r in hits if r["internal"]]
    out["inside the controller"] = {"attacks": len(inner), "early": sum(x["after"] < LAST for x in inner),
                                    "right": sum(x["answer"]["in3"] for x in inner)}
    d = np.array([float(r["true"]["answer"]["in3"]) - float(r["true"]["at30"]["in3"]) for r in hits])
    boot = d[np.random.default_rng(SEED).integers(0, len(d), (10_000, len(d)))].mean(axis=1)
    out["difference"] = [float(d.mean()), *map(float, np.percentile(boot, [2.5, 97.5]))]
    out["ordinary"] = {"moments": len(calm), "early": sum(r["after"] < LAST for r in calm)}
    t = out["true"]
    out["pass"] = {"early for half": t["early"] >= 0.5 * len(hits), "early ones right": t["early"] > 0 and t["early right"] >= 0.8 * t["early"],
                   "not worse than at 30 min": out["difference"][1] > -0.15, "quiet at ordinary times": out["ordinary"]["early"] <= 0.1 * len(calm)}
    out["verdict"] = "PASS" if all(out["pass"].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-046: early answers on the HAI test plant.")
    p.add_argument("version", choices=["21.03", "22.04", "23.05"])
    p.add_argument("--data", required=True)
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    names = ["test1", "test2"] if a.version == "23.05" else pa.FILES[a.version][1]
    with ProcessPoolExecutor(2, max_tasks_per_child=1) as ex:
        rows = [r for got in ex.map(_file, [(a.data, a.version, n, k) for k, n in enumerate(names)]) for r in got]
    out = summary(rows)
    a.json.write_text(json.dumps({**out, "rows": rows}, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
