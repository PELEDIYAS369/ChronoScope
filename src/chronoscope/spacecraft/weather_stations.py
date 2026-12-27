"""
EXP-071: a sensor fails for at most two hours. Which one? Weather and river stations that were not used before.

    python -m src.chronoscope.spacecraft.weather_stations --root logan --count                 # how many can be used; no reading is judged
    python -m src.chronoscope.spacecraft.weather_stations --root logan --json now.json         # run once
    PYTHONPATH=v0.4.0 python src/chronoscope/spacecraft/weather_stations.py --root logan --json v040.json   # the same with an older version
    python -m src.chronoscope.spacecraft.weather_stations --verdict now.json v040.json v030.json v020.json

Data: Logan River Observatory, Utah (hydroshare.org, resource def147fa06de4c67810586d45337b413, CC BY 4.0): four weather stations and several river,
spring and canal stations, a value every 15 minutes since 2014. Technicians went through every sensor's record and marked what is wrong, with a reason.
The six river stations of EXP-063 are not among them. ``--root`` holds raw/<station>/*.csv, what the sensors sent, and qc/<station>/*.csv, the marks;
the corrected values in the latter are not read.

The method is called as a team would call it, ``rank(store, start, end)``. Only ``rank`` and ``baro`` come from the version under test.
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from itertools import islice
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.ranking import rank
from src.chronoscope.spacecraft.plant_troubles import baro

STEP = pd.Timedelta("15min")
DAY = 96  # samples
PASTS = (120 * DAY, 60 * DAY, 30 * DAY)  # the longest one in which the sensor was there
FAILED = ("SM", "S", "LI")  # sensor malfunction, suspicious values, values replaced by a straight line
FINE = ("", "ZERO")  # ZERO: a light sensor's small values at night, set to zero
SHORTEST, LONGEST = 2, 9  # samples: at most two hours from the first to the last
SAME, APART = DAY // 4, DAY  # marks less than six hours apart are one trouble; a day without a mark must come before the next
FEW = 3  # sensors of one station marked at the same time; more is the station, not a sensor
GAPS, CHANNELS = 0.2, 15
# worked out from other sensors, or the largest of the values that another channel is the mean of
DERIVED = r"(Discharge|Evapotrans|ODO_Local|ODO_Sat|WindSp_Max|Stage$)"
SIMPLE = ("z of the mean", "largest z", "BARO")
SEED, TIES = 71, 100


def _read(path: Path, **kw) -> pd.DataFrame:
    with path.open(encoding="utf-8", errors="replace") as f:
        head = next((i for i, line in enumerate(f) if line.strip() and not line.lstrip('"').startswith("#")), None)
    if head is None:
        return pd.DataFrame()
    d = pd.read_csv(path, skiprows=head, low_memory=False, encoding_errors="replace", **kw)
    d.index = pd.DatetimeIndex(pd.to_datetime(d["DateTimeUTC"], errors="coerce")).round(STEP)
    return d[d.index.notna()].loc[lambda x: ~x.index.duplicated()]


def station(root: Path, name: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """What the sensors of a station sent, and the technicians' marks."""
    marks: dict[str, pd.Series] = {}
    for p in sorted((root / "qc" / name).glob("*.csv")):
        variable = re.sub(r"_SourceID_.*", "", p.stem).removeprefix(name + "_")
        if not re.match(DERIVED, variable):
            q = _read(p, usecols=["DateTimeUTC", "QualifierCode"])["QualifierCode"].fillna("").astype(str).str.strip()
            marks[variable] = q if variable not in marks else marks[variable].combine_first(q)
    raw = [d for p in sorted((root / "raw" / name).glob("*.csv")) if len(d := _read(p))]
    if not raw or not marks:
        return pd.DataFrame(), pd.DataFrame()
    d = pd.concat(raw)
    d = d[~d.index.duplicated()].sort_index()
    have = [c for c in marks if c in d]
    v = d[have].apply(pd.to_numeric, errors="coerce").astype(float)
    v = v.where(v > -6999)  # what the loggers write when there is no value
    m = pd.DataFrame({c: marks[c] for c in have}).reindex(v.index)  # nan: after the last year that a technician has looked at
    v = v.where(m.notna())
    v.columns = m.columns = [f"{name}/{c}" for c in have]
    return v, m.fillna("")


