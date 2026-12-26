"""
EXP-064: real sensors fail in three lakes. Does the ranking name the one that its keepers wrote down?

    python -m src.chronoscope.spacecraft.lake_sensors --root lakes --count   # how many failures can be used; no value is judged
    python -m src.chronoscope.spacecraft.lake_sensors --root lakes --json out.json   # run once

Falling Creek, Beaverdam and Carvins Cove Reservoir in Virginia (github.com/FLARE-forecast: FCRE-data, BVRE-data, CCRE-data; published with
the Environmental Data Initiative as edi.271, edi.725, edi.1069): sensors at many depths, a value every 10 minutes since 2018. The files
are what the loggers sent. The maintenance logs are written by the people who run the sensors: from when to when, which sensor, what
was wrong. ``--root`` holds {fcr,bvr,ccr}_*.csv in the order of time and {fcr,bvr,ccr}_log.csv.
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import unexplained
from src.chronoscope.spacecraft.plant_troubles import baro
from src.chronoscope.spacecraft.short_faults import plant_score

LAKES = ("fcr", "bvr", "ccr")
STEP = pd.Timedelta("10min")
SHORTEST, LONGEST = 6, 12  # samples: a shorter note is widened to an hour, of a longer one the first two hours are looked at
PAST = 60 * 144  # samples: 60 days
APART = 144  # samples: a note that begins within a day of the last one on the same sensor is the same trouble
HELD, CHANNELS = 0.1, 15  # as in EXP-063
WRONG = (2, 4, 5, 7)  # flags of the logs: taken out, questionable, missing. 1 is maintenance, 6 and 8 are corrections made later
FEW = 3  # sensors named in one note; more is a whole instrument or a whole string, counted by itself
METHODS = ("new", "now", "calm alone", "z of the mean", "largest z", "BARO")
SIMPLE = ("z of the mean", "largest z", "BARO")
BEST_NATURAL = 0.64  # EXP-059
SEED, TIES = 64, 100
# the logger's name of a sensor and the name in the logs. Values that are worked out from another one (saturation, salts, micrograms) follow their sensor
NAMES = (("wtr_(surface|\\d+)", "Thermistor"), ("doobs", "RDO"), ("dotemp", "RDOTemp"), ("EXO_wtr", "EXOTemp"), ("Cond", "EXOCond"), ("Chla_RFU", "EXOChla"),
         ("BGAPC_RFU", "EXOBGAPC"), ("fDOM_RFU", "EXOfDOM"), ("Turbidity_FNU", "EXOTurbidity"), ("EXO_pressure", "EXOPressure"), ("Lvl_psi", "LvlPressure"),
         ("wtr_pt|Lvl_Temp_C", "LvlTemp"))


def sensor(raw: str, before: str) -> str | None:
    """The sensor behind a logger's column, or None for clocks, batteries, wipers and values worked out from another column.
    ``before``: the last temperature column of an instrument, which tells the oxygen of the EXO from the other oxygen sensors."""
    for pattern, name in NAMES:
        if m := re.fullmatch(f"({pattern})(_\\d+)?", raw):
            if name == "Thermistor":
                return f"Thermistor_{m[2]}"
            depth = re.search(r"_(\d+)$", raw)
            name = "EXODO" if name == "RDO" and before == "EXO" else name
            return name + (f"_{depth[1]}" if depth and not name.startswith("Lvl") else "")
    return None


def noted(name: str) -> str | None:
    """The sensor that a name in the logs belongs to."""
    kind, depth = name.split("_")[0], re.search(r"_([\d.]+|surface)$", name)
    kind = {"ThermistorTemp": "Thermistor", "RDOsat": "RDO", "EXOSpCond": "EXOCond", "EXOTDS": "EXOCond", "EXODOsat": "EXODO", "LvlDepth": "LvlPressure", "EXODepth": "EXOPressure"}.get(kind, kind)
    if kind in ("EXOWiper", "EXOBattery", "EXOCablepower", "EXOTSS"):
        return None
    at = "" if kind.startswith("Lvl") else "_1" if kind.startswith("EXO") and (not depth or depth[1] == "1.5") else f"_{depth[1]}" if depth else ""
    return kind + at


def table(root: Path) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    """All sensors side by side as the loggers sent them, and per lake the logger's columns in their order."""
    out, orders = {}, {}
    for lake in LAKES:
        parts = []
        for p in sorted(root.glob(f"{lake}_[0-9]*.csv")):
            head = next(i for i, line in enumerate(p.open(encoding="latin1")) if "TIMESTAMP" in line)
            d = pd.read_csv(p, skiprows=head, low_memory=False, encoding="latin1", on_bad_lines="skip")  # torn lines
            d.index = pd.to_datetime(d["TIMESTAMP"], errors="coerce", format="ISO8601").dt.round(STEP)
            names, last = {}, ""
            for c in d:
                last = "EXO" if c.startswith("EXO") else last
                if s := sensor(c, last):
                    s = s + "_1" if s == "EXOPressure" else s
                    names[c] = s
            parts.append(d[d.index.notna()][list(names)].rename(columns=names).apply(pd.to_numeric, errors="coerce"))
        d = pd.concat(parts)
        d = d[~d.index.duplicated(keep="last")].sort_index()
        orders[lake] = list(d)
        out |= {f"{lake}/{c}": d[c] for c in d}
    d = pd.DataFrame(out)
    return d.reindex(pd.date_range(d.index[0], d.index[-1], freq=STEP)), orders


