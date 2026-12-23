"""
EXP-053: a trouble that keeps coming back. What is unusual just before every return, and not at other times?

Practice: the wind farms of EXP-052 up to 2022 (Penmanshiel) and 2024 (Kelmarsh). The test: Penmanshiel in 2023 and 2024 (zenodo 16807304,
CC BY 4.0, Cubico Sustainable Investments), read with ``long_events``. A problem = stops for the same part of a turbine, at most GAP apart.

    python -m src.chronoscope.spacecraft.returning --data FOLDER --farms K P --fetch
    python -m src.chronoscope.spacecraft.returning --data FOLDER --farms K P --until 2023 --json practice.json
    python -m src.chronoscope.spacecraft.returning --data FOLDER --farms P --since 2023 --json test.json  # the test, run once
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.spacecraft import long_events as le
from src.chronoscope.spacecraft.eirsat import luck
from src.chronoscope.spacecraft.short_faults import plant_score

SEED = 53
GAP, APART = 7 * le.DAY, pd.Timedelta(minutes=30)  # between the stops of one problem; stops closer than APART count as one
RECORD = {"K": le.RECORD["K"], "P": "https://zenodo.org/records/16807304"}
WINDOW = 3  # samples: the half hour that ends with a stop
RIDGE = 0.01
SCORES = ("every return", "last return only", "pilot rank, last return", "every return, each sensor alone")


def problems(s: pd.DataFrame) -> list[dict]:
    """Stops for the same part of a turbine, at most GAP apart, at least two of them APART from each other."""
    out = []
    for (wt, p), g in s.groupby(["turbine", "part"]):
        for _, q in g.groupby((g["at"].diff() > GAP).cumsum()):
            at = [q["at"].iloc[0]]
            for t in q["at"]:
                if t - at[-1] >= APART:
                    at.append(t)
            if len(at) > 1:
                axes = set(q.axis.dropna())
                out.append({"turbine": wt, "part": p, "at": at, "sensors": sorted(le.AXIS[axes.pop()] if len(axes) == 1 else le.PARTS[p])})
    return out


def left_over(v: np.ndarray, past: np.ndarray, ridge: float = RIDGE) -> np.ndarray:
    """What is left of every column, in standard deviations, after a ridge regression on all the others (fitted where ``past``)."""
    mean, sd = v[past].mean(0), v[past].std(0)
    live = sd > 1e-9
    z = (v - mean) / np.where(live, sd, 1.0) * live
    inverse = np.linalg.inv(np.cov(z[past].T) + ridge * np.eye(z.shape[1]))
    return z @ inverse / np.diag(inverse)


def rarities(q: np.ndarray, ok: np.ndarray, a: int, ends: list[int]) -> np.ndarray:
    """(returns, columns): how rare the largest of |q| in the WINDOW samples up to each of ``ends`` is, among all such windows before
    ``a``, as -log10 of the share that reaches it. Only samples marked ``ok`` count; returns without one are left out."""
    size = np.where(ok[:, None], np.abs(q), -1.0)
    top = maximum_filter1d(size, WINDOW, axis=0, origin=(WINDOW - 1) // 2)  # the sample itself and those before it
    past = np.sort(top[WINDOW:a][ok[WINDOW:a]], axis=0)
    now = np.array([top[i] for i in ends if ok[max(0, i - WINDOW + 1):i + 1].any()]).reshape(-1, q.shape[1])
    reach = len(past) - np.array([np.searchsorted(past[:, c], now[:, c]) for c in range(q.shape[1])]).T.reshape(now.shape)
    return -np.log10((reach + 1) / (len(past) + 1))


def common(each: np.ndarray) -> np.ndarray:
    """Per column: the mean rarity over the half of the returns in which it was rarest (a trouble does not show every time)."""
    return np.sort(each, axis=0)[-max(1, len(each) // 2):].mean(0)


def scores(x: pd.DataFrame, at: list[pd.Timestamp]) -> tuple[list[str], np.ndarray] | None:
    """(channels, scores in the order of SCORES) for a problem that returned at the times ``at``; None with too few samples."""
    ends = [int(x.index.searchsorted(t.floor(le.STEP))) for t in at]
    a = ends[0] - WINDOW + 1
    ok = (x["Power"] > le.RUNNING).to_numpy() & x[le.CONDITION[1]].notna().to_numpy()
    if a < 1 or ok[:a].sum() < le.LEAST_PAST:
        return None
    names = [c for c in le.RANKED if c in x and x[c][:a][ok[:a]].notna().mean() > 0.5]
    v = x[names].ffill().fillna(0.0).to_numpy()
    past = ok.copy()
    past[a:] = False
    each = rarities(left_over(v, past), ok, a, ends)
    if len(each) < 2:
        return None
    alone = rarities(v - v[past].mean(0), ok, a, ends)
    i = max(k for k in ends if ok[k - WINDOW + 1:k + 1].any())
    run = np.flatnonzero(ok[:i + 1])  # today: the last return marked as a short event, on running samples
    j = int((run > i - WINDOW).sum())
    one = np.array([plant_score(v[run, c], len(run) - j, len(run)) for c in range(len(names))])
    return names, np.stack([common(each), each[-1], one, common(alone)])


def _run(job: tuple[str, dict, list]) -> list[dict]:
    """The problem, and up to le.HEALTHY times the same pattern of moments earlier, far from every stop for a part."""
    folder, e, busy = job
    at, out = e["at"], []
    x = le.read(Path(folder), e["turbine"], at[0], at[-1])
    rng = np.random.default_rng([SEED, *e["turbine"].encode(), int(at[0].value // 10**9)])

    def one(times: list[pd.Timestamp], healthy: bool) -> bool:
        got = scores(x.loc[:times[-1]], times)
        if got is None:
            return False
        names, s = got
        tie = rng.permutation(len(names))
        out.append({**e, "at": [str(t) for t in times], "healthy": healthy, "channels": names,
                    "order": {m: [names[i] for i in np.lexsort((tie, -s[k]))] for k, m in enumerate(SCORES)}})
        return True

    if not one(at, False):
        return out
    n, first = at[-1] - at[0], x.index[0] + le.LEAST_PAST * le.STEP
    last, done = at[0] - le.QUIET - n, 0
    for u in rng.random(200) if last > first else ():
        t = first + u * (last - first)
        if done < le.HEALTHY and not any(t - le.QUIET < q < t + n + le.QUIET for q in busy):
            done += one([t + (k - at[0]) for k in at], True)
    return out


def summary(rows: list[dict]) -> dict:
    events, healthy = [r for r in rows if not r["healthy"]], [r for r in rows if r["healthy"]]
    out: dict = {"problems": len(events), "turbines": len({r["turbine"] for r in events}), "healthy": len(healthy), "scores": {}}
    hit = []
    for r in events:
        n, k = len(r["channels"]), len(set(r["sensors"]) & set(r["channels"]))
        hit.append(1 - comb(n - k, 3) / comb(n, 3))
    for m in SCORES:
        place = [min([i + 1 for i, c in enumerate(r["order"][m]) if c in r["sensors"]], default=99) for r in events]
        usual = [float(np.mean([bool(set(r["sensors"]) & set(h["order"][m][:3])) for h in healthy])) for r in events]
        other = [[bool(set(r["sensors"]) & set(q["order"][m][:3])) for q in events if q["part"] != r["part"]] for r in events]
        others = [float(np.mean(q)) if q else 0.0 for q in other]  # the same sensors at the stops for another part
        right = sum(p <= 3 for p in place)
        by = {p: f"{sum(q <= 3 for q, r in zip(place, events, strict=True) if r['part'] == p)} of {sum(r['part'] == p for r in events)}"
              for p in sorted({r["part"] for r in events})}
        out["scores"][m] = {"right": right, "first": sum(p == 1 for p in place), "by part": by, "by random order": luck(hit, right),
                            "on healthy stretches": round(sum(usual), 1), "as often on healthy ones": luck(usual, right),
                            "at stops for another part": round(sum(others), 1), "as often there": luck(others, right), "place": place}
    new, old = out["scores"][SCORES[0]], out["scores"][SCORES[2]]["right"]
    out["marks"] = {"half right": new["right"] >= le.SHARE * len(events), "lead": new["right"] >= old + le.LEAD,
                    "chance": new["by random order"] < le.CHANCE, "healthy": new["as often on healthy ones"] < le.CHANCE, "another part": new["as often there"] < le.CHANCE}
    out["verdict"] = "PASS" if all(out["marks"].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-053: a trouble that keeps coming back")
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--farms", nargs="+", required=True, choices=sorted(le.RECORD))
    p.add_argument("--since", type=int, default=2000)
    p.add_argument("--until", type=int, default=2100, help="only problems that began before this year")
    p.add_argument("--json", type=Path)
    p.add_argument("--fetch", action="store_true", help="get the measurements that the problems need")
    a = p.parse_args(argv)
    if a.fetch:
        for f in a.farms:
            le.fetch(RECORD[f], f, a.data, problems)
        return
    if a.json is None:
        p.error("--json is missing")
    if a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    s = le.stops(sorted(a.data.glob("Status_*.csv")))
    s = s[s.turbine.str[0].isin(a.farms)]
    jobs = [(str(a.data), e, list(s["at"][s.turbine == e["turbine"]])) for e in problems(s) if a.since <= e["at"][0].year < a.until]
    with ProcessPoolExecutor(4) as ex:
        rows = [r for got in ex.map(_run, jobs) for r in got]
    out = {"in the log": len(jobs), **summary(rows)}
    a.json.write_text(json.dumps({**out, "rows": rows}, indent=1, default=str), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
