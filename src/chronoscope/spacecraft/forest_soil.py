"""
EXP-067: ``pilot rank`` as it is, at a place of a different kind. Which soil sensor in a forest failed?

    python -m src.chronoscope.spacecraft.forest_soil --root boxes --count                 # how many can be used; no reading is judged
    python -m src.chronoscope.spacecraft.forest_soil --root boxes --json now.json         # run once
    PYTHONPATH=v0.3.0 python src/chronoscope/spacecraft/forest_soil.py --root boxes --json before.json   # the same with an older version
    python -m src.chronoscope.spacecraft.forest_soil --verdict now.json before.json

Data: soil moisture in the deciduous forest Hohes Holz, Germany, 2014 to 2025 (doi 10.5281/zenodo.17531749, CC BY 4.0): 24 boxes with 6 or
7 sensors at depths of 10 to 80 cm, raw readings every 10 to 15 minutes, every minute in four boxes. Every reading has a mark
9abcde; the second digit after the 9 is what a person set by hand: 0 fine, 1 minor, 2 critical. The other digits come from automatic
rules or say that data are missing, and are not used. ``--root`` holds soilnet_box<n>.csv.

The method is called as a team would call it, ``rank(store, start, end)``. Only ``rank`` and ``baro`` come from the version under test.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.ranking import rank
from src.chronoscope.spacecraft.plant_troubles import baro

HOUR, DAY = pd.Timedelta("1h"), pd.Timedelta("1D")
STEP = pd.Timedelta("15min")  # for the simple methods, which need all sensors at the same times
PASTS = (120, 60, 30)  # days: the longest one in which the sensor was there
LONGEST = 14 * DAY  # of a longer trouble the first two weeks are looked at
SAME, APART = 6 * HOUR, DAY  # marks less than six hours apart are one trouble; a day without a mark must come before the next
FEWEST = 2  # marked readings
CRITICAL = 0.5  # of the marked readings
GAPS, OWN_GAPS, UNDER_MARK, CHANNELS = 0.2, 0.5, 0.1, 15
WHOLE_BOX = 4  # sensors of one box that come under a mark within a day: the box, not a sensor
SIMPLE = ("z of the mean", "largest z", "BARO")
SEED, TIES = 67, 100
TO_BEAT, TO_BEAT_DAYS = 0.36, 0.26  # EXP-066


def read(path: Path) -> dict[str, pd.DataFrame]:
    """Per sensor of a box: its readings and the mark set by hand (0, 1, 2)."""
    d = pd.read_csv(path, dtype={c: str for c in pd.read_csv(path, nrows=0).columns if c.endswith("_f")})
    at = pd.DatetimeIndex(pd.to_datetime(d["Date.time"], utc=True)).tz_localize(None).as_unit("ns")
    out = {}
    for c in d.columns[1:]:
        if not c.endswith("_f"):
            name = c.split(" ")[0]
            mark = pd.to_numeric(d[f"{name}_f"].str[2]).fillna(0).astype(np.int8)
            q = pd.DataFrame({"v": pd.to_numeric(d[c], errors="coerce").to_numpy(float), "m": mark.to_numpy()}, index=at)
            out[name] = q.dropna().sort_index().loc[lambda x: ~x.index.duplicated()]
    return out


def troubles(marks: pd.Series) -> list[dict]:
    """The stretches of one sensor that a person marked: first and last marked reading. No value is looked at."""
    at, out = marks.index[marks.to_numpy() > 0], []
    if not len(at):
        return out
    part = np.r_[0, np.cumsum(np.diff(at) > SAME)]
    last = pd.Timestamp.min
    for k in range(part[-1] + 1):
        q = at[part == k]
        if q[0] - max(last, marks.index[0]) >= APART and len(q) >= FEWEST and (marks[q] == 2).mean() >= CRITICAL:
            out.append({"a": q[0], "b": q[-1]})
        last = q[-1]
    return out


def jobs(data: dict[str, pd.DataFrame]) -> list[dict]:
    found = [j | {"c": c} for c, d in data.items() for j in troubles(d["m"])]
    begins = {c: d.index[(d["m"].to_numpy() > 0) & np.r_[True, d["m"].to_numpy()[:-1] == 0]] for c, d in data.items()}
    out = []
    for j in found:
        box = [c for c in data if c.split("_")[0] == j["c"].split("_")[0]]
        near = sum(((begins[c] >= j["a"] - DAY) & (begins[c] <= j["a"] + DAY)).any() for c in box)
        if near < WHOLE_BOX:
            out.append(j)
    return sorted(out, key=lambda j: (j["a"], j["c"]))


def there(d: pd.DataFrame, a: pd.Timestamp, b: pd.Timestamp) -> float:
    """The share of hours, counted from ``a``, in which a sensor sent something."""
    i = d.index[slice(*d.index.searchsorted([a, b]))]
    return len(np.unique((i - a) // HOUR)) / max(1, int(np.ceil((b - a) / HOUR)))


def usable(data: dict[str, pd.DataFrame], j: dict) -> tuple[int, list[str]] | None:
    """(days of past, sensors to rank): those that sent most of the time, moved in the past and are not under a mark, and the sensor itself."""
    a, b = j["a"], min(j["b"], j["a"] + LONGEST)
    own, over = data[j["c"]], max(b - a, HOUR)
    past = next((p for p in PASTS if there(own, a - p * DAY, a) >= 1 - GAPS), None)
    if past is None or there(own, a, a + over) < 1 - OWN_GAPS:
        return None
    keep = []
    for c, d in data.items():
        before, now = d["v"].iloc[slice(*d.index.searchsorted([a - past * DAY, a]))], d["m"].iloc[slice(*d.index.searchsorted([a, a + over], "left"))]
        if len(before) and before.max() > before.min() and (c == j["c"] or there(d, a - past * DAY, a) >= 1 - GAPS and there(d, a, a + over) >= 1 - GAPS
                                                            and (now > 0).mean() <= UNDER_MARK):
            keep.append(c)
    return (past, keep) if j["c"] in keep and len(keep) >= CHANNELS else None


class Readings:
    """What ``rank`` needs of a store."""

    def __init__(self, series: dict[str, pd.Series]) -> None:
        self.meta = {"known_events": [], "operating": []}
        self.series, self.channels = series, list(series)

    def load(self, channel: str, start=None, end=None) -> tuple[str, pd.Series]:
        return "numeric", self.series[channel].loc[start:end]


def simple(series: dict[str, pd.Series], a: pd.Timestamp, b: pd.Timestamp, past: int) -> dict[str, np.ndarray]:
    at = pd.date_range(a - past * DAY, max(b, a + STEP), freq=STEP)
    v = np.column_stack([s.to_numpy()[np.maximum(s.index.searchsorted(at, "right") - 1, 0)] for s in series.values()])
    n = past * 96
    before, now = v[:n], v[n:]
    mean, sd = before.mean(0), np.maximum(before.std(0), 1e-9)
    return {"z of the mean": np.abs(now.mean(0) - mean) / sd, "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(before, now)}


def load(root: Path) -> dict[str, pd.DataFrame]:
    return {c: d for p in sorted(root.glob("soilnet_box*.csv")) for c, d in read(p).items()}


def one(j: dict, past: int, series: dict[str, pd.Series]) -> dict:
    a, b, keep = j["a"], min(j["b"], j["a"] + LONGEST), list(series)
    got = {x.channel: x.shown for x in rank(Readings(series), a, b, compare=False).ranked}
    n, good = len(keep), np.array(keep) == j["c"]
    row = {"start": str(a), "hours": (j["b"] - a) / HOUR, "past days": past, "channels": n, "named": j["c"], "chance": 3 / n}
    rng = np.random.default_rng([SEED, int(a.value // 10**9), keep.index(j["c"])])
    for method, s in {"rank": np.array([got.get(c, -np.inf) for c in keep]), **simple(series, a, b, past)}.items():
        top = np.array([good[np.lexsort((rng.permutation(n), -s))[:3]] for _ in range(TIES)])
        row[method] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "names": [keep[i] for i in np.argsort(-s, kind="stable")[:3]]}
    return row


def run(root: Path, workers: int = 4) -> dict:
    data, rows = load(root), []
    todo = [(j, *u) for j in jobs(data) if (u := usable(data, j))]
    with ProcessPoolExecutor(workers) as pool:
        for k in range(0, len(todo), 8 * workers):  # the readings are sent along, a few troubles at a time
            sent = [pool.submit(one, j, past, {c: data[c]["v"].loc[j["a"] - past * DAY:min(j["b"], j["a"] + LONGEST)] for c in keep}) for j, past, keep in todo[k:k + 8 * workers]]
            rows += [q.result() for q in sent]
    return {"cases": rows}


def count(root: Path) -> dict:
    """What can be used, from the marks and from which readings are there."""
    data = load(root)
    todo = jobs(data)
    rows = [(j, u) for j in todo if (u := usable(data, j))]
    hours = np.array([(j["b"] - j["a"]) / HOUR for j, _ in rows])
    return {"sensors": len(data), "found": len(todo), "usable": len(rows), "hours": np.quantile(hours, [0.1, 0.25, 0.5, 0.75, 0.9]).round(1).tolist(),
            "up to 2 hours": int((hours <= 2).sum()), "longer than 2 days": int((hours > 48).sum()),
            "channels": np.quantile([len(u[1]) for _, u in rows], [0, 0.25, 0.5, 0.75, 1]).tolist(), "past days": pd.Series([u[0] for _, u in rows]).value_counts().to_dict(),
            "years": pd.Series([j["a"].year for j, _ in rows]).value_counts().sort_index().to_dict(), "weeks": len({j["a"].to_period("W") for j, _ in rows}),
            "sensors that failed": len({j["c"] for j, _ in rows}), "boxes": len({j["c"].split("_")[0] for j, _ in rows})}


def lead(d: pd.Series, draws: int = 10_000) -> list[float]:
    """The mean of a difference, 2.5%, middle and 97.5%, with whole weeks drawn. The index of ``d`` is the start of each trouble."""
    weeks = d.groupby(pd.DatetimeIndex(d.index).to_period("W")).agg(["sum", "size"]).to_numpy()
    total = weeks[np.random.default_rng(SEED).integers(0, len(weeks), (draws, len(weeks)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def verdict(now: list[dict], before: list[dict]) -> dict:
    key = [(r["start"], r["named"], r["channels"]) for r in now]
    if key != [(r["start"], r["named"], r["channels"]) for r in before]:
        raise SystemExit("the two runs did not use the same troubles")

    def frame(what: str) -> pd.DataFrame:
        return pd.DataFrame({"now": [r["rank"][what] for r in now], "before": [r["rank"][what] for r in before], **{m: [r[m][what] for r in now] for m in SIMPLE},
                             "chance": [r["chance"] for r in now]}, index=pd.DatetimeIndex([r["start"] for r in now], name="start"))

    d, first = frame("in3"), frame("first")
    hours, named = np.array([r["hours"] for r in now]), pd.Series([r["named"] for r in now])
    parts = {"all": hours >= 0, "up to 2 hours": hours <= 2, "2 hours to 2 days": (hours > 2) & (hours <= 48), "longer than 2 days": hours > 48,
             "first trouble of each sensor": ~named.duplicated().to_numpy(), "2014 to 2016": d.index.year <= 2016, "2017 and later": d.index.year > 2016}
    groups = {k: {"troubles": int(p.sum())} | d[p].mean().round(4).to_dict() for k, p in parts.items() if p.any()}
    ahead = {m: lead(d["now"] - d[m]) for m in ("before", *SIMPLE)}
    out = {"first three": groups, "first": first.mean().round(4).to_dict(), "lead": ahead,
           "question 1": {"more than 36%": groups["all"]["now"] > TO_BEAT, "more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0},
           "question 2": {"more often than version 0.3.0": ahead["before"][0] > 0},
           "question 3": {"more than 26% beyond two days": groups.get("longer than 2 days", {}).get("now", 0) > TO_BEAT_DAYS}}
    for q in ("question 1", "question 2", "question 3"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-067: which soil sensor in the forest failed?")
    p.add_argument("--root", type=Path)
    p.add_argument("--count", action="store_true")
    p.add_argument("--json", type=Path)
    p.add_argument("--verdict", type=Path, nargs=2, metavar=("NOW", "BEFORE"))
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
        out = {"written": str(a.json)}  # nothing is shown before both runs are there
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
