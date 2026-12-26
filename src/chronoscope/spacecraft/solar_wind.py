"""
EXP-061: three spacecraft measure the same solar wind. When one of them is wrong, which one is it?

    python -m src.chronoscope.spacecraft.solar_wind --feed feed.csv --since T --until T --json out.json   # run once

Part A breaks one channel of real, newly recorded data (scripts/solar_wind_feed.py). Part B takes the moments at which one
spacecraft really leaves the other two. Every event is EVENT long and is scored as ``pilot rank`` does it, with the data up to its end.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.ranking import _not_explained, _short_score
from src.chronoscope.spacecraft.unexplained import STANDS_OUT

CRAFT = ("SOLAR1", "ACE", "IMAP")
FIELD = ("bt", "bx_gsm", "by_gsm", "bz_gsm")
QUANTITIES = (*FIELD, "proton_speed", "proton_density", "proton_temperature")
FAULTS = ("shift", "drift", "stuck", "noise")
METHODS = ("ours", "always explained", "before", "z of the mean", "largest z", "vote")
EVENT = pd.Timedelta("30min")
SIZE = 5.0  # a fault is this many times the usual difference between spacecraft
SENT = 20  # of the 30 minutes: the least that every spacecraft must have sent
APART, CLOSE = 5.0, 3.0  # part B: how far the odd one is, in usual differences and in distances between the other two
SEED = 61
BLOCK = "6h"
BEST_SO_FAR = 0.64  # EXP-059: the system that failed among the first three, real drones
LEAST = 40  # different moments


def feed(path: Path) -> dict[str, pd.Series]:
    df = pd.read_csv(path).drop_duplicates(["time_utc", "channel"], keep="last")
    df["time_utc"] = pd.to_datetime(df["time_utc"]).dt.tz_localize(None)
    return {c: g.set_index("time_utc")["value"].sort_index() for c, g in df.groupby("channel")}


def by_minute(series: dict[str, pd.Series], quantity: str) -> pd.DataFrame:
    """One quantity from the three spacecraft side by side."""
    out = {}
    for c in CRAFT:
        s = series[f"{c}_{quantity}"]
        s = s.set_axis(s.index.floor("min"))
        out[c] = s[~s.index.duplicated(keep="last")]
    return pd.DataFrame(out)


def distances(series: dict[str, pd.Series], quantity: str) -> pd.Series:
    """How far spacecraft are from the middle one of the three, whenever all three send."""
    w = by_minute(series, quantity).dropna()
    far = w.sub(w.median(axis=1), axis=0).abs().stack()
    return far[far > 0].droplevel(1)


def usual(far: pd.Series, until: pd.Timestamp) -> float:
    """The usual distance before ``until``."""
    past = far.iloc[:far.index.searchsorted(until)]
    return float(past.median()) if len(past) else 0.0


def sent(s: pd.Series, a: pd.Timestamp) -> int:
    return int(s.index.searchsorted(a + EVENT, "right") - s.index.searchsorted(a))


def all_send(series: dict[str, pd.Series], a: pd.Timestamp) -> bool:
    return all(sent(s, a) >= SENT for s in series.values())


def broken(s: pd.Series, a: pd.Timestamp, kind: str, size: float, rng: np.random.Generator) -> pd.Series:
    """The channel as it would look if it failed at ``a``; ``size`` in its own unit."""
    s = s.astype(float).copy()
    at = s.index[(s.index >= a) & (s.index <= a + EVENT)]
    sign = rng.choice([-1.0, 1.0])
    if kind == "stuck":
        s.loc[at] = s.loc[:a - pd.Timedelta(1)].iloc[-1]
    elif kind == "noise":
        s.loc[at] += rng.normal(0, size, len(at))
    else:
        s.loc[at] += sign * size * (1.0 if kind == "shift" else ((at - a) / EVENT).to_numpy())
    return s


def vote(series: dict[str, pd.Series], a: pd.Timestamp) -> dict[str, float]:
    """The rule made for this question: how far each spacecraft is from the median of the other two, in its own usual distances."""
    out = {}
    for q in QUANTITIES:
        w = by_minute(series, q).loc[:a + EVENT].ffill(limit=5)
        for c in CRAFT:
            d = w[c] - w.drop(columns=c).mean(axis=1, skipna=False)
            past, now = d.loc[:a - pd.Timedelta(1)].dropna(), d.loc[a:].dropna()
            sd = 1.4826 * (past - past.median()).abs().median() if len(past) else 0.0
            out[f"{c}_{q}"] = abs(now.mean() - past.median()) / sd if len(now) and sd > 0 else 0.0
    return out


def scored(series: dict[str, pd.Series], a: pd.Timestamp) -> dict[str, dict[str, float]]:
    """Every method's score per channel for the event at ``a``. ``ours`` and ``before`` are what ``pilot rank`` calculates, now and
    up to 0.2.0. ``always explained``: ``ours`` without EXP-060's repair, a side count."""
    b = a + EVENT
    cut = {c: s.loc[:b] for c, s in series.items()}
    alone = {c: _short_score([s], a, b, [], "numeric", {})[0] for c, s in cut.items()}
    rest = _not_explained({c: [s] for c, s in cut.items()}, a, b, []) or alone
    mean, largest = {}, {}
    for c, s in cut.items():
        past, now = s.loc[:a - pd.Timedelta(1)], s.loc[a:]
        z = (now - past.mean()) / max(past.std(), 1e-9)
        mean[c], largest[c] = (abs(z.mean()), z.abs().max()) if len(z) else (0.0, 0.0)
    return {"ours": rest if max(alone.values()) >= STANDS_OUT else alone, "always explained": rest, "before": alone, "z of the mean": mean, "largest z": largest, "vote": vote(cut, a)}


