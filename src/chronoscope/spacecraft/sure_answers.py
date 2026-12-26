"""
EXP-070: can ``pilot rank`` say when its answer can be trusted? Every answer gets a label: sure, likely or not sure.

    python -m src.chronoscope.spacecraft.sure_answers --root gamut --count            # how many troubles can be used; no reading is judged
    python -m src.chronoscope.spacecraft.sure_answers --root gamut --json out.json    # run once

"Sure" means: the sensor that failed is among the first three. The rule was made on answers about real sensor failures at four places used
before (EXP-063 to EXP-067) and looks at two things:
- the lead: how many times the fourth score is the first one?
- a second opinion: does at least one of three simple methods have the first channel among its first three as well?

Test data: the iUTAH GAMUT network, two rivers in Utah with their weather stations, 2013 to 2023 (hydroshare.org, CC BY 4.0): Red Butte Creek
(University of Utah) and Provo River. Raw readings every 15 minutes, and next to them the version that technicians checked, with a letter
code for what was wrong: sensor malfunction, sediment, ice, suspicious, wrong calibration. Only the codes are taken from the checked version.
``--root`` holds raw/<station>/*.csv and qc/<station>/*.csv.
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.ranking import SHORT, rank
from src.chronoscope.spacecraft.plant_troubles import baro

# --------------------------------------------------------------------------- #
# The label
# --------------------------------------------------------------------------- #

SURE, LIKELY = 2.0, 1.5  # times the fourth score
LEAST = 2.0  # in an event of at most two hours the first score itself, a rarity of 1 in 100; the scores of longer events are sums and always large
NOTHING = 0.3  # a fourth score below this counts as this
SIMPLE = ("z of the mean", "largest z", "BARO")
LABELS = ("sure", "likely", "not sure")


def simple(before: np.ndarray, now: np.ndarray) -> dict[str, np.ndarray]:
    """The scores per channel of three simple methods, for (samples, channels)."""
    mean, sd = before.mean(0), np.maximum(before.std(0), 1e-9)
    return {"z of the mean": np.abs(now.mean(0) - mean) / sd, "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(before, now)}


def lead(shown: np.ndarray) -> float:
    """How many times the fourth score is the first one?"""
    top = np.sort(shown)[::-1]
    return float(max(top[0], 0.0) / max(top[3], NOTHING)) if len(top) > 3 else 0.0


def label(shown: np.ndarray, others: dict[str, np.ndarray], short: bool) -> str:
    """``shown``: the scores that the order goes by. ``others``: those of the simple methods for the same channels. ``short``: an event of at most two hours."""
    ahead, first = lead(shown), int(np.argmax(shown))
    if ahead < LIKELY or (short and shown[first] < LEAST):
        return "not sure"
    agrees = min(int((s > s[first]).sum()) for s in others.values()) < 3
    return "sure" if ahead >= SURE and agrees else "likely"


# --------------------------------------------------------------------------- #
# The rivers
# --------------------------------------------------------------------------- #

STEP, HOUR, DAY = pd.Timedelta("15min"), pd.Timedelta("1h"), 96  # DAY in samples
NETWORKS = {"RB": "Red Butte Creek", "PR": "Provo River"}
WRONG = ("SM", "SED", "ICE", "S", "CAL")  # one sensor is wrong
MARKS = (*WRONG, "PF", "MNT", "LWT", "SNOW")  # and power failure, maintenance, dry, under snow. Not a mark: interpolated, set to zero, corrected
WORKED_OUT = r"ODO_Local|ODO_Sat|Discharge|WaterSurfaceElev|_Max|_Min|_Std|complete"  # from another column
PASTS = (120 * DAY, 60 * DAY, 30 * DAY)  # the longest one in which the sensor was there
LONGEST = 14 * DAY  # of a longer trouble the first two weeks are looked at
SAME, APART, FEWEST = DAY // 4, DAY, 4  # samples: marks less than six hours apart are one trouble; a day without a mark before it; at least an hour
GAPS, OWN_GAPS, UNDER_MARK, CHANNELS = 0.2, 0.5, 0.1, 15
CALM_LONGEST, CALM_BEFORE = DAY // 2, DAY // 2  # an ordinary moment: up to 12 hours, ending 12 hours before the trouble
SEED, TIES = 68, 100
RIGHT, FEWEST_SURE, OFTEN = 0.90, 25, 0.10  # the marks of the plan


def _read(path: Path) -> pd.DataFrame:
    with path.open(encoding="utf-8", errors="replace") as f:
        skip = next(i for i, line in enumerate(f) if line.strip() and not line.lstrip('"').startswith("#"))
    d = pd.read_csv(path, skiprows=skip, low_memory=False, encoding_errors="replace")
    d.index = pd.DatetimeIndex(pd.to_datetime(d["DateTimeUTC"], errors="coerce")).as_unit("ns")
    return d[d.index.notna()]


def station(raw: Path, checked: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The raw readings of a station and the technicians' codes, for the sensors that were checked."""
    codes = {}
    for p in sorted(checked.glob("*.csv")):
        if not re.search(WORKED_OUT, p.name.removeprefix(checked.name)):
            d = _read(p)
            codes[d.columns[3]] = d["QualifierCode"].fillna("").astype(str).str.strip()
    v = pd.concat([_read(p) for p in sorted(raw.glob("*.csv"))]).sort_index(kind="stable")
    keep = [c for c in codes if c in v]
    v = v[keep].apply(pd.to_numeric, errors="coerce").astype(float)
    out = []
    for d in (v.where(v > -9000), pd.DataFrame({c: codes[c][~codes[c].index.duplicated()] for c in keep})):
        d.index = d.index.round(STEP)
        out.append(d[~d.index.duplicated()].rename(columns=lambda c: f"{raw.name}/{c}"))
    return out[0], out[1]