def notes(root: Path) -> pd.DataFrame:
    """The logs: lake, start, end, first and last named column, flag, words."""
    rows = []
    for lake in LAKES:
        for line in (root / f"{lake}_log.csv").read_text(encoding="latin1").splitlines()[1:]:
            p = [x.strip() for x in line.split(";", 10)]
            if len(p) >= 8 and p[7].isdigit():
                rows.append((lake, *(pd.to_datetime(re.sub(r"\s*(EST|-05:00)$", "", t), errors="coerce") for t in p[3:5]), p[5], p[6], int(p[7]), p[-1]))
    d = pd.DataFrame(rows, columns=["lake", "start", "end", "first", "last", "flag", "words"])
    return d[d["start"].notna() & (d["end"] >= d["start"])]


def named(first: str, last: str, order: list[str]) -> list[str]:
    """The sensors from ``first`` to ``last`` in the logger's order."""
    ends = [noted(x) for x in (first, last) if x and x != "NA"]
    if last.startswith("EXOWiper") or first.startswith("EXOWiper"):  # the end of the instrument
        ends = [ends[0], next(s for s in reversed(order) if s.startswith("EXO") and s[-2:] == ends[0][-2:])] if ends and ends[0] else []
    at = [order.index(s) for s in ends if s in order]
    return order[min(at):max(at) + 1] if at and len(at) == len(ends) else []


def troubles(v: pd.DataFrame, orders: dict, log: pd.DataFrame) -> tuple[np.ndarray, list[dict]]:
    """Which values are under a note of any kind, and every failure: (start, end, channels). Nothing here looks at a size of a value."""
    names, start = list(v), v.index[0]
    marked, found, last = np.zeros(v.shape, dtype=bool), [], {}
    there = np.isfinite(v.to_numpy())
    log = log.assign(who=[named(f, e, orders[k]) for k, f, e in zip(log["lake"], log["first"], log["last"])],
                     a=np.ceil((log["start"] - start) / STEP).astype(int), b=np.floor((log["end"] - start) / STEP).astype(int) + 1).sort_values("a", kind="stable")
    own = np.zeros(v.shape, dtype=bool)  # maintenance
    for r in log[~log["flag"].isin((6, 8))].itertuples():
        for s in r.who:
            c = names.index(f"{r.lake}/{s}")
            marked[max(r.a, 0):max(r.b, r.a + 1, 0), c] = True
            if r.flag == 1:
                own[max(r.a, 0):max(r.b, r.a + 1, 0), c] = True
    for r in log[log["flag"].isin(WRONG)].itertuples():
        c = [names.index(f"{r.lake}/{s}") for s in r.who]
        a, b = r.a, min(max(r.b, r.a + 1), r.a + LONGEST)
        if b - a < SHORTEST:
            a = a - (SHORTEST - (b - a)) // 2
            b = a + SHORTEST
        new = c and all(a - last.get(x, -APART) >= APART for x in c)
        for x in c:
            last[x] = max(last.get(x, 0), r.b)
        if new and a >= PAST and b <= len(v) and there[a:b, c].all() and not own[a:b, c].any():
            found.append({"a": int(a), "b": int(b), "who": c, "whole": len(c) > FEW, "words": r.words, "hours": round((r.end - r.start) / pd.Timedelta("1h"), 1)})
    return marked, found


