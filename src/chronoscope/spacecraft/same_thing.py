"""
EXP-080: a team says which channels measure the same. Does that help to name the broken one?

    python -m src.chronoscope.spacecraft.same_thing --feed feed.csv --since T --until T --json out.json   # run once

``group_score`` compares the channels of one group with each other. Every channel of a group moves with the thing that is measured, so a
change that all show is no fault, and one that a single channel shows is. Four things are looked at: how far the mean of the event and that of
its second half are from the time just before, the mean itself (the start may be marked too late), and how rough the channel is. How much the channels of the group usually differ in
them is learned from earlier stretches. What counts is how much less unusual the whole group would be if this one channel were left out of it.
A channel that repeats one value for half the event is compared with how long it did that before.

The faults are EXP-061's (spacecraft/solar_wind.py), on solar wind recorded afterwards.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot import ranking as pr
from src.chronoscope.spacecraft import solar_wind as sw

GROUPS = {q: [f"{c}_{q}" for c in sw.CRAFT] for q in sw.QUANTITIES}  # what a team would write down
STEP = pd.Timedelta("1min")
CARRY = 5  # steps that a value is kept when a channel sends nothing
EVERY = 5  # steps between two earlier stretches
TAILS = 4.0  # how often large differences are ordinary: the degrees of freedom of a t distribution
CUT = 0.98  # of the earlier differences; larger ones count as this when the usual spread is learned
LEAST_PAST = 100  # earlier stretches
METHODS = ("new", "group alone", "today", "before", "vote", "vote since before", "z of the mean", "largest z")
BEST_CHANNEL, BEST_CRAFT = 0.52, 0.54  # EXP-061: the vote, and the order up to 0.2.0
SEED = 80
LATE = pd.Timedelta("10min")
CHECKS = {"half the size": (sw.SIZE / 2, pd.Timedelta(0)), "start marked 10 minutes late": (sw.SIZE, LATE)}


def looks(x: np.ndarray, before: int, floor: np.ndarray) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray]:
    """For stretches (stretch, sample, channel) with ``before`` samples ahead of the event: the four looks, how much the thing itself
    moves (the middle channel's spread), and the longest run of repeated values."""
    event, was = x[:, before:], x[:, :before].mean(axis=1)
    step = np.diff(event, axis=1)
    changes = {"mean": event.mean(axis=1) - was, "second half": event[:, event.shape[1] // 2:].mean(axis=1) - was, "level": event.mean(axis=1),
               "rough": np.log(np.sqrt((step**2).mean(axis=1)) + floor)}
    run = longest = np.zeros((len(x), x.shape[2]))
    for i in range(step.shape[1]):
        run = (run + 1) * (step[:, i] == 0)
        longest = np.maximum(longest, run)
    return changes, np.median(x.std(axis=1), axis=1), longest


def without(past: np.ndarray, now: np.ndarray) -> np.ndarray:
    """How much more likely the group's differences ``now`` become, per channel, once that channel may have any value (log of a t density)."""
    middle = np.median(past, axis=0)
    past, now = past - middle, now - middle
    most = np.quantile(np.abs(past), CUT, axis=0)
    past = np.clip(past, -most, most)
    spread = past.T @ past / len(past)
    spread[np.diag_indices_from(spread)] *= 1 + 1e-4
    spread[np.diag_indices_from(spread)] += 1e-12
    precision = np.linalg.inv(spread)
    whole = now @ precision @ now
    rest = np.maximum(whole - (precision @ now) ** 2 / np.diag(precision), 0)
    return (TAILS + len(now)) / 2 * (np.log1p(whole / TAILS) - np.log1p(rest / TAILS))


def group_score(series: dict[str, pd.Series], group: list[str], a: pd.Timestamp, b: pd.Timestamp) -> dict[str, float]:
    """The score of every channel of a group for the event from ``a`` to ``b``; 0 where a channel is silent or there is too little to learn from."""
    zero = dict.fromkeys(group, 0.0)
    n = int((b - a) / STEP) + 1
    before = n - 1
    first = min(series[c].index[0] for c in group)
    at = pd.date_range(a - STEP * int((a - first) / STEP), b, freq=STEP)
    w = pd.DataFrame({c: (s := series[c].set_axis(series[c].index.floor(STEP)))[~s.index.duplicated(keep="last")].reindex(at) for c in group})
    v = w.ffill(limit=CARRY).to_numpy(float)
    size = before + n
    if len(v) < 2 * size:
        return zero
    here = pd.DataFrame(v[-size:]).ffill().bfill().to_numpy()
    begin = np.arange(0, len(v) - n - size + 1, EVERY)  # they end before the event begins
    past = np.lib.stride_tricks.sliding_window_view(v, size, axis=0)[begin].transpose(0, 2, 1)
    past = past[np.isfinite(past).all(axis=(1, 2))]
    if len(past) < LEAST_PAST or not np.isfinite(here).all():
        return zero
    floor = 1e-3 * past.std(axis=(0, 1)) + 1e-12
    was, moved, still = looks(past, before, floor)
    now, moves, stands = looks(here[None], before, floor)
    usual = np.median(moved)
    score = np.zeros(len(group))
    for k in was:
        x, y = was[k], now[k][0]
        if k != "rough":  # when the thing itself moves a lot, its instruments differ more
            x, y = x / np.sqrt(usual / 2 + moved + 1e-12)[:, None], y / np.sqrt(usual / 2 + moves[0] + 1e-12)
        score = np.maximum(score, without(x, y))
    rare = np.log((1 + len(still)) / (1 + (still >= stands[0]).sum(axis=0)))
    return dict(zip(group, map(float, np.where(stands[0] >= n / 2, np.maximum(score, rare), score)), strict=True))


def today(series: dict[str, pd.Series], a: pd.Timestamp, b: pd.Timestamp) -> tuple[dict[str, float], dict[str, float]]:
    """(the score that ``pilot rank`` puts short events in order by, the one up to 0.2.0)."""
    cut = {c: [s] for c, s in series.items()}
    alone = {c: pr._short_score(q, a, b, [], "numeric", {})[0] for c, q in cut.items()}
    grid = pr._side_by_side(cut, a, b, [])
    rest = pr._explained_by(pr._rest, cut, a, b, grid) if max(alone.values()) >= pr.STANDS_OUT else {}
    steady, still = (pr._explained_by(f, cut, a, b, grid) for f in (pr._steady, pr._still))
    hints = pr._hints(alone, cut, a, b, grid)
    return {c: max(steady.get(c, 0.0), still.get(c, 0.0), rest.get(c, alone[c])) + hints.get(c, 0.0) for c in cut}, alone


def vote_since_before(series: dict[str, pd.Series], a: pd.Timestamp, b: pd.Timestamp) -> dict[str, float]:
    """The simple rule with the same knowledge: how far a channel's distance from the mean of the others moved since the time just before, in
    its usual such moves."""
    out, n = {}, int((b - a) / STEP)
    for group in GROUPS.values():
        w = pd.DataFrame({c: (s := series[c].set_axis(series[c].index.floor(STEP)))[~s.index.duplicated(keep="last")] for c in group}).loc[:b].asfreq(STEP).ffill(limit=CARRY)
        for c in group:
            d = w[c] - w.drop(columns=c).mean(axis=1, skipna=False)
            m = d.rolling(n, min_periods=n // 2).mean()
            move = (m - m.shift(n)).dropna()
            past = move.loc[:a - STEP]
            sd = 1.4826 * (past - past.median()).abs().median() if len(past) else 0.0
            out[c] = float(abs(move.iloc[-1] - past.median()) / sd) if sd > 0 and len(move) and move.index[-1] >= a else 0.0
    return out


def scored(series: dict[str, pd.Series], a: pd.Timestamp) -> dict[str, dict[str, float]]:
    b = a + sw.EVENT
    cut = {c: s.loc[:b] for c, s in series.items()}
    now, before = today(cut, a, b)
    group = {c: x for g in GROUPS.values() for c, x in group_score(cut, g, a, b).items()}
    simple = sw.scored(cut, a)
    return {"new": {c: group[c] + now[c] for c in now}, "group alone": group, "today": now, "before": before, "vote": simple["vote"],
            "vote since before": vote_since_before(cut, a, b), "z of the mean": simple["z of the mean"], "largest z": simple["largest z"]}


def one(job: tuple) -> dict:
    series, a, craft, quantity, kind, seed, size, late = job
    name = f"{craft}_{quantity}"
    if kind != "real":
        series = series | {name: sw.broken(series[name], a, kind, size * sw.usual(sw.distances(series, quantity), a), np.random.default_rng(seed))}
    return {"start": str(a), "craft": craft, "quantity": quantity, "kind": kind, **sw.judged(scored(series, a + late), craft, quantity)}


def lead(rows: list[dict], what: str, other: str, draws: int = 2000) -> list[float]:
    """The lead of ``new`` over another method: 2.5%, middle, 97.5%, with whole 6-hour blocks of time drawn."""
    d = pd.Series([float(r["new"][what]) - float(r[other][what]) for r in rows])
    blocks = d.groupby(pd.DatetimeIndex([r["start"] for r in rows]).floor(sw.BLOCK)).agg(["sum", "size"]).to_numpy()
    total = blocks[np.random.default_rng(SEED).integers(0, len(blocks), (draws, len(blocks)))].sum(axis=1)
    return [float(x) for x in np.quantile(total[:, 0] / total[:, 1], [0.025, 0.5, 0.975])]


def table(rows: list[dict]) -> dict:
    share = {w: {m: float(np.mean([r[m][w] for r in rows])) for m in METHODS} for w in ("in3", "channel", "craft")} if rows else {}
    return {"events": len(rows), "moments": len({r["start"] for r in rows}), **share}


def run(series: dict[str, pd.Series], since: pd.Timestamp, until: pd.Timestamp, repeats: int, workers: int = 4, seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    cases = [(c, q, k) for c in sw.CRAFT for q in sw.QUANTITIES for k in sw.FAULTS] * repeats
    at = sw.moments(series, since, until, len(cases), rng)
    if not at:
        raise SystemExit("the three spacecraft never sent at the same time")
    at = [at[i % len(at)] for i in rng.permutation(len(cases))]
    sets = {"faults": [(series, t, *c, seed + i, sw.SIZE, pd.Timedelta(0)) for i, (t, c) in enumerate(zip(at, cases, strict=True))]}
    for name, (size, late) in CHECKS.items():  # a quarter of the faults again
        sets[name] = [(*j[:6], size, late) for j in sets["faults"][::4]]
    sets["real"] = [(series, t, c, q, "real", 0, sw.SIZE, pd.Timedelta(0)) for t, c, q in sw.disagreements(series, since, until)]
    with ProcessPoolExecutor(workers) as pool:
        rows = {k: list(pool.map(one, jobs, chunksize=4)) for k, jobs in sets.items()}
    faults = rows["faults"]
    out = {"since": str(since), "until": str(until), **{k: table(r) for k, r in rows.items()}}
    for g in ("kind", "craft", "quantity"):
        out[f"by {g}"] = {v: table([r for r in faults if r[g] == v]) for v in sorted({r[g] for r in faults})}
    out["lead"] = {w: {m: lead(faults, w, m) for m in METHODS[1:]} for w in ("in3", "craft")}
    got, ahead = out["faults"], out["lead"]
    out["question 1"] = {"broken channel in the first three for more than the best so far": got["in3"]["new"] > BEST_CHANNEL,
                         "right spacecraft first for more than the best so far": got["craft"]["new"] > BEST_CRAFT,
                         "channel: ahead of the vote and of today's order on the same faults": min(ahead["in3"]["vote"][0], ahead["in3"]["today"][0]) > 0,
                         "spacecraft: ahead of the order up to 0.2.0 and of today's on the same faults": min(ahead["craft"]["before"][0], ahead["craft"]["today"][0]) > 0}
    out["question 2"] = {"channel: ahead of the simple rule that knows the same": ahead["in3"]["vote since before"][0] > 0}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "TOO FEW MOMENTS" if got["moments"] < sw.LEAST else "PASS" if all(out[q].values()) else "FAIL"
    return out | {"cases": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-080: channels that measure the same, compared with each other")
    p.add_argument("--feed", required=True, type=Path)
    p.add_argument("--since", required=True, type=pd.Timestamp)
    p.add_argument("--until", required=True, type=pd.Timestamp)
    p.add_argument("--repeats", type=int, default=4, help="how often each of the 84 faults is made (default 4)")
    p.add_argument("--seed", type=int, default=SEED, help="another one for practice")
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error("--json names a new file: the test is run once")
    series = {c: s.loc[:a.until] for c, s in sw.feed(a.feed).items()}
    out = run(series, a.since, a.until, a.repeats, seed=a.seed)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