def network(root: Path, code: str) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """All stations of a river side by side: the readings, where a sensor is marked as wrong, where it is under any mark."""
    parts = [station(p, root / "qc" / p.name) for p in sorted((root / "raw").glob(f"{code}_*")) if (root / "qc" / p.name).is_dir()]
    v = pd.concat([p[0] for p in parts], axis=1)
    at = pd.date_range(v.index.min(), v.index.max(), freq=STEP)
    q = pd.concat([p[1] for p in parts], axis=1).reindex(at)
    return v.reindex(at), q.isin(WRONG).to_numpy(), q.isin(MARKS).to_numpy()


def stretches(marked: np.ndarray) -> list[list[int]]:
    """[first, end) of the marks of one sensor, with those less than SAME apart joined."""
    out: list[list[int]] = []
    for a, b in np.flatnonzero(np.diff(np.r_[False, marked, False].astype(int))).reshape(-1, 2).tolist():
        if out and a - out[-1][1] < SAME:
            out[-1][1] = b
        else:
            out.append([a, b])
    return out


def troubles(names: list[str], wrong: np.ndarray, marked: np.ndarray) -> list[dict]:
    """Every trouble of one sensor alone: no other sensor of its station comes under a mark within a day. No reading is looked at."""
    found, begins = [], []
    for c in range(len(names)):
        last, every = -APART, stretches(marked[:, c])
        begins.append(np.array([a for a, _ in every]))
        for a, b in every:
            if a - last >= APART and b - a >= FEWEST and wrong[a:b, c].mean() >= 0.5:
                found.append({"a": a, "b": b, "c": c})
            last = b
    place = [n.split("/")[0] for n in names]

    def alone(j: dict) -> bool:
        return not any((np.abs(begins[k] - j["a"]) <= DAY).any() for k in range(len(names)) if k != j["c"] and place[k] == place[j["c"]])

    return sorted(filter(alone, found), key=lambda j: (j["a"], j["c"]))


def usable(there: np.ndarray, marked: np.ndarray, j: dict) -> tuple[int, np.ndarray] | None:
    """(samples of past, sensors to rank): those that sent most of the time and are not under a mark, and the sensor itself."""
    a, b, c = j["a"], min(j["b"], j["a"] + LONGEST), j["c"]
    past = next((p for p in PASTS if a >= p and there[a - p:a, c].mean() >= 1 - GAPS), None)
    if past is None or there[a:b, c].mean() < 1 - OWN_GAPS:
        return None
    keep = (there[a - past:a].mean(0) >= 1 - GAPS) & (there[a:b].mean(0) >= 1 - GAPS) & (marked[a:b].mean(0) <= UNDER_MARK)
    keep[c] = True
    return (past, keep) if keep.sum() >= CHANNELS else None