def judged(scores: dict[str, dict[str, float]], craft: str, quantity: str) -> dict:
    out = {}
    for m, x in scores.items():
        order = sorted(x, key=lambda c: -x[c])
        out[m] = {"craft": order[0].startswith(craft + "_"), "channel": order[0] == f"{craft}_{quantity}",
                  "in3": f"{craft}_{quantity}" in order[:3], "names": order[:3], "top": float(x[order[0]])}
    return out


def one(job: tuple) -> dict:
    series, a, craft, quantity, kind, seed, size = job
    name = f"{craft}_{quantity}"
    if kind != "real":
        series = series | {name: broken(series[name], a, kind, size * usual(distances(series, quantity), a), np.random.default_rng(seed))}
    return {"start": str(a), "craft": craft, "quantity": quantity, "kind": kind, **judged(scored(series, a), craft, quantity)}


def moments(series: dict[str, pd.Series], since: pd.Timestamp, until: pd.Timestamp, n: int, rng: np.random.Generator) -> list[pd.Timestamp]:
    """``n`` moments, spread at random over the times at which all three spacecraft send."""
    at = [t for t in pd.date_range(since, until - EVENT, freq="10min") if all_send(series, t)]
    return sorted(at[i] for i in rng.permutation(len(at))[:n])


def odd(three: list[pd.Series], t: pd.Timestamp, u: float) -> str | None:
    """The spacecraft that is away from the other two for the EVENT from ``t``, if one is."""
    if u <= 0 or min(sent(s, t) for s in three) < SENT:
        return None
    v = np.array([s.loc[t:t + EVENT].median() for s in three])
    i = np.argsort(v)
    low, high = v[i[1]] - v[i[0]], v[i[2]] - v[i[1]]
    k, far, near = (i[0], low, high) if low > high else (i[2], high, low)
    return CRAFT[k] if far >= APART * u and far >= CLOSE * near else None


