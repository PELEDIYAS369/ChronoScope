"""
EXP-065: a trouble that lasts for hours or days. Which sensor is it? The whole trouble is looked at, not only its first day.

    python -m src.chronoscope.spacecraft.long_troubles --root poudre --count   # how many can be used; no value is judged
    python -m src.chronoscope.spacecraft.long_troubles --root poudre --json out.json   # run once

The score of a channel is a sum of four rarities, each -log10 of how often its own past did the same:
- ``first_day``: the order in use for events longer than two hours (EXP-012: jumps and new extremes, up to 24 hours);
- ``first_hours``: the order in use for short events (EXP-059, 062, 063), on the first two hours;
- ``restless``: how much it moves from sample to sample, over the whole trouble;
- ``shifted``: how far its mean, after everything is taken out that the other channels show at the same moment, has moved from an equally
  long stretch just before.

Test data: Cache la Poudre River, Colorado (CSU ROSS High-Frequency Water Quality Sensor Dataset, doi 10.4211/hs.63ede02dd7da44a5a3040fd9ad14ab15,
CC BY 4.0): stations with up to 9 sensors, a value every 15 minutes. The test is on 2019 to 2022 (5 to 7 stations); 2024 and 2025
(16 stations) stay unopened for the next one. Technicians looked at every value by hand and wrote down
what was wrong with it. ``--root`` holds CSU_ROSS_<year>_raw.parquet. Only ``value_raw`` is used, what the sensors sent.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft import unexplained
from src.chronoscope.spacecraft.plant_troubles import baro
from src.chronoscope.spacecraft.short_faults import plant_score, rarity

CLIP = 20.0  # standard deviations
RIDGE = 1e-2
STRIDES = 8  # past stretches begin every eighth of the length of the trouble
FEWEST = 3  # past stretches; with fewer a part says nothing

STEP = pd.Timedelta("15min")
YEARS = (2019, 2020, 2021, 2022)
DAY = 96  # samples
PASTS = (120 * DAY, 60 * DAY, 30 * DAY)  # the longest one in which the sensor was there
SHORTEST, LONGEST = 9, 14 * DAY  # samples: more than two hours; of a longer trouble the first two weeks are looked at
SAME, APART = DAY // 4, DAY  # samples: marks less than six hours apart are one trouble; a day without a mark must come before the next
GAPS, OWN_GAPS, UNDER_NOTE, CHANNELS = 0.2, 0.5, 0.1, 15
WRONG = {"drift", "sensor malfunction", "reported sensor malfunction", "sensor biofouling", "wiper interference", "wiper issue", "calibration error", "do noise", "baro issue"}
WHOLE = {"sonde burial", "reported sonde burial", "sonde unsubmerged", "sonde not employed", "frozen"}  # not one sensor, but the whole instrument
METHODS = ("new", "now", "first two hours", "z of the mean", "largest z", "BARO")
SIMPLE = ("z of the mean", "largest z", "BARO")
SEED, TIES = 65, 100


# --------------------------------------------------------------------------- #
# The score
# --------------------------------------------------------------------------- #


def standard(v: np.ndarray, a: int) -> np.ndarray:
    """(samples, channels) in robust standard deviations of the samples before ``a``."""
    middle = np.median(v[:a], axis=0)
    spread, sd = 1.4826 * np.median(np.abs(v[:a] - middle), axis=0), v[:a].std(axis=0)
    return np.clip((v - middle) / np.where(spread > 1e-9, spread, np.where(sd > 1e-9, sd, 1.0)), -CLIP, CLIP)


def besides(z: np.ndarray, a: int, busy: np.ndarray | None = None) -> np.ndarray:
    """What of every channel the others at the same moment do not explain, learned from the samples before ``a`` that are not ``busy``."""
    n = z.shape[1]
    x = np.c_[z, np.ones(len(z))]
    known = x[:a] if busy is None else x[:a][~busy[:a]]
    square = known.T @ known
    square[np.diag_indices_from(square)] += RIDGE * len(known)
    inverse, own = np.linalg.inv(square), np.arange(n)
    return x @ (inverse[:, :n] / inverse[own, own])


def stretches(a: int, n: int, first: int = 0, busy: np.ndarray | None = None) -> np.ndarray:
    """Where the past stretches of ``n`` samples begin, and the trouble itself at the end. ``first``: samples needed before a stretch.
    ``busy``: samples of earlier events, which no stretch may touch."""
    i = np.arange(first, a - n + 1, max(1, n // STRIDES))
    if busy is not None:
        s = np.r_[0, np.cumsum(busy[:a])]
        i = i[s[i + n] == s[i - first]]
    return np.r_[i, a]


def _rare(x: np.ndarray) -> np.ndarray:
    """Rarity of the last row among the rows before it."""
    return np.array([rarity(q[-1], q[:-1]) for q in x.T]) if len(x) > FEWEST else np.zeros(x.shape[1])


def _sums(x: np.ndarray) -> np.ndarray:
    return np.vstack([np.zeros(x.shape[1]), np.cumsum(x, axis=0, dtype=float)])


def restless(z: np.ndarray, a: int, busy: np.ndarray | None = None) -> np.ndarray:
    """How rare is the mean step from sample to sample in ``z[a:]``?"""
    n, s = len(z) - a, _sums(np.abs(np.diff(z, axis=0, prepend=z[:1])))
    i = stretches(a, n, 0, busy)
    return _rare((s[i + n] - s[i]) / n)


def shifted(z: np.ndarray, a: int, busy: np.ndarray | None = None) -> np.ndarray:
    """How rare is the step of the mean from the stretch before ``a`` to the trouble, in what the other channels do not explain?"""
    n, s = len(z) - a, _sums(besides(z, a, busy))
    i = stretches(a, n, n, busy)
    return _rare(np.abs(s[i + n] - 2 * s[i] + s[i - n]) / n) if a >= n else np.zeros(z.shape[1])


def first_day(x: np.ndarray, a: int, times: pd.DatetimeIndex) -> np.ndarray:
    """The order of ``pilot rank`` for events longer than two hours. ``x`` has nan where nothing came."""
    start = times[a]
    lo, hi, t0 = start - rc.BEFORE, min(times[-1], start + rc.CAP), times[0].floor("D")
    i, j = int((lo - t0) // rc.BIN), int((hi - t0) // rc.BIN)
    w = next(q for q in rc.LENGTHS if q >= j - i + 1)
    warm = rc.WARMUP_BINS if i >= 3 * rc.WARMUP_BINS else rc.ENV_BINS
    starts, out = rc.null_starts(np.ones(i, dtype=bool), w, warm), np.zeros(x.shape[1])
    for c in range(x.shape[1]):
        s = pd.Series(x[:, c], times).dropna().loc[:hi]
        err = rc.ChannelErrors(rc.bin_series(s, t0, j + 1))
        null = np.sort(maximum_filter1d(err.series[:, :i], w, axis=1, origin=-(w // 2))[:, starts], axis=1)
        now = rc.window_error(err, i, j, s.loc[max(lo, t0 + rc.BIN * j):hi])
        out[c] = sum(rc.rarity(now[k], null[k]) for k in range(2) if null[k, -1] >= 0)
    return out


def first_hours(v: np.ndarray, a: int, n: int) -> np.ndarray:
    """The order of ``pilot rank`` for short events, on the first ``n`` samples."""
    v, b, avoid = v[:a + n], min(len(v), a + n), np.zeros(min(len(v), a + n), dtype=bool)
    alone = np.array([plant_score(v[:, c], a, b, avoid) for c in range(v.shape[1])])
    return np.max([unexplained.order(unexplained.scores(v, a, b, avoid), alone), unexplained.levels(v, a, b, avoid), unexplained.stillness(v, a, b, avoid)], axis=0)


def scored(x: np.ndarray, a: int, times: pd.DatetimeIndex) -> dict[str, np.ndarray]:
    """Every method's score per channel for the samples from ``a`` on."""
    v = pd.DataFrame(x).ffill().bfill().to_numpy(float)
    z = standard(v, a)
    day, hours = first_day(x, a, times), first_hours(v, a, int(rc.BEFORE / (times[1] - times[0])))
    mean, sd = v[:a].mean(0), np.maximum(v[:a].std(0), 1e-9)
    return {"new": day + hours + restless(z, a) + shifted(z, a), "now": day, "first two hours": hours, "z of the mean": np.abs(v[a:].mean(0) - mean) / sd,
            "largest z": (np.abs(v[a:] - mean) / sd).max(0), "BARO": baro(v[:a], v[a:])}


