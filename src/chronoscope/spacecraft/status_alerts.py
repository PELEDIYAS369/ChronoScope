"""Research code of EXP-077: a live alert that also listens to status signals (on or off, mode, error number), where one alone is enough. Not used
by the product.

Every status signal has its own memory. Two things count as a change, each once a day:
  appears    the signal is in a state that it was in on few earlier days;
  missing    a usual state has not come back for two hours of readings: a switch that stays off, or something that always moves and stops.
How rare it is: the share of earlier days with the same, and the share of earlier days on which this signal did anything as rare. The more common
of the two counts, so a signal that often shows something new stays quiet. The changes of all signals within an hour are added as squares; signals
that are named after errors are also looked at alone. All are ranked against every earlier day, and the levels set themselves every week as in
EXP-075. A message is sent by the rule of EXP-075 (measured values), by states that appear or by states that are missing, each with its own
allowance.

    python -m src.chronoscope.spacecraft.status_alerts --get ROOT          RXTE's housekeeping, shortened (about two hours)
    python -m src.chronoscope.spacecraft.status_alerts --count ROOT        signals and troubles of the test, nothing scored
    python -m src.chronoscope.spacecraft.status_alerts --test ROOT --json F    the test, once
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import jump_alerts as jumps
from src.chronoscope.spacecraft import rxte, self_learning
from src.chronoscope.spacecraft import space_alerts as whole

DAY, START, HOUR = jumps.DAY, jumps.START, jumps.HOUR
STATES = 12  # a signal that has shown more values than this is a measurement or a counter
MISSING, KNOWN, USUAL = 8, 30, 0.5  # two hours of readings; a usual state was there on 30 days and on half of all
LEAST, NEAR = 1.0, 0.3
VALUES, APPEARS, GONE = 1.0, 0.3, 0.2  # messages a month that each part may send
NAMED = re.compile(r"ERR|ABN|FAIL|WARN|ALARM|ANOM|FAULT|SAFE|TRIP|RESET|REBOOT|REJ|RJCT|TOUT|TIMEOUT|HALT|LOST|GIVEUP|(?<![A-Z])SHD\d", re.I)


class States(NamedTuple):
    """Runs of all status signals, sorted by signal; times in quarters of an hour."""

    names: list[str]
    signal: np.ndarray
    value: np.ndarray
    first: np.ndarray
    last: np.ndarray
    many: np.ndarray  # signal, day on which it showed many values within one observation
    there: dict[str, np.ndarray]  # table -> quarters of an hour with readings


# --------------------------------------------------------------------------- #
# Changes of one signal
# --------------------------------------------------------------------------- #


def changes(value: np.ndarray, first: np.ndarray, last: np.ndarray, there: np.ndarray, until: int = 10 ** 9) -> np.ndarray:
    """Rows (quarter of an hour, state, 0 appears or 1 missing, how rare). Every row uses earlier days only. Nothing after the day ``until``."""
    day = there // DAY
    begin = np.flatnonzero(np.diff(day, prepend=-1))
    n = np.arange(len(begin))
    a, b = np.searchsorted(there, first), np.searchsorted(there, last, side="right") - 1
    states, which = np.unique(value, return_inverse=True)
    new = np.full(len(states), len(there) - 1)
    np.minimum.at(new, which, np.minimum(a, len(there) - 1))
    order = np.argsort(new, kind="stable")[: STATES + 1]
    if len(order) > STATES:
        until = min(until, int(day[new[order[-1]]]))
    rows = []
    for i in order:
        k = which == i
        step = np.bincount(a[k], minlength=len(there) + 1) - np.bincount(b[k] + 1, minlength=len(there) + 1)
        on = np.cumsum(step)[: len(there)] > 0
        at = np.arange(len(there))
        seen = np.maximum.accumulate(np.where(on, at, -1))
        off = (seen >= 0) & (at - seen >= MISSING)
        days = np.logical_or.reduceat(on, begin)
        for kind, now in ((0, on), (1, off)):
            hit = np.logical_or.reduceat(now, begin)
            r = np.log10((n + 1) / (np.cumsum(hit) - hit + 1))
            if kind:
                known = np.cumsum(days) - days
                hit = hit & (known >= np.maximum(KNOWN, USUAL * n))
            g = np.flatnonzero(hit & (r >= LEAST))
            t = np.flatnonzero(now)
            rows += [(there[t[np.searchsorted(t, begin[d])]], states[i], kind, r[d], d) for d in g]
    if not rows:
        return np.zeros((0, 4))
    e = np.array(rows, float)
    top = np.zeros(len(begin))
    np.maximum.at(top, e[:, 4].astype(int), e[:, 3])
    busy = np.flatnonzero(top)
    for q, d in zip(e, e[:, 4].astype(int).tolist()):
        same = np.count_nonzero(top[busy[: np.searchsorted(busy, d)]] >= q[3] - NEAR - 1e-9)
        q[3] = min(q[3], np.log10((d + 1) / (same + 1)))
    return e[(e[:, 3] >= LEAST) & (e[:, 0] // DAY <= until), :4]


def _changes(job: tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray, int]) -> np.ndarray:
    e = changes(*job[1:])
    return np.column_stack([e, np.full(len(e), job[0])])


def all_changes(s: States, workers: int = 3) -> np.ndarray:
    """Rows of ``changes`` and the number of the signal, sorted by time."""
    until = np.full(len(s.names), 10 ** 9)
    if len(s.many):
        np.minimum.at(until, s.many[:, 0], s.many[:, 1])
    cut = np.r_[np.flatnonzero(np.diff(s.signal, prepend=-1)), len(s.signal)]
    jobs = ((int(s.signal[a]), s.value[a:b], s.first[a:b], s.last[a:b], s.there[_table(s.names[s.signal[a]])], int(until[s.signal[a]]))
            for a, b in zip(cut[:-1], cut[1:]) if s.value[a:b].min() != s.value[a:b].max())  # a signal that never changed says nothing
    with ProcessPoolExecutor(workers) as pool:
        e = np.concatenate([np.zeros((0, 5)), *pool.map(_changes, jobs, chunksize=4)])
    return e[np.argsort(e[:, 0], kind="stable")]


def _table(name: str) -> str:
    return name.split("/")[0]


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #


def within_an_hour(e: np.ndarray, begin: int, n: int, largest: bool = False) -> np.ndarray:
    """The changes of the last hour, every signal once: the root of the sum of squares, or the largest."""
    out = np.zeros(n)
    t = (e[:, 0].astype(int)[:, None] - begin + np.arange(HOUR)).ravel()
    c, r = np.repeat(e[:, 4].astype(int), HOUR), np.repeat(e[:, 3], HOUR)
    ok = (t >= 0) & (t < n)
    t, c, r = t[ok], c[ok], r[ok]
    o = np.lexsort((-r, c, t))
    t, c, r = t[o], c[o], r[o]
    one = (np.diff(t, prepend=-1) != 0) | (np.diff(c, prepend=-1) != 0)
    if largest:
        np.maximum.at(out, t[one], r[one])
        return out
    np.add.at(out, t[one], r[one] ** 2)
    return np.sqrt(out)


def status(e: np.ndarray, names: list[str], begin: int, there: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """How seldom any earlier day was as strange: for states that appear, and for usual states that are missing."""
    named = np.array([bool(NAMED.search(n.split("/")[-1])) for n in names])[e[:, 4].astype(int)]
    new, n = e[:, 2] == 0, len(there)
    appears = np.maximum(jumps.rarity(within_an_hour(e[new], begin, n), there), jumps.rarity(within_an_hour(e[new & named], begin, n, True), there))
    return appears, jumps.rarity(within_an_hour(e[~new], begin, n), there)


def joined(told: Iterable[np.ndarray]) -> np.ndarray:
    """Messages of several parts as one list; those less than six hours after another are the same message."""
    t = np.sort(np.concatenate(list(told)))
    return t[np.diff(t, prepend=-np.inf) > whole.JOIN * 3600]


# --------------------------------------------------------------------------- #
# The test
# --------------------------------------------------------------------------- #


def _runs(path: Path) -> tuple[list[str], np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    with np.load(path) as z:
        return z["lab"].tolist(), z["rows"], z["many"], {k[2:]: z[k].astype(np.int32) for k in z.files if k.startswith("b:")}


def gather(files: list[Path], workers: int = 3) -> States:
    at: dict[str, int] = {}
    parts: list[list[np.ndarray]] = [[], [], [], []]
    many, there = [], {}
    with ProcessPoolExecutor(workers) as pool:
        for names, r, m, bins in pool.map(_runs, files, chunksize=32):
            number = np.array([at.setdefault(k, len(at)) for k in names], np.int32)
            many += [(int(number[c]), int(bins[_table(names[c])][0]) // DAY) for c in m]
            r = r[np.abs(r[:, 1]) < 2 ** 31]
            for p, q in zip(parts, (number[r[:, 0]], *r[:, 1:].T)):
                p.append(q.astype(np.int32))
            for k, u in bins.items():
                there.setdefault(k, []).append(u)
    signal = np.concatenate(parts[0])
    order = np.argsort(signal, kind="stable")
    value, first, last = (np.concatenate(p)[order] for p in parts[1:])
    return States(list(at), signal[order], value, first, last, np.array(many, np.int64).reshape(-1, 2), {k: np.unique(np.concatenate(u)) for k, u in there.items()})


def judge(told: dict[str, np.ndarray], t: np.ndarray, there: np.ndarray, found: list[tuple[str, float, float]], neither: list[tuple[float, float]]) -> dict:
    """``told``: the messages of every rule, among them "new", "values" (EXP-075), "today" and limits. Counted as in EXP-074 to EXP-076."""
    months, span = there[START:].sum() / DAY / jumps.MONTH, t[-1] - t[START]
    rules, hit, late = {}, {}, {}
    shifts = np.random.default_rng(whole.SEED).uniform(30 * 86400, span - 30 * 86400, 50)
    for k, q in told.items():
        hours, bad = whole.compare(q, found, neither)
        late[k], hit[k], got = hours, np.isfinite(hours).astype(float), hours[np.isfinite(hours)]
        moved = [np.isfinite(whole.compare(np.sort(t[START] + (q - t[START] + d) % span), found, neither)[0]).mean() for d in shifts]
        rules[k] = {"found": int(hit[k].sum()), "share": round(float(hit[k].mean()), 3), "wrong": int(bad.sum()), "wrong a month": round(float(bad.sum() / months), 3), "messages": len(q),
                    "within an hour": int((got <= 1).sum()), "median hours": round(float(np.median(got)), 1) if len(got) else None, "by chance": round(float(np.mean(moved)), 3),
                    "wrong ones": [str(pd.Timestamp(w, unit="s"))[:16] for w in q[bad]]}
    # the limit at the level that finds most without more wrong messages than the new rule: chosen on the test itself, in favour of the limit
    limits = [k for k in told if k.startswith("limit")]
    level = max((k for k in limits if rules[k]["wrong"] <= rules["new"]["wrong"]), key=lambda k: (rules[k]["found"], -rules[k]["wrong"]), default=limits[-1])
    # the rule of EXP-075 with a larger allowance, chosen in the same way: is it the status signals, or only that more messages may be sent?
    looser = max((k for k in told if k.startswith("values") and rules[k]["wrong"] <= rules["new"]["wrong"]), key=lambda k: (rules[k]["found"], -rules[k]["wrong"]), default="values")
    draw = np.random.default_rng(whole.SEED).integers(0, len(found), (whole.DRAWS, len(found)))

    def lead(other: str) -> list[float]:
        d = hit["new"] - hit[other]
        return [round(float(q), 3) for q in (d.mean(), *np.quantile(d[draw].mean(1), [0.025, 0.975]))]

    ahead = {k: lead(k) for k in dict.fromkeys(("values", looser, "today", level))}
    return {"troubles": len(found), "months": round(float(months), 1), "limit used": level, "values with as many wrong messages": looser, "rules": rules, "ahead of": ahead,
            "each": {f"{pd.Timestamp(a, unit='s'):%Y-%m-%d %H:%M} {n}": {k: None if np.isnan(late[k][i]) else round(float(late[k][i]), 1) for k in ("new", "values", "appears", "missing", "today", level)} for i, (n, a, _) in enumerate(found)},
            "questions": {"1 usable": bool(rules["new"]["share"] >= 0.4 and rules["new"]["wrong a month"] <= 1.0),
                          "2 better than the same alert without status signals": bool(ahead["values"][1] > 0 and rules["new"]["wrong a month"] <= 1.0),
                          "3 better than a simple limit": bool(ahead[level][1] > 0)}}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    for k in ("--get", "--count", "--test", "--json"):
        p.add_argument(k, type=Path)
    a = p.parse_args(argv)
    if a.get:
        rxte.get(a.get)
        return
    if a.test and (a.json is None or a.json.exists()):
        p.error("--test needs --json with a new file: the test is run once")
    root = a.count or a.test
    if root is None:
        p.error("one of --get, --count, --test")
    v, plain = rxte.read(root)
    t, there = (v.index - pd.Timestamp(0)).total_seconds().to_numpy(float), v.iloc[:, :plain].notna().any(axis=1).to_numpy()
    listed = jumps.noted(rxte.TROUBLES)
    found, neither = jumps.usable(listed, t, there), [(b, e) for _, b, e in jumps.noted(rxte.NEITHER)]
    s = gather(rxte.files(root))
    print({"from": str(v.index[0]), "judged from": str(v.index[START]), "to": str(v.index[-1]), "measured values": plain, "with spreads": v.shape[1], "whole-number signals": len(s.names),
           "named after errors": sum(bool(NAMED.search(n.split("/")[-1])) for n in s.names), "samples": len(v), "with readings": int(there.sum()), "troubles": f"{len(found)} of {len(listed)}"}, flush=True)
    if a.count:
        return
    e = all_changes(s)
    np.savez_compressed(a.json.with_name(a.json.stem + "_changes.npz"), changes=e, names=np.array(s.names))
    appears, gone = status(e, s.names, round((t[0] - rxte.ZERO) / 900), there)
    del s
    q = self_learning.tables(v, plain, a.json.parent / "rxte_parts")  # the rule of EXP-075, a part of the channels at a time
    base = q["strength"]
    np.savez_compressed(a.json.with_suffix(".npz"), t=t, there=there, appears=appears, missing=gone, values=base)

    def sent(high: np.ndarray, allowed: float) -> np.ndarray:
        return whole.messages(jumps.tuned(high, t, there, allowed)[0], t)

    def plainly(on: np.ndarray) -> np.ndarray:
        on[:START] = False
        return whole.messages(on, t)

    told = {"values": sent(base, VALUES), "appears": sent(appears, APPEARS), "missing": sent(gone, GONE)}
    told = {"new": joined(told.values())} | told | {f"values, {k} allowed": sent(base, k) for k in (1.25, 1.5, 1.75, 2.0, 2.5, 3.0)}
    told |= {"today": plainly(q["today"])} | {f"limit at {k}": plainly(q["limits"][:, i]) for i, k in enumerate(whole.LEVELS)}
    out = judge(told, t, there, found, neither)
    a.json.write_text(json.dumps(out, indent=1))
    for k, r in out["rules"].items():
        print(f"{k:20s}", {n: q for n, q in r.items() if n != "wrong ones"})
    print(json.dumps({k: q for k, q in out.items() if k != "rules"}, indent=1))


if __name__ == "__main__":
    main()