def disagreements(series: dict[str, pd.Series], since: pd.Timestamp, until: pd.Timestamp) -> list[tuple[pd.Timestamp, str, str]]:
    """(start, spacecraft, quantity): for a whole EVENT the middle value of one spacecraft is APART usual differences and CLOSE times
    the others' distance away, and in the half hour before it was not. After one, the same quantity counts again after 2 hours."""
    out = []
    for q in QUANTITIES:
        three = [series[f"{c}_{q}"] for c in CRAFT]
        free, far_past = since, distances(series, q)
        for t in pd.date_range(since, until - EVENT, freq="10min"):
            if t >= free:
                u = usual(far_past, t)
                c = odd(three, t, u)
                if c and odd(three, t - EVENT, u) != c:
                    out.append((t, c, q))
                    free = t + pd.Timedelta("2h")
    return sorted(out)


def lead(rows: list[dict], other: str, draws: int = 2000) -> list[float]:
    """The lead of ``ours`` over another method in naming the spacecraft: 2.5%, middle, 97.5%, with whole BLOCKs of time drawn."""
    d = pd.Series([float(r["ours"]["craft"]) - float(r[other]["craft"]) for r in rows])
    blocks = d.groupby(pd.DatetimeIndex([r["start"] for r in rows]).floor(BLOCK)).agg(["sum", "size"]).to_numpy()
    pick = np.random.default_rng(SEED).integers(0, len(blocks), (draws, len(blocks)))
    total = blocks[pick].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def share(rows: list[dict], what: str) -> dict[str, float]:
    return {m: float(np.mean([r[m][what] for r in rows])) for m in METHODS} if rows else {}


def run(series: dict[str, pd.Series], since: pd.Timestamp, until: pd.Timestamp, repeats: int, size: float = SIZE, workers: int = 4) -> dict:
    rng = np.random.default_rng(SEED)
    cases = [(c, q, k) for c in CRAFT for q in QUANTITIES for k in FAULTS] * repeats
    at = moments(series, since, until, len(cases), rng)
    if not at:
        raise SystemExit("the three spacecraft never sent at the same time")
    at = [at[i % len(at)] for i in rng.permutation(len(cases))]
    jobs = [(series, t, *c, SEED + i, size) for i, (t, c) in enumerate(zip(at, cases, strict=True))]
    real = disagreements(series, since, until)
    jobs += [(series, t, c, q, "real", 0, size) for t, c, q in real]
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(one, jobs, chunksize=4))
    staged, real = [r for r in rows if r["kind"] != "real"], [r for r in rows if r["kind"] == "real"]
    out = {"since": str(since), "until": str(until), "size": size}
    for name, part in (("A", staged), ("B", real)):
        out[name] = {"events": len(part), **{w: share(part, w) for w in ("craft", "channel", "in3")},
                     **{f"by {g}": {str(v): {"events": len(p)} | share(p, "craft") for v in sorted({r[g] for r in part}) for p in [[r for r in part if r[g] == v]]}
                        for g in ("kind", "craft", "quantity")} | {"moments": len({r["start"] for r in part})}}
    ahead = {m: lead(staged, m) for m in METHODS[1:]}
    out["lead"] = ahead
    out["question 1"] = {"broken channel in the first three at least as often as the best so far": out["A"]["in3"]["ours"] >= BEST_SO_FAR,
                         "spacecraft named more often than by either z-score": min(ahead["z of the mean"][0], ahead["largest z"][0]) > 0}
    out["question 2"] = {"spacecraft named more often than by the vote of two against one": ahead["vote"][0] > 0}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "TOO FEW MOMENTS" if out["A"]["moments"] < LEAST else "PASS" if all(out[q].values()) else "FAIL"
    return out | {"cases": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-061: which of three spacecraft is wrong?")
    p.add_argument("--feed", required=True, type=Path)
    p.add_argument("--since", required=True, type=pd.Timestamp)
    p.add_argument("--until", required=True, type=pd.Timestamp)
    p.add_argument("--repeats", type=int, default=4, help="how often each of the 84 faults is made (default 4)")
    p.add_argument("--size", type=float, default=SIZE)
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(feed(a.feed), a.since, a.until, a.repeats, a.size)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
