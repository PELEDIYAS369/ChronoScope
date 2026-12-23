"""
``pilot rehearse``: how often would the unusual-change alert have gone off on your own history?

Runs live mode's own rule (unusual.py) over the stored numeric channels from the first sample on, a week at a time, and
counts the messages an operator would have got. Nothing is written to the store. Weeks are grouped by how much history
the rule had by then, because with a short one it goes off often by mistake (EXP-039).

A week is ordinary if no known event touches it. For known events it says how many would have been announced while they
lasted, next to how many of them would have had a message by luck, given the rate in ordinary weeks with as much history.

For ``channels.unchanged`` it says how often each limit set would have alerted, and for the other numeric channels the
shortest limit, of a few round ones, that would have stayed quiet outside known events.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.chronoscope.pilot import unchanged
from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.store import Store
from src.chronoscope.pilot.unusual import MIN_PAST, Channel, _numbers, _spans

WEEK = pd.Timedelta(days=7)
TOGETHER = pd.Timedelta(minutes=30)  # messages of several channels this close are one alarm to the operator
SHORTEST = pd.Timedelta(hours=1)  # an event counts for at least this long
AGES = (("under 3 months", 0), ("3 to 12 months", 91), ("over a year", 365))  # days of history
FEW_WEEKS = 8
SHOWN = 8  # channels named with a quiet limit


@dataclass
class Rehearsal:
    first: pd.Timestamp
    last: pd.Timestamp
    weeks: list[dict] = field(default_factory=list)  # start, age (index into AGES), ordinary, alarms
    events: list[dict] = field(default_factory=list)  # start, end, age, found, chance (None: no ordinary week to compare with)
    channels: dict[str, int] = field(default_factory=dict)  # messages per channel in ordinary weeks
    skipped: list[str] = field(default_factory=list)  # too few samples
    limits: dict[str, dict] = field(default_factory=dict)  # channels.unchanged: limit, alerts, of them in known events
    quiet: dict[str, pd.Timedelta | None] = field(default_factory=dict)  # numeric channels without such a limit

    def ages(self) -> list[dict]:
        out = []
        for i, (name, _) in enumerate(AGES):
            w = [x for x in self.weeks if x["ordinary"] and x["age"] == i]
            out.append({"history": name, "weeks": len(w), "with an alert": sum(x["alarms"] > 0 for x in w), "alarms": sum(x["alarms"] for x in w)})
        return out

    def as_json(self) -> dict:
        return {"from": str(self.first), "to": str(self.last), "ordinary weeks": self.ages(), "events": [
            {**e, "start": str(e["start"]), "end": str(e["end"])} for e in self.events], "messages per channel": self.channels,
            "too few samples": self.skipped, "unchanged limits": self.limits,
            "shortest quiet unchanged limit": {c: None if q is None else unchanged.words(q) for c, q in self.quiet.items()}}

    def lines(self) -> list[str]:
        out = [f"Rehearsal of the unusual-change alert on your history, {self.first:%Y-%m-%d} to {self.last:%Y-%m-%d}:"]
        for a in self.ages():
            if a["weeks"]:
                few = "  (few weeks, so a rough figure)" if a["weeks"] < FEW_WEEKS else ""
                out.append(f"  With {a['history']} of history: an alert in {a['with an alert']} of {a['weeks']} ordinary weeks "
                           f"({a['with an alert'] / a['weeks']:.0%}).{few}")
        if not any(a["weeks"] for a in self.ages()):
            out.append("  No ordinary week to judge: known events touch every week.")
        total = sum(self.channels.values())
        top = sorted(self.channels.items(), key=lambda x: (-x[1], x[0]))[:3]
        if total:
            out.append(f"  Most messages came from {', '.join(f'{c} ({n})' for c, n in top)}, of {total} in all. If one is a counter or "
                       "always noisy, leave it out with channels.exclude.")
        if self.events:
            found, known = sum(e["found"] for e in self.events), [e["chance"] for e in self.events if e["chance"] is not None]
            luck = f" Luck alone would give about {sum(known):.1f}." if len(known) == len(self.events) else " Too few ordinary weeks to say what luck would give."
            out.append(f"  Known events: {found} of {len(self.events)} would have been announced while they lasted.{luck}")
        else:
            out.append("  No known events to look for. List past faults under known_events to see how many it would have found.")
        if self.skipped:
            out.append(f"  Left out, fewer than {MIN_PAST:,} samples before the last week: {', '.join(self.skipped[:5])}"
                       + (f" and {len(self.skipped) - 5} more" if len(self.skipped) > 5 else "") + ".")
        for c, x in self.limits.items():
            out.append(f"  Unchanged for over {x['limit']}, {c}: {x['alerts']} alert(s), {x['in known events']} of them in known events."
                       + (" Its samples are further apart than that, so it can never alert." if x["too short"] else ""))
        known = sorted((q, c) for c, q in self.quiet.items() if q is not None)
        if known:
            out.append("  A frozen sensor: channels.unchanged limits that would have stayed quiet outside known events: "
                       + ", ".join(f"{c} {unchanged.words(q)}" for q, c in known[:SHOWN])
                       + (f", and {len(known) - SHOWN} more (--json lists them all)" if len(known) > SHOWN else "")
                       + ". Set a longer one, to leave some room.")
        return out


def messages(s: pd.Series, known: np.ndarray, starts: pd.DatetimeIndex) -> list[pd.Timestamp] | None:
    """Times of the messages for one channel; the rule starts at the first of ``starts`` with enough samples before it."""
    out: list[pd.Timestamp] = []
    for a in starts:
        ch = Channel.build(s.loc[:a - pd.Timedelta(1)], known, _spans([]))
        if ch is not None:
            ch.feed(s.loc[a:], out)
            return out
    return None


def _age(days: float) -> int:
    return max(i for i, (_, least) in enumerate(AGES) if days >= least)


def rehearse(store: Store) -> Rehearsal:
    loaded, limits, mine = {}, {}, store.meta.get("unchanged") or {}
    spans = [(utc(a), utc(b)) for a, b in store.meta.get("known_events") or []]
    for c in store.channels:
        kind, s = store.load(c)
        if c in mine:
            hits = unchanged.crossings(s.dropna(), pd.Timedelta(mine[c]))
            limits[c] = {"limit": unchanged.words(pd.Timedelta(mine[c])), "alerts": len(hits),
                         "in known events": sum(any(began <= b and at >= a for a, b in spans) for at, began in hits),
                         "too short": bool(unchanged.step(s) >= pd.Timedelta(mine[c]))}
        if kind == "numeric" and len(s := _numbers(s)):
            loaded[c] = s
    if not loaded:
        raise PilotError("the store has no numeric channel to rehearse with")
    first, last = min(s.index[0] for s in loaded.values()), max(s.index[-1] for s in loaded.values())
    starts = pd.date_range(first + WEEK, last, freq=WEEK)
    if not len(starts):
        raise PilotError("the store covers less than two weeks: too short for a rehearsal")
    events = [(utc(a), max(utc(b), utc(a) + SHORTEST)) for a, b in store.meta.get("known_events") or []]
    known = _spans([[utc(a).value, utc(b).value] for a, b in store.meta.get("known_events") or []])
    out, told = Rehearsal(first, last, limits=limits), []
    out.quiet = {c: unchanged.quiet(s, spans) for c, s in loaded.items() if c not in mine}
    for c, s in loaded.items():
        times = messages(s, known, starts)
        if times is None:
            out.skipped.append(c)
        else:
            told += [(t, c) for t in times]
    if len(out.skipped) == len(loaded):
        raise PilotError(f"no channel has {MIN_PAST:,} samples before the last week: too short for a rehearsal")
    told.sort()
    alarms = [t for i, (t, _) in enumerate(told) if i == 0 or t - told[i - 1][0] > TOGETHER]
    for a in starts:
        b = a + WEEK
        ordinary = not any(x < b and y >= a for x, y in events)
        out.weeks.append({"start": a, "age": _age((a - first).days), "ordinary": ordinary, "alarms": sum(a <= t < b for t in alarms)})
        if ordinary:
            for t, c in told:
                if a <= t < b:
                    out.channels[c] = out.channels.get(c, 0) + 1
    rate = [a["alarms"] / a["weeks"] if a["weeks"] else None for a in out.ages()]  # per ordinary week
    for x, y in sorted(events):
        if x < starts[0] or x > last:
            continue
        r = rate[_age((x - first).days)]
        out.events.append({"start": x, "end": y, "found": any(x <= t <= y for t, _ in told),
                           "chance": None if r is None else float(1 - np.exp(-r * ((y - x) / WEEK)))})
    return out