def table(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    parts = [station(root, p.name) for p in sorted((root / "qc").iterdir())]
    v, m = (pd.concat([p[k] for p in parts if len(p[k])], axis=1).sort_index() for k in (0, 1))
    at = pd.date_range(v.index[0], v.index[-1], freq=STEP)
    return v.reindex(at), m.reindex(at).fillna("")


def troubles(v: pd.DataFrame, m: pd.DataFrame, failed: tuple = FAILED, shortest: int = SHORTEST) -> list[dict]:
    """Every short trouble: first and last sample, and the sensors of the station that are marked as failed in it. Only whether a value is there is looked at."""
    failed, there = m.isin(failed).to_numpy(), v.notna().to_numpy()
    marked = ~m.isin(FINE).to_numpy()
    place = np.array([c.split("/")[0] for c in v])
    found: dict[tuple, dict] = {}
    for c in range(v.shape[1]):
        at, last = np.flatnonzero(marked[:, c]), -(10 ** 9)
        if not len(at):
            continue
        for q in np.split(at, np.flatnonzero(np.diff(at) > SAME) + 1):
            a, b = int(q[0]), int(q[-1])
            if a - last >= APART and shortest <= b - a + 1 <= LONGEST and failed[q, c].all() and there[q, c].all() and len(q) >= shortest:
                box = np.flatnonzero(place == place[c])
                who = [int(k) for k in box if marked[a:b + 1, k].any()]
                if len(who) <= FEW and (place[c], a) not in found:
                    found[place[c], a] = {"a": a, "b": b, "c": c, "who": who}
            last = b
    out, taken = [], {}
    for j in sorted(found.values(), key=lambda j: (j["a"], j["c"])):  # the same trouble on a second sensor of the station is not counted again
        if j["a"] - taken.get(place[j["c"]], -(10 ** 9)) > LONGEST:
            out.append(j)
            taken[place[j["c"]]] = j["a"]
    return out


def usable(x: np.ndarray, marked: np.ndarray, j: dict) -> tuple[int, np.ndarray] | None:
    """(samples of past, channels to rank): those that sent most of the time, moved in the past and are not under a mark, and the marked ones."""
    a, b, c = j["a"], j["b"] + 1, j["c"]
    past = next((p for p in PASTS if a >= p and np.isfinite(x[a - p:a, c]).mean() >= 1 - GAPS), None)
    if past is None:
        return None
    before = x[a - past:a]
    keep = (np.isfinite(before).mean(0) >= 1 - GAPS) & (np.isfinite(x[a:b]).mean(0) >= 1 - GAPS) & ~marked[a:b].any(0)
    for k in j["who"]:
        keep[k] = np.isfinite(before[:, k]).mean() >= 1 - GAPS and np.isfinite(x[a:b, k]).any()
    k = np.flatnonzero(keep)
    keep[k] = np.nanmax(before[:, k], axis=0) > np.nanmin(before[:, k], axis=0)
    return (past, keep) if keep[c] and keep.sum() >= CHANNELS else None


class Readings:
    """What ``rank`` needs of a store."""

    def __init__(self, series: dict[str, pd.Series]) -> None:
        self.meta = {"known_events": [], "operating": []}
        self.series, self.channels = series, list(series)

    def load(self, channel: str, start=None, end=None) -> tuple[str, pd.Series]:
        return "numeric", self.series[channel].loc[start:end]


def simple(x: np.ndarray, a: int) -> dict[str, np.ndarray]:
    x = pd.DataFrame(x).ffill().bfill().to_numpy()
    before, now = x[:a], x[a:]
    mean, sd = before.mean(0), np.maximum(before.std(0), 1e-9)
    return {"z of the mean": np.abs(now.mean(0) - mean) / sd, "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(before, now)}


def one(job: tuple[pd.DataFrame, int, list[str], dict]) -> dict:
    v, past, named, about = job
    n, good = v.shape[1], np.isin(list(v), named)
    got = {x.channel: x.shown for x in rank(Readings({c: v[c].dropna() for c in v}), v.index[past], v.index[-1], compare=False).ranked}
    chance = 1 - np.prod([(n - good.sum() - i) / (n - i) for i in range(3)])
    row = about | {"start": str(v.index[past]), "samples": len(v) - past, "past days": past // DAY, "channels": n, "named": named, "chance": float(chance)}
    rng = np.random.default_rng([SEED, past, int(v.index[past].value // 10**9)])
    for method, s in {"rank": np.array([got.get(c, -np.inf) for c in v]), **simple(v.to_numpy(), past)}.items():
        top = np.array([good[np.lexsort((rng.permutation(n), -s))[:3]] for _ in range(TIES)])
        row[method] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "names": [v.columns[i] for i in np.argsort(-s, kind="stable")[:3]]}
    return row


def jobs(root: Path):
    v, m = table(root)
    x, marked = v.to_numpy(), ~m.isin(FINE).to_numpy()
    for j in troubles(v, m):
        if u := usable(x, marked, j):
            past, keep = u
            named = [v.columns[k] for k in j["who"] if keep[k]]
            yield v.iloc[j["a"] - past:j["b"] + 1, np.flatnonzero(keep)], past, named, {"sensor": v.columns[j["c"]], "reason": m.iat[j["a"], j["c"]]}


def run(root: Path, workers: int = 3) -> dict:
    rows, todo = [], jobs(root)
    with ProcessPoolExecutor(workers) as pool:
        while sent := [pool.submit(one, j) for j in islice(todo, 8 * workers)]:  # the readings are sent along, a few troubles at a time
            rows += [q.result() for q in sent]
    return {"cases": rows}


def count(root: Path) -> dict:
    """What can be used, from the marks and from which readings are there."""
    d = pd.DataFrame([{"start": v.index[p], "samples": len(v) - p, "channels": v.shape[1], "past": p // DAY, "named": len(n)} | about for v, p, n, about in jobs(root)])
    d["station"], d["kind"] = d["sensor"].str.split("/").str[0], d["sensor"].str.split("/").str[1]
    return {"usable": len(d), "weeks": d["start"].dt.to_period("W").nunique(), "sensors that failed": d["sensor"].nunique(), "channels": d["channels"].quantile([0, .25, .5, .75, 1]).tolist(),
            **{k: {str(a): int(b) for a, b in d[k].value_counts().items()} for k in ("station", "reason", "samples", "named", "past", "kind")}, "years": d["start"].dt.year.value_counts().sort_index().to_dict()}


def lead(d: pd.Series, draws: int = 10_000) -> list[float]:
    """The mean of a difference, 2.5%, middle and 97.5%, with whole weeks drawn. The index of ``d`` is the start of each trouble."""
    weeks = d.groupby(pd.DatetimeIndex(d.index).to_period("W")).agg(["sum", "size"]).to_numpy()
    total = weeks[np.random.default_rng(SEED).integers(0, len(weeks), (draws, len(weeks)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def verdict(now: list[dict], v040: list[dict], v030: list[dict], v020: list[dict]) -> dict:
    key = [(r["start"], r["sensor"], r["channels"]) for r in now]
    if any(key != [(r["start"], r["sensor"], r["channels"]) for r in q] for q in (v040, v030, v020)):
        raise SystemExit("the runs did not use the same troubles")

    def frame(what: str) -> pd.DataFrame:
        return pd.DataFrame({"now": [r["rank"][what] for r in now], "0.4.0": [r["rank"][what] for r in v040], "0.3.0": [r["rank"][what] for r in v030], "0.2.0": [r["rank"][what] for r in v020],
                             **{m: [r[m][what] for r in now] for m in SIMPLE}, "chance": [r["chance"] for r in now]}, index=pd.DatetimeIndex([r["start"] for r in now], name="start"))

    d, sensor = frame("in3"), pd.Series([r["sensor"] for r in now])
    weather, samples = sensor.str.contains("_C/").to_numpy(), np.array([r["samples"] for r in now])
    parts = {"all": np.ones(len(d), bool), "weather stations": weather, "river, spring and canal stations": ~weather, "up to one hour": samples <= 5, "longer": samples > 5,
             "first trouble of each sensor": ~sensor.duplicated().to_numpy(), **{f"reason {k}": np.array([r["reason"] == k for r in now]) for k in FAILED}}
    groups = {k: {"troubles": int(p.sum())} | d[p].mean().round(4).to_dict() for k, p in parts.items() if p.any()}
    kinds = d.groupby(sensor.str.split("/").str[1].to_numpy()).mean().round(3).assign(troubles=sensor.str.split("/").str[1].value_counts())
    ahead = {m: lead(d["now"] - d[m]) for m in ("0.4.0", "0.3.0", "0.2.0", *SIMPLE)}
    out = {"first three": groups, "first": frame("first").mean().round(4).to_dict(), "by kind": kinds.sort_values("troubles", ascending=False).to_dict("index"), "lead": ahead,
           "question 1": {"more often than version 0.4.0": ahead["0.4.0"][0] > 0},
           "question 2": {"more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0},
           "question 3": {f"at least as often as version {q}": groups["all"]["now"] >= groups["all"][q] for q in ("0.3.0", "0.2.0")}}
    for q in ("question 1", "question 2", "question 3"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-071: which sensor failed for at most two hours?")
    p.add_argument("--root", type=Path)
    p.add_argument("--count", action="store_true")
    p.add_argument("--json", type=Path)
    p.add_argument("--verdict", type=Path, nargs=4, metavar=("NOW", "V040", "V030", "V020"))
    a = p.parse_args(argv)
    if a.verdict:
        out = verdict(*(json.loads(q.read_text(encoding="utf-8"))["cases"] for q in a.verdict))
    elif not a.root:
        p.error("--root is needed")
    elif a.count:
        out = count(a.root)
    elif not a.json or a.json.exists():
        p.error("--json needs a file that does not exist: the test is run once")
    else:
        a.json.write_text(json.dumps(run(a.root), indent=1), encoding="utf-8")
        out = {"written": str(a.json)}  # nothing is shown before all runs are there
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