def scored(v: np.ndarray, a: int) -> dict[str, np.ndarray]:
    """Every method's score per channel for the samples from ``a`` on."""
    b, avoid, past, now = len(v), np.zeros(len(v), dtype=bool), v[:a], v[a:]
    alone = np.array([plant_score(v[:, c], a, b, avoid) for c in range(v.shape[1])])
    others = np.maximum(unexplained.levels(v, a, b, avoid), unexplained.stillness(v, a, b, avoid))
    shipped = np.maximum(unexplained.order(unexplained.scores(v, a, b, avoid), alone), others)
    calm = unexplained.out_of_calm(v, a, b, avoid)
    mean, sd = past.mean(0), np.maximum(past.std(0), 1e-9)
    return {"new": np.maximum(unexplained.with_calm(shipped, calm), others), "now": shipped, "calm alone": calm, "z of the mean": np.abs(now.mean(0) - mean) / sd,
            "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(past, now)}


_data: list = []


def _open(root: Path) -> None:
    v, orders = table(root)
    _data[:] = [v, troubles(v, orders, notes(root))[0]]


def usable(x: np.ndarray, m: np.ndarray, who: list[int]) -> np.ndarray:
    """Channels that sent all through the event, mostly in the past, moved there, and are under no note, but for the named ones."""
    keep = np.isfinite(x[PAST:]).all(0) & (np.isnan(x[:PAST]).mean(0) <= HELD) & ~m.any(0)
    for c in who:
        keep[c] = np.isfinite(x[PAST:, c]).all() and np.isnan(x[:PAST, c]).mean() <= HELD
    for c in np.flatnonzero(keep):
        p = x[:PAST, c]
        keep[c] = np.nanmax(p) > np.nanmin(p)
    return keep


def one(job: dict) -> dict | None:
    """One failure."""
    v, marked = _data
    a, b, who = job["a"], job["b"], job["who"]
    x = v.to_numpy()[a - PAST:b]
    keep = usable(x, marked[a:b], who)
    if keep.sum() < CHANNELS or not keep[who].all():
        return None
    x = pd.DataFrame(x[:, keep]).ffill().bfill().to_numpy()
    good, rng, n = np.isin(np.flatnonzero(keep), who), np.random.default_rng(SEED + a), int(keep.sum())
    row = {"start": str(v.index[a]), "channels": n, "named": [v.columns[c] for c in who], "chance": 1 - comb(n - len(who), 3) / comb(n, 3), "chance first": len(who) / n,
           **{k: job[k] for k in ("whole", "words", "hours") if k in job}}
    for method, s in scored(x, PAST).items():
        top = np.array([good[np.lexsort((rng.permutation(n), -s))[:3]] for _ in range(TIES)])
        row[method] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "names": [v.columns[i] for i in np.flatnonzero(keep)[np.argsort(-s, kind="stable")[:3]]]}
    return row


def share(rows: list[dict], what: str = "in3") -> dict[str, float]:
    return {m: float(np.mean([r[m][what] for r in rows])) for m in METHODS} | {"chance": float(np.mean([r["chance" if what == "in3" else "chance first"] for r in rows]))} if rows else {}


def lead(rows: list[dict], other: str, draws: int = 10_000) -> list[float]:
    """The lead of ``new`` in the first three, 2.5%, middle and 97.5%, with whole weeks drawn."""
    d = pd.Series([r["new"]["in3"] - r[other]["in3"] for r in rows])
    weeks = d.groupby(pd.to_datetime([r["start"] for r in rows]).to_period("W")).agg(["sum", "size"]).to_numpy()
    total = weeks[np.random.default_rng(SEED).integers(0, len(weeks), (draws, len(weeks)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def kind(r: dict) -> str:
    return r["named"][0].split("/")[1].split("_")[0]


def count(root: Path) -> dict:
    """What can be used, from the notes and from which values are there."""
    v, orders = table(root)
    marked, found = troubles(v, orders, notes(root))
    x = v.to_numpy()
    rows = [(f, usable(x[f["a"] - PAST:f["b"]], marked[f["a"]:f["b"]], f["who"])) for f in found]
    rows = [(f, k) for f, k in rows if k.sum() >= CHANNELS and k[f["who"]].all()]
    return {"sensors": {k: len(o) for k, o in orders.items()}, "found": len(found), "usable": len(rows), "channels": float(np.median([k.sum() for _, k in rows])),
            "one sensor": pd.Series([v.columns[f["who"][0]].split("_")[0] for f, _ in rows if not f["whole"]]).value_counts().to_dict(),
            "whole instrument": sum(f["whole"] for f, _ in rows), "years": pd.Series([v.index[f["a"]].year for f, _ in rows if not f["whole"]]).value_counts().sort_index().to_dict(),
            "notes": [(str(v.index[f["a"]]), [v.columns[c] for c in f["who"]], f["hours"], f["words"][:60]) for f, _ in rows if not f["whole"]]}


def run(root: Path, workers: int = 4) -> dict:
    v, orders = table(root)
    jobs = troubles(v, orders, notes(root))[1]
    with ProcessPoolExecutor(workers, initializer=_open, initargs=(root,)) as pool:
        every = [r for r in pool.map(one, jobs, chunksize=2) if r]
    rows, whole = [r for r in every if not r["whole"]], [r for r in every if r["whole"]]
    ahead = {m: lead(rows, m) for m in ("now", *SIMPLE)}
    short, long = [r for r in rows if r["hours"] <= 2], [r for r in rows if r["hours"] > 2]
    out = {"failures": len(rows), "channels": float(np.median([r["channels"] for r in rows])), "in3": share(rows), "first": share(rows, "first"), "lead": ahead,
           "noted for up to 2 hours": {"failures": len(short)} | share(short), "noted for longer": {"failures": len(long)} | share(long),
           "by sensor": {k: {"failures": len(p)} | share(p) for k in sorted({kind(r) for r in rows}) for p in [[r for r in rows if kind(r) == k]]},
           "whole instrument": {"failures": len(whole)} | share(whole)}
    out["question 1"] = {"at least as often as the best on real troubles": out["in3"]["new"] >= BEST_NATURAL, "more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0}
    out["question 2"] = {"more often than the order now": ahead["now"][0] > 0}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out | {"cases": every}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-064: which sensor failed in the lake?")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--count", action="store_true")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    out = count(a.root) if a.count else run(a.root)
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: x for k, x in out.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
