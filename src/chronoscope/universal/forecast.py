"""
What happens next, by when, and how likely, from the events in a record; the chances are meant to be kept: of all things given
50%, about half should happen.

The question is asked when a machine runs again after a problem: does the same problem come back within 1, 7 or 30 days?
"The repair holds" is the opposite. The answer comes from counting what happened after earlier problems. A count for a narrow
group (this problem, on a machine that had it lately, after work on site) is pulled towards the wider group's share, the more so the fewer cases it has.
A chance is never 0% or 100%: no finite history can promise that.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import beta

from src.chronoscope.universal.language import Statement

DAY = pd.Timedelta(days=1)
WINDOWS = (1, 7, 30)  # days
JOIN = pd.Timedelta(hours=1)  # stops with less than this between them are one episode
RECENT = 30 * DAY  # "had it lately" looks back this far
PULL = 10.0  # a wider group's share counts like this many cases
HALF_LIFE = 730.0  # days after which a past case counts half
LEAST = 10  # past cases of this very problem that an answer needs


@dataclass
class Episode:
    """From the first problem until the machine runs again."""
    machine: str
    start: pd.Timestamp
    end: pd.Timestamp
    kind: str  # the first problem
    kinds: frozenset[str]
    worked: bool  # somebody was on site before it ran again
    before: int = 0  # episodes with the same problem in RECENT before this one
    back: dict[int, bool | None] = field(default_factory=dict)  # days -> did the same problem come back? None: not watched long enough
    other: dict[int, frozenset[str] | None] = field(default_factory=dict)  # days -> every problem that began within them


@dataclass
class Chance:
    days: int
    chance: float
    low: float  # 90% range for the chance itself, given how few cases there are
    high: float
    cases: int  # past cases of this problem that it rests on


def _watched(entries: Iterable[Statement]) -> dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]]:
    out: dict[str, list] = defaultdict(list)
    for a, b, machine in sorted((e.start, e.end, e.source) for e in entries if e.word == "watched"):
        spans = out[machine]
        if spans and a <= spans[-1][1] + pd.Timedelta(seconds=1):
            spans[-1] = spans[-1][0], max(spans[-1][1], b)
        else:
            spans.append((a, b))
    return out


def episodes(entries: Sequence[Statement]) -> list[Episode]:
    """Every episode, in the order in which the machines ran again. Whether the problem came back is None where the record ends too early."""
    watched, stops = _watched(entries), defaultdict(list)
    for e in entries:
        if e.word == "event":
            stops[e.source].append((e.start, e.end or e.start, e.more["role"], e.text))
    out = []
    for machine, got in stops.items():
        got.sort(key=lambda e: e[0])
        groups: list[list[tuple]] = []
        until = None
        for e in got:
            if until is None or e[0] > until + JOIN:
                groups.append([])
                until = e[0]
            groups[-1].append(e)
            until = max(until, e[1])
        mine = []
        for g in groups:
            first = next((i for i, (_, _, role, _) in enumerate(g) if role == "problem"), None)
            if first is None:
                continue
            g = g[first:]
            mine.append(Episode(machine, g[0][0], max(end for _, end, _, _ in g), g[0][3], frozenset(t for _, _, role, t in g if role == "problem"),
                                any(role == "work" for _, _, role, _ in g)))
        starts = [m.start for m in mine]
        for i, m in enumerate(mine):
            m.before = sum(m.kind in q.kinds for q in mine[:i] if q.start >= m.start - RECENT)
            for days in WINDOWS:
                last = m.end + days * DAY
                seen = any(a <= m.end and last <= b for a, b in watched[machine])
                later = [q for q, s in zip(mine[i + 1:], starts[i + 1:], strict=True) if s <= last]
                m.other[days] = frozenset().union(*(q.kinds for q in later)) if seen else None
                m.back[days] = m.kind in m.other[days] if seen else None
        out += mine
    return sorted(out, key=lambda m: (m.end, m.machine))


def _groups(m: Episode) -> tuple[tuple, ...]:
    """From wide to narrow."""
    lately = min(m.before, 3)
    return (), ("lately", lately), ("kind", m.kind), ("kind", m.kind, lately), ("kind", m.kind, lately, m.worked)


def chances(past: Sequence[Episode], now: Episode) -> list[Chance]:
    """The chance that the same problem comes back, per window. Only cases whose window was over before ``now`` ended are
    counted. Empty with fewer than LEAST cases of this problem: then the honest answer is "not known"."""
    out = []
    for days in WINDOWS:
        done = [m for m in past if m.back[days] is not None and m.end + days * DAY <= now.end]
        if (cases := sum(m.kind == now.kind for m in done)) < LEAST:
            continue
        weight = np.array([0.5 ** ((now.end - m.end) / DAY / HALF_LIFE) for m in done])
        hit = np.array([m.back[days] for m in done], dtype=float)
        groups = [_groups(m) for m in done]
        share, total = 0.5, 2.0  # one case each way before anything is known
        for level, g in enumerate(_groups(now)):
            inside = np.array([q[level] == g for q in groups])
            n = float(weight[inside].sum())
            pull = 2.0 if level == 0 else PULL
            share, total = (float((weight * hit)[inside].sum()) + pull * share) / (n + pull), n + pull
        low, high = beta.ppf([0.05, 0.95], share * total, (1 - share) * total)
        out.append(Chance(days, share, float(low), float(high), cases))
    return out


@dataclass
class Outlook:
    now: Episode
    back: list[Chance]
    next: list[tuple[str, int]]  # other problems within 30 days, in how many of the past cases
    of: int  # those past cases
    work: dict[bool, tuple[int, int]]  # was somebody on site -> (held for 30 days, cases)
    causes: list[tuple[str, int]]  # what people wrote down as the cause of this problem before


def outlook(entries: Sequence[Statement], machine: str, at: pd.Timestamp | None = None, kind: str | None = None) -> Outlook:
    """For the last episode of ``machine`` (that began with ``kind``) that was over at ``at``, from what was known then."""
    every = episodes(entries)
    mine = [m for m in every if m.machine == machine and (at is None or m.end <= at) and kind in (None, m.kind)]
    if not mine:
        raise ValueError(f"the record has no problem of {machine} that was over by then")
    now, days = mine[-1], WINDOWS[-1]
    same = [m for m in every if m.kind == now.kind and m.back[days] is not None and m.end + days * DAY <= now.end]
    other = Counter(k for m in same for k in m.other[days] if k != now.kind)
    work = {w: (sum(not m.back[days] for m in same if m.worked == w), sum(m.worked == w for m in same)) for w in (True, False)}
    begun = {(m.machine, m.start) for m in every if m.kind == now.kind and m.end <= now.end}
    causes = Counter(e.text for e in entries if e.word == "cause" and (e.source, e.start) in begun)
    return Outlook(now, chances(every, now), sorted(other.items(), key=lambda q: (-q[1], q[0]))[:3], len(same), work, causes.most_common(3))


def percent(p: float) -> str:
    """Never "0%" or "100%": those would be promises."""
    return "under 1%" if p < 0.01 else "over 99%" if p > 0.99 else f"{p:.0%}"


def tell(o: Outlook) -> str:
    """In plain words, with what is not known said as such."""
    m = o.now
    out = [f"{m.machine} ran again at {m.end} UTC after: {m.kind}" + (" (somebody was on site)" if m.worked else " (nobody was on site)")]
    if not o.back:
        out.append(f"Will it come back? Not known: fewer than {LEAST} earlier cases of this problem.")
    for c in o.back:
        out.append(f"Back within {c.days} day{'s' * (c.days > 1)}: {percent(c.chance)} (range {percent(c.low)} to {percent(c.high)}, {c.cases} earlier cases); holds: {percent(1 - c.chance)}")
    if o.of:
        out += [f"Other problem within 30 days: {k}, after {n} of {o.of} earlier cases" for k, n in o.next]
        for w, (held, n) in o.work.items():
            if n:
                out.append(f"{'With' if w else 'Without'} work on site it held for 30 days in {held} of {n} cases")
        if all(n for _, n in o.work.values()):
            out.append("These are counts, not proof that the work made the difference: people go out to the harder cases.")
    out += [f"Cause written down before: {k} ({n} times)" for k, n in o.causes] or ["Cause: not known. Nobody wrote one down for this problem in the record."]
    return "\n".join(out)