class Readings:
    """What ``rank`` needs of a store."""

    def __init__(self, series: dict[str, pd.Series]) -> None:
        self.meta = {"known_events": [], "operating": []}
        self.series, self.channels = series, list(series)

    def load(self, channel: str, start=None, end=None) -> tuple[str, pd.Series]:
        return "numeric", self.series[channel].loc[start:end]


def answer(v: pd.DataFrame, past: int, named: str) -> dict | None:
    """The order, its label and the simple methods for the samples from ``past`` on. Sensors that never moved before are left out."""
    before = v.iloc[:past]
    v = v.loc[:, (before.max() > before.min()).to_numpy()]
    if named not in v or v.shape[1] < CHANNELS:
        return None
    a, b = v.index[past], v.index[-1]
    got = {x.channel: x.shown for x in rank(Readings({c: v[c].dropna() for c in v}), a, b, compare=False).ranked}
    shown = np.array([got.get(c, 0.0) for c in v])
    full = v.ffill().bfill().to_numpy()
    others, good, n = simple(full[:past], full[past:]), v.columns == named, v.shape[1]
    row = {"channels": n, "chance": 3 / n, "label": label(shown, others, b - a <= SHORT), "lead": lead(shown), "score": float(shown.max())}
    rng = np.random.default_rng([SEED, int(a.value // 10**9), int(np.flatnonzero(good)[0])])
    for method, s in {"rank": shown, **others}.items():
        top = np.array([good[np.lexsort((rng.permutation(n), -s))[:3]] for _ in range(TIES)])
        row[method] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "lead": lead(s), "names": [str(v.columns[i]) for i in np.argsort(-s, kind="stable")[:3]]}
    return row


def one(v: pd.DataFrame, past: int, named: str, info: dict, calm: pd.DataFrame | None) -> dict | None:
    if (row := answer(v, past, named)) is None:
        return None
    quiet = answer(calm, past, named) if calm is not None else None
    return info | row | {"calm": quiet and {k: quiet[k] for k in ("label", "lead", "score")} | {"in3": quiet["rank"]["in3"]}}


def run(root: Path, workers: int = 2) -> list[dict]:
    rows = []
    for code, name in NETWORKS.items():
        v, wrong, marked = network(root, code)
        there, names = v.notna().to_numpy(), list(v)
        todo = [(j, *u) for j in troubles(names, wrong, marked) if (u := usable(there, marked, j))]
        with ProcessPoolExecutor(workers) as pool:
            for k in range(0, len(todo), 8 * workers):  # the readings are sent along, a few troubles at a time; two workers need about 12 GB
                sent = []
                for j, past, keep in todo[k:k + 8 * workers]:
                    a, b, c = j["a"], min(j["b"], j["a"] + LONGEST), names[j["c"]]
                    n, e = min(b - a, CALM_LONGEST), a - CALM_BEFORE
                    calm = v.iloc[e - n - past:e, keep] if e - n >= past and not marked[e - n:e, j["c"]].any() else None
                    info = {"river": name, "start": str(v.index[a]), "hours": (j["b"] - a) / 4, "past days": past // DAY, "named": c}
                    sent.append(pool.submit(one, v.iloc[a - past:b, keep], past, c, info, calm))
                rows += [r for q in sent if (r := q.result())]
    return rows


# --------------------------------------------------------------------------- #
# The verdict
# --------------------------------------------------------------------------- #


def between(d: pd.Series, draws: int = 10_000) -> list[float]:
    """2.5% and 97.5% of a mean, with whole weeks drawn. The index of ``d`` is the start of each trouble."""
    weeks = d.groupby(pd.DatetimeIndex(d.index).to_period("W")).agg(["sum", "size"]).to_numpy()
    total = weeks[np.random.default_rng(SEED).integers(0, len(weeks), (draws, len(weeks)))].sum(axis=1)
    return [round(float(x), 4) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.975])]


def verdict(rows: list[dict]) -> dict:
    d = pd.DataFrame({"label": [r["label"] for r in rows], "in3": [r["rank"]["in3"] for r in rows], "first": [r["rank"]["first"] for r in rows], "chance": [r["chance"] for r in rows],
                      "hours": [r["hours"] for r in rows], "river": [r["river"] for r in rows], "named": [r["named"] for r in rows],
                      **{f"{m}, {k}": [r[m][k] for r in rows] for m in SIMPLE for k in ("in3", "lead")}}, index=pd.DatetimeIndex([r["start"] for r in rows]))

    def table(d: pd.DataFrame) -> dict:
        return {k: {"answers": len(q), "share": round(len(q) / len(d), 4)} | q[["in3", "first", "chance"]].mean().round(4).to_dict() for k in ("all", *LABELS)
                if len(q := d if k == "all" else d[d["label"] == k])}

    sure = d[d["label"] == "sure"]
    parts = {"Red Butte Creek": d["river"] == NETWORKS["RB"], "Provo River": d["river"] == NETWORKS["PR"], "up to 2 hours": d["hours"] <= 2, "2 hours to 2 days": (d["hours"] > 2) & (d["hours"] <= 48),
             "longer than 2 days": d["hours"] > 48, "weather and soil": d["named"].str.split("/").str[0].str.endswith("_C"), "first trouble of each sensor": ~d["named"].duplicated()}
    calm = pd.Series([r["calm"]["label"] for r in rows if r["calm"]])
    out = {"labels": table(d), "parts": {k: table(d[p]) for k, p in parts.items() if p.any()}, "sure, 95% interval": between(sure["in3"]) if len(sure) else None,
           "sensors among the sure": int(sure["named"].nunique()),
           "as many answers with the largest lead of a simple method": {m: round(float(d.nlargest(len(sure), f"{m}, lead")[f"{m}, in3"].mean()), 4) for m in SIMPLE} if len(sure) else None,
           "ordinary moments": {"moments": len(calm)} | calm.value_counts(normalize=True).round(4).to_dict()}
    right = float(sure["in3"].mean()) if len(sure) else 0.0
    out["question 1"] = {"at least 90% of the sure answers are right": right >= RIGHT, "at least 25 sure answers": len(sure) >= FEWEST_SURE}
    out["question 2"] = {"at least one answer in ten is sure": len(sure) >= OFTEN * len(d)}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def count(root: Path) -> dict:
    """What can be used, from the codes and from which readings are there."""
    out = {}
    for code, name in NETWORKS.items():
        v, wrong, marked = network(root, code)
        there, names = v.notna().to_numpy(), list(v)
        todo = troubles(names, wrong, marked)
        rows = [(j, u) for j in todo if (u := usable(there, marked, j))]
        hours = np.array([(j["b"] - j["a"]) / 4 for j, _ in rows])
        out[name] = {"sensors": len(names), "found": len(todo), "usable": len(rows), "hours": np.quantile(hours, [0.1, 0.25, 0.5, 0.75, 0.9]).tolist(), "up to 2 hours": int((hours <= 2).sum()),
                     "longer than 2 days": int((hours > 48).sum()), "sensors that failed": len({j["c"] for j, _ in rows}), "weeks": len({v.index[j["a"]].to_period("W") for j, _ in rows}),
                     "channels": np.quantile([u[1].sum() for _, u in rows], [0, 0.5, 1]).tolist(), "stations": pd.Series([names[j["c"]].split("/")[0] for j, _ in rows]).value_counts().to_dict()}
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-070: is a sure answer right?")
    p.add_argument("--root", type=Path)
    p.add_argument("--count", action="store_true")
    p.add_argument("--json", type=Path)
    p.add_argument("--verdict", type=Path, metavar="JSON", help="the numbers of a run that was made")
    a = p.parse_args(argv)
    if a.verdict:
        out = verdict(json.loads(a.verdict.read_text(encoding="utf-8")))
    elif not a.root:
        p.error("--root is needed")
    elif a.count:
        out = count(a.root)
    elif not a.json or a.json.exists():
        p.error("--json needs a file that does not exist: the test is run once")
    else:
        rows = run(a.root)
        a.json.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        out = verdict(rows)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
