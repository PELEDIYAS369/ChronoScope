"""
"Seen before": the known events that looked most like this anomaly, with the cause and fix the team wrote down for them.

The mapping file's ``known_events`` may carry ``name``, ``cause`` and ``fix``. Two events look alike when the same channels
were unusual in both, in the same direction, and the same unusual command came before both (spacecraft/seen_before.py,
EXP-036: passed). It repeats the team's own notes; it does not find a cause.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.chronoscope.pilot.hints import unusual_commands
from src.chronoscope.pilot.ranking import FLAG, RankResult
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft.seen_before import (CHOSEN, CLOSE, CLOSE_WITHOUT, NEAR, WITHOUT_COMMANDS, similarity,
                                                         weights)

SHOWN = 5  # channels named per event
STATUS_CAP = 2 * np.log10(1 + rc.N_NULL)  # a new state is new, not "ten times further out"; EXP-036 had numeric channels only
NOTE = ("Your team's own notes on similar events: something to check, not a finding. On two ESA missions, 95% and 87% of the "
        "close matches had the same main cause (EXP-036). A cause seen only once or twice before was often missed.")


@dataclass
class Match:
    start: pd.Timestamp
    end: pd.Timestamp
    similarity: float
    close: bool  # similar enough to be shown
    shared: list[str]  # unusual in both, this anomaly's most unusual first
    command: str = ""  # the same unusual command came just before both
    notes: dict[str, str] = field(default_factory=dict)

    def text(self) -> str:
        when = f"{self.start:%Y-%m-%d %H:%M} to {self.end:%Y-%m-%d %H:%M} UTC"
        name = f"{self.notes['name']} ({when})" if "name" in self.notes else when
        more = f" and {len(self.shared) - SHOWN} more" if len(self.shared) > SHOWN else ""
        out = f"{name}: {self.similarity:.0%} alike."
        if self.shared:
            out += f" Unusual in both: {', '.join(self.shared[:SHOWN])}{more}."
        if self.command:
            out += f" Command {self.command} was sent just before both."
        said = [f"{label}: {self.notes[k].rstrip('.')}." for k, label in (("cause", "Cause then"), ("fix", "Fix then"))
                if k in self.notes]
        return " ".join([out, *(said or ["No cause or fix is written down for it."])])


def matches(store: Store, r: RankResult) -> list[Match]:
    """The NEAR known events most similar to this anomaly, most similar first. EXP-036's frozen method."""
    if not r.past or not any(x.flagged for x in r.ranked):
        return []
    names = [x.channel for x in r.ranked]
    signed = np.array([r.past_scores[c] for c in names]).T
    now, past = np.array([x.score for x in r.ranked]), np.abs(signed)
    up = np.array([x.up for x in r.ranked])
    status = np.array([x.kind == "status" for x in r.ranked])
    now, past = np.where(status, np.minimum(now, STATUS_CAP), now), np.where(status, np.minimum(past, STATUS_CAP), past)
    commands = unusual_commands(store, r.start, r.reference[0], [r.start, *(a for a, _ in r.past)])
    how, cut = (CHOSEN, CLOSE) if isinstance(commands, list) else (WITHOUT_COMMANDS, CLOSE_WITHOUT)
    alike = similarity(weights(now, how["level"]) * up, weights(past, how["level"]) * np.sign(signed), how["measure"])
    if how["command"]:
        alike = (1 - how["command"]) * alike + how["command"] * np.array([c == commands[0] for c in commands[1:]])
    notes, out = store.meta.get("event_notes") or {}, []
    ended = np.array([b.value for _, b in r.past])
    for i in np.lexsort((-ended, -np.round(alike, 9)))[:NEAR]:  # ties: the latest first
        shared = [c for c, a, b in zip(names, now, past[i]) if a >= FLAG and b >= FLAG]
        out.append(Match(*r.past[i], float(alike[i]), bool(alike[i] >= cut), shared,
                         commands[0] if how["command"] and commands[0] == commands[i + 1] else "",
                         notes.get("|".join(map(str, r.past[i])), {})))
    return out


def lines(store: Store, r: RankResult) -> list[str]:
    """What the report says, one line per event, or one line on why there is nothing to show."""
    if r.full is not None:
        return ["An early answer is not compared with past events; the full report is."]
    if not store.meta["known_events"]:
        return ["No past events to compare with. List them under known_events in the mapping file, with their cause and fix, "
                "and similar ones appear here."]
    if not r.past:
        return ["No listed past event has enough history before it to compare with."]
    if not any(x.flagged for x in r.ranked):
        return ["No channel stood out, so there is nothing to compare past events with."]
    found = matches(store, r)
    if not found or not found[0].close:
        n = len(r.past)
        nearest = f" The nearest is only {found[0].similarity:.0%} alike." if found else ""
        return [f"None of the {n} past event{'s' if n > 1 else ''} compared looks like this one.{nearest} "
                "This may be a new kind of problem."]
    return [m.text() for m in found if m.close]