# --------------------------------------------------------------------------- #
# The river
# --------------------------------------------------------------------------- #


def table(root: Path, years: tuple[int, ...] | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """What the sensors sent, side by side; where a technician found one sensor wrong; where a value is under any mark; where it is
    not to be used at all."""
    parts = []
    for year in years or YEARS:
        d = pd.read_parquet(root / f"CSU_ROSS_{year}_raw.parquet", columns=["DateTime_UTC", "site", "parameter", "value_raw", "user_qc_flag", "qc_status"])
        kinds = {f: {q.strip() for q in re.split(r"[;\n]+", f) if q.strip()} for f in d["user_qc_flag"].dropna().unique()}
        bad = d["qc_status"].isin(("OMIT", "FLAGGED"))
        own = d["user_qc_flag"].isin([f for f, k in kinds.items() if k & WRONG and not k & WHOLE])
        parts.append(pd.DataFrame({"t": d["DateTime_UTC"].dt.tz_localize(None).dt.round(STEP), "c": d["site"] + "/" + d["parameter"], "v": d["value_raw"], "one": bad & own, "any": bad,
                                   "omit": d["qc_status"] == "OMIT"}))
    d = pd.concat(parts)
    d[["one", "any", "omit"]] = d[["one", "any", "omit"]].astype(np.int8)
    d = d.drop_duplicates(["t", "c"], keep="last")
    at = pd.date_range(d["t"].min(), d["t"].max(), freq=STEP)
    v = d.pivot(index="t", columns="c", values="v").reindex(at)
    return v, *(d.pivot(index="t", columns="c", values=k).reindex(at)[v.columns] > 0 for k in ("one", "any", "omit"))


def troubles(one: np.ndarray) -> list[dict]:
    """Every trouble of one sensor for more than two hours: (first sample, end, channel). No value is looked at."""
    out = []
    for c in range(one.shape[1]):
        edge = np.flatnonzero(np.diff(np.r_[False, one[:, c], False].astype(int))).reshape(-1, 2)
        joined: list[list[int]] = []
        for a, b in edge:
            if joined and a - joined[-1][1] < SAME:
                joined[-1][1] = b
            else:
                joined.append([a, b])
        last = -APART
        for a, b in joined:
            if a - last >= APART and b - a >= SHORTEST:
                out.append({"a": int(a), "b": int(b), "c": c})
            last = b
    return sorted(out, key=lambda j: (j["a"], j["c"]))


def usable(v: np.ndarray, marked: np.ndarray, job: dict) -> tuple[int, np.ndarray] | None:
    """(samples of past, channels to rank): those that sent most of the time, moved in the past and are under no mark, and the sensor itself."""
    a, b, c = job["a"], min(job["b"], job["a"] + LONGEST), job["c"]
    past = next((p for p in PASTS if a >= p and np.isnan(v[a - p:a, c]).mean() <= GAPS), None)
    if past is None or np.isnan(v[a:b, c]).mean() > OWN_GAPS:
        return None
    before = v[a - past:a]
    keep = (np.isnan(before).mean(0) <= GAPS) & (np.isnan(v[a:b]).mean(0) <= GAPS) & (marked[a:b].mean(0) <= UNDER_NOTE)
    keep[c] = True
    for k in np.flatnonzero(keep):
        keep[k] = np.nanmax(before[:, k]) > np.nanmin(before[:, k])
    return (past, keep) if keep[c] and keep.sum() >= CHANNELS else None


_data: list = []


def _open(root: Path, years: tuple[int, ...]) -> None:
    v, _, marked, omit = table(root, years)
    _data[:] = [v, marked.to_numpy(), omit.to_numpy()]


def one(job: dict, score: Callable = scored) -> dict | None:
    """One trouble."""
    v, marked, omit = _data
    x = v.to_numpy()
    if not (ready := usable(x, marked, job)):
        return None
    past, keep = ready
    a, b = job["a"], min(job["b"], job["a"] + LONGEST)
    names, n = [v.columns[k] for k in np.flatnonzero(keep)], int(keep.sum())
    good, rng = np.flatnonzero(keep) == job["c"], np.random.default_rng(SEED + a)
    row = {"start": str(v.index[a]), "hours": (job["b"] - a) / 4, "past days": past // DAY, "channels": n, "named": v.columns[job["c"]], "chance": 3 / n,
           "omitted": float(omit[a:b, job["c"]].mean())}
    for method, s in score(x[a - past:b, keep], past, v.index[a - past:b]).items():
        top = np.array([good[np.lexsort((rng.permutation(n), -s))[:3]] for _ in range(TIES)])
        row[method] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "names": [names[i] for i in np.argsort(-s, kind="stable")[:3]]}
    return row


