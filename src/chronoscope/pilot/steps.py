"""
The step that should have come and did not: a hint for signals that switch between a few states (EXP-057).

Learned from the normal history before the event: which change of a signal practically always follows which other one, and
how long that takes. It speaks up only when a wait was longer than ever and at least TWICE the usual one. Waits across a break in the
recording say nothing, and waits that were overdue long before the event belong to something older.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.missing_step import MOST_VALUES, judge_waits, learn

TWICE = 2.0
LEAST = 20  # times a step must have been seen before it can be missed
GAP = 10.0  # times the usual step of the most often sampled channel without a value: a break in the recording
TOP = 3
MAX_SIGNALS = 100  # those that changed last before the end of the event
MAX_CHANGES = 2_000  # of one kind: the latest


def _span(seconds: float) -> str:
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms"
    if seconds < 120:
        return f"{seconds:.3g} s"
    return f"{seconds / 60:.3g} minutes" if seconds < 7200 else f"{seconds / 3600:.3g} hours"


def _state(value: object) -> str:
    return f"{value:g}" if isinstance(value, (int, float, np.number)) else str(value)


def late_steps(channels: dict[str, pd.Series], start: pd.Timestamp, end: pd.Timestamp,
               known: list[tuple[pd.Timestamp, pd.Timestamp]]) -> list[str]:
    """Up to TOP sentences on the waits that fit the event from ``start`` to ``end`` least; empty when there are none.
    ``known``: other events. What happened during them is not used."""
    known = [(x, y) for x, y in known if x < start]
    if channels:
        t = max(channels.values(), key=len).loc[:end].index
        wait = np.diff(t.to_numpy()).astype("timedelta64[ns]").astype(float)
        for k in np.flatnonzero(wait > GAP * np.quantile(wait, 0.95)) if len(wait) else []:
            known.append((t[k] + pd.Timedelta(1, "ns"), t[k + 1]))  # what is seen first after a break happened some time in it
    found = []
    for name, full in channels.items():
        s = full.loc[:end]
        codes, values = pd.factorize(s)
        if not 2 <= len(values) <= MOST_VALUES or len(s) < 3:
            continue
        at = np.flatnonzero(np.diff(codes) != 0) + 1
        steps = np.diff(s.index.to_numpy()).astype("timedelta64[ns]").astype(float) / 1e9
        found.append((s.index[at[-1]], name, codes[at], values, s.index[at], float(np.quantile(steps, 0.05))))
    found = sorted(found, key=lambda f: f[0], reverse=True)[:MAX_SIGNALS]
    zero = start

    def seconds(t: pd.DatetimeIndex) -> np.ndarray:
        return (t - zero).total_seconds().to_numpy(float)

    known.sort()
    opens = np.array([x.to_datetime64() for x, _ in known])
    shut = np.maximum.accumulate(np.array([y.to_datetime64() for _, y in known])) if known else opens
    before: dict[tuple[int, float], np.ndarray] = {}
    lately: dict[tuple[int, float], np.ndarray] = {}
    since: dict[tuple[int, float], float] = {}
    clear = max((y for _, y in known if y < end), default=pd.Timestamp.min)  # a wait that began before this says nothing
    for c, (_, _, code, _, t, _) in enumerate(found):
        use = np.ones(len(t), bool)
        if known:
            k = np.searchsorted(opens, t.to_numpy(), "right")
            use = (k == 0) | (t.to_numpy() > shut[np.maximum(k, 1) - 1])
        for q in np.unique(code):
            when = t[use & (code == q)]
            normal, recent = when[when < start][-MAX_CHANGES:], when[when > clear][-MAX_CHANGES:]
            if len(normal):
                before[c, float(q)] = seconds(normal)
                if len(normal) == MAX_CHANGES:
                    since[c, float(q)] = before[c, float(q)][0]
            if len(recent):
                lately[c, float(q)] = seconds(recent)
    ends = np.array(sorted({(x - zero).total_seconds() for x, _ in known} | {0.0}))
    learned = learn(before, ends, since, LEAST)
    long = (end - zero).total_seconds()  # an event is often noticed a little late: look back as far again
    score, why = judge_waits(lately, 0.0, long, learned, {c: f[5] for c, f in enumerate(found)}, -long)
    first = sorted(score, key=lambda c: -score[c])[:TOP]
    out, told = [], set()
    for w in why:
        pair = {w["call"][0], w["answer"][0]}
        if w["waited"] < TWICE * w["usual"] or not pair & set(first) or w["answer"] in told:
            continue
        told.add(w["answer"])
        (call, answer) = ((found[c][1], _state(found[c][3][int(q)])) for c, q in (w["call"], w["answer"]))
        out.append(f"Late step: {answer[0]} should have turned to {answer[1]} after {call[0]} turned to {call[1]}. In normal operation it came within "
                   f"{_span(w['usual'])} ({w['times']} times seen); " + (f"this time it took {_span(w['waited'])}." if w["came"] else
                                                                      f"this time it had not come after {_span(w['waited'])}."))
        if len(out) == TOP:
            break
    return out
