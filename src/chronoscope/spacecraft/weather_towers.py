"""
EXP-072: something about a sensor looked wrong to a person who went through the plots. Which sensor was it? Weather towers that were not used before.

    python -m src.chronoscope.spacecraft.weather_towers --root oak --count                 # how many can be used; no reading is judged
    python -m src.chronoscope.spacecraft.weather_towers --root oak --json now.json         # run once
    PYTHONPATH=v0.4.0 python src/chronoscope/spacecraft/weather_towers.py --root oak --json v040.json   # the same with an older version
    python -m src.chronoscope.spacecraft.weather_towers --verdict now.json v040.json v030.json v020.json

The older version's folder needs this file and weather_stations.py.

Data: six towers of the Oak Ridge Reservation, Tennessee, 2017 to 2022, a value every 15 minutes (zenodo.org/records/15171289, CC BY 4.0). A researcher
drew every sensor next to the others and wrote down by hand what looked wrong: jumps that the other towers do not have, values that repeat, "visual strangeness".
No reason is given. ``--root`` holds two folders of the archive: original-qc (the readings, without what an automatic rule had removed before) and
manual-outlier-id (the marks, made because that rule "missed a LOT").

The method is called as a team would call it, ``rank(store, start, end)``.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import islice
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.weather_stations import FINE, SIMPLE, STEP, lead, one, troubles, usable

NAME = "met_towers_2017-2022_{}"
BY_HAND = "hand"
DERIVED = "AbsHum"  # worked out from other sensors


def tower(root: Path, name: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """What the sensors of a tower sent, and the marks."""
    d = pd.read_csv(root / NAME.format("original-qc") / f"{name}_2017-2022_original-qc.csv", encoding="utf-8-sig")
    d.index = pd.to_datetime(d.pop("timestampUTC").astype("int64").astype(str), format="%Y%m%d%H%M%S")
    v = d.loc[~d.index.duplicated(), [c for c in d if not c.startswith(DERIVED)]].sort_index().apply(pd.to_numeric, errors="coerce").astype(float)
    marks = pd.DataFrame("", index=v.index, columns=v.columns, dtype=object)
    hand = pd.read_csv(root / NAME.format("manual-outlier-id") / f"{name}_2017-2022_manual-outlier-id.csv")
    first, last = (pd.to_datetime(hand[c], format="mixed", errors="coerce").dt.tz_localize("US/Eastern", ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC").dt.tz_localize(None)
                   for c in ("datetime_start", "datetime_end"))
    for a, b, c in zip(first, last.where(hand["datetime_end"].notna(), first), hand["column"].str.strip()):
        if c in marks and pd.notna(a) and pd.notna(b):
            marks.loc[a:b, c] = BY_HAND
    v.columns = marks.columns = [f"{name}/{c}" for c in v]
    return v, marks


def table(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    parts = [tower(root, p.name.split("_")[0]) for p in sorted((root / NAME.format("manual-outlier-id")).glob("*.csv"))]
    v, m = (pd.concat([p[k] for p in parts], axis=1).sort_index() for k in (0, 1))
    at = pd.date_range(v.index[0], v.index[-1], freq=STEP)
    return v.reindex(at), m.reindex(at).fillna("")


def jobs(root: Path):
    v, m = table(root)
    x, marked = v.to_numpy(), ~m.isin(FINE).to_numpy()
    for j in troubles(v, m, (BY_HAND,), shortest=1):
        if u := usable(x, marked, j):
            past, keep = u
            named = [v.columns[k] for k in j["who"] if keep[k]]
            yield v.iloc[j["a"] - past:j["b"] + 1, np.flatnonzero(keep)], past, named, {"sensor": v.columns[j["c"]]}


def run(root: Path, workers: int = 3) -> dict:
    rows, todo = [], jobs(root)
    with ProcessPoolExecutor(workers) as pool:
        while sent := [pool.submit(one, j) for j in islice(todo, 8 * workers)]:
            rows += [q.result() for q in sent]
    return {"cases": rows}


def count(root: Path) -> dict:
    """What can be used, from the marks and from which readings are there."""
    d = pd.DataFrame([{"start": v.index[p], "samples": len(v) - p, "channels": v.shape[1], "past": p // 96, "named": len(n)} | about for v, p, n, about in jobs(root)])
    return {"usable": len(d), "weeks": d["start"].dt.to_period("W").nunique(), "sensors that failed": d["sensor"].nunique(), "channels": d["channels"].quantile([0, .25, .5, .75, 1]).tolist(),
            **{k: {str(a): int(b) for a, b in d[k].value_counts().items()} for k in ("samples", "named", "past", "sensor")}, "years": d["start"].dt.year.value_counts().sort_index().to_dict()}


def verdict(now: list[dict], v040: list[dict], v030: list[dict], v020: list[dict]) -> dict:
    key = [(r["start"], r["sensor"], r["channels"]) for r in now]
    if any(key != [(r["start"], r["sensor"], r["channels"]) for r in q] for q in (v040, v030, v020)):
        raise SystemExit("the runs did not use the same troubles")

    def frame(what: str) -> pd.DataFrame:
        return pd.DataFrame({k: [r["rank"][what] for r in q] for k, q in (("now", now), ("0.4.0", v040), ("0.3.0", v030), ("0.2.0", v020))}
                            | {m: [r[m][what] for r in now] for m in SIMPLE} | {"chance": [r["chance"] for r in now]}, index=pd.DatetimeIndex([r["start"] for r in now], name="start"))

    d, sensor, samples = frame("in3"), pd.Series([r["sensor"] for r in now]), np.array([r["samples"] for r in now])
    parts = {"all": samples > 0, "one reading": samples == 1, "two readings and more": samples > 1, "first trouble of each sensor": ~sensor.duplicated().to_numpy()}
    groups = {k: {"troubles": int(p.sum())} | d[p].mean().round(4).to_dict() for k, p in parts.items() if p.any()}
    kinds = d.groupby(sensor.to_numpy()).mean().round(3).assign(troubles=sensor.value_counts())
    ahead = {m: lead(d["now"] - d[m]) for m in ("0.4.0", "0.3.0", "0.2.0", *SIMPLE)}
    longer = {m: lead((d["now"] - d[m])[samples > 1]) for m in ("0.4.0", *SIMPLE) if (samples > 1).any()}
    out = {"first three": groups, "first": frame("first").mean().round(4).to_dict(), "by sensor": kinds.sort_values("troubles", ascending=False).to_dict("index"),
           "every sensor counts the same": kinds.drop(columns="troubles").mean().round(4).to_dict(), "lead": ahead, "lead, two readings and more": longer,
           "question 1": {"more often than version 0.4.0": ahead["0.4.0"][0] > 0},
           "question 2": {"more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0},
           "question 3": {f"at least as often as version {q}": groups["all"]["now"] >= groups["all"][q] for q in ("0.3.0", "0.2.0")}}
    for q in ("question 1", "question 2", "question 3"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-072: which sensor looked wrong?")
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