def share(rows: list[dict], what: str = "in3", methods: tuple[str, ...] = METHODS) -> dict[str, float]:
    return {"troubles": len(rows)} | ({m: float(np.mean([r[m][what] for r in rows])) for m in methods} | {"chance": float(np.mean([r["chance"] for r in rows]))} if rows else {})


def lead(rows: list[dict], other: str, draws: int = 10_000) -> list[float]:
    """The lead of ``new`` in the first three, 2.5%, middle and 97.5%, with whole weeks drawn."""
    d = pd.Series([r["new"]["in3"] - r[other]["in3"] for r in rows])
    weeks = d.groupby(pd.to_datetime([r["start"] for r in rows]).to_period("W")).agg(["sum", "size"]).to_numpy()
    total = weeks[np.random.default_rng(SEED).integers(0, len(weeks), (draws, len(weeks)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def groups(rows: list[dict], methods: tuple[str, ...] = METHODS) -> dict:
    parts = {"up to 8 hours": lambda r: r["hours"] <= 8, "8 hours to 2 days": lambda r: 8 < r["hours"] <= 48, "longer than 2 days": lambda r: r["hours"] > 48,
             "not to be used": lambda r: r["omitted"] > 0.5, "to be used with care": lambda r: r["omitted"] <= 0.5}
    out = {k: share([r for r in rows if f(r)], methods=methods) for k, f in parts.items()}
    for k in sorted({r["named"].split("/")[1] for r in rows}):
        out[k] = share([r for r in rows if r["named"].endswith("/" + k)], methods=methods)
    seen: dict = {}
    for r in rows:  # the same sensor may fail again and again for the same reason
        seen.setdefault((r["named"], r["start"][:4]), r)
    return out | {"first trouble of each sensor and year": share(list(seen.values()), methods=methods)}


def run(root: Path, workers: int = 4) -> dict:
    jobs = troubles(table(root)[1].to_numpy())
    with ProcessPoolExecutor(workers, initializer=_open, initargs=(root, YEARS)) as pool:  # a new process on Windows and macOS reads the module afresh
        rows = [r for r in pool.map(one, jobs, chunksize=2) if r]
    ahead = {m: lead(rows, m) for m in METHODS[1:]}
    out = {"in3": share(rows), "first": share(rows, "first"), "lead": ahead, "groups": groups(rows)}
    out["question 1"] = {"half in the first three": out["in3"]["new"] >= 0.5, "more often than every simple method": min(ahead[m][0] for m in SIMPLE) > 0}
    out["question 2"] = {"more often than the order now": ahead["now"][0] > 0}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out | {"cases": rows}


def count(root: Path, years: tuple[int, ...] | None = None) -> dict:
    """What can be used, from the marks and from which values are there."""
    v, wrong, marked, _ = table(root, years)
    x, m = v.to_numpy(), marked.to_numpy()
    jobs = troubles(wrong.to_numpy())
    rows = [(j, u) for j in jobs if (u := usable(x, m, j))]
    hours = np.array([(j["b"] - j["a"]) / 4 for j, _ in rows])
    return {"sensors": v.shape[1], "found": len(jobs), "usable": len(rows), "hours": np.quantile(hours, [0.1, 0.25, 0.5, 0.75, 0.9]).tolist(),
            "channels": np.quantile([u[1].sum() for _, u in rows], [0, 0.25, 0.5, 0.75, 1]).tolist(), "past days": pd.Series([u[0] // DAY for _, u in rows]).value_counts().to_dict(),
            "years": pd.Series([v.index[j["a"]].year for j, _ in rows]).value_counts().sort_index().to_dict(), "weeks": len({v.index[j["a"]].to_period("W") for j, _ in rows}),
            "sensors that failed": len({j["c"] for j, _ in rows}), "kind": pd.Series([v.columns[j["c"]].split("/")[1] for j, _ in rows]).value_counts().to_dict()}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-065: which sensor failed for hours or days in the river?")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--count", action="store_true")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.json and a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    out = count(a.root) if a.count else run(a.root)
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: x for k, x in out.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
