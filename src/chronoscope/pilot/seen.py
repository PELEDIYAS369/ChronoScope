"""
"Seen before": the known events that looked most like this anomaly, with the cause and fix the team wrote down for them.

The mapping file's ``known_events`` may carry ``name``, ``cause`` and ``fix``. Two events look alike when the same channels
were unusual in both (spacecraft/seen_before.py, EXP-036). It repeats the team's own notes; it does not find a cause.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.chronoscope.pilot.ranking import FLAG, RankResult
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft.seen_before import CHOSEN, CLOSE, NEAR, similarity, weights

SHOWN = 5  # channels named per event
NOTE = "A past event with the same unusual channels can have had another cause."


@dataclass
class Match:
    start: pd.Timestamp
    end: pd.Timestamp
    similarity: float
    shared: list[str]  # unusual in both, this anomaly's most unusual first
    notes: dict[str, str] = field(default_factory=dict)

    @property
    def close(self) -> bool:
        return self.similarity >= CLOSE

    def text(self) -> str:
        when = f"{self.start:%Y-%m-%d %H:%M} to {self.end:%Y-%m-%d %H:%M} UTC"
        name = f"{self.notes['name']} ({when})" if "name" in self.notes else when
        more = f" and {len(self.shared) - SHOWN} more" if len(self.shared) > SHOWN else ""
        out = f"{name}: {self.similarity:.0%} alike. Unusual in both: {', '.join(self.shared[:SHOWN])}{more}."
        said = [f"{label}: {self.notes[k].rstrip('.')}." for k, label in (("cause", "Cause then"), ("fix", "Fix then"))
                if k in self.notes]
        return " ".join([out, *(said or ["No cause or fix is written down for it."])])


def matches(store: Store, r: RankResult) -> list[Match]:
    """The NEAR most similar known events that share an unusual channel with this anomaly, most similar first."""
    names = [x.channel for x in r.ranked]
    if not r.past or not any(x.flagged for x in r.ranked):
        return []
    past = np.array([r.past_scores[c] for c in names]).T
    now = np.array([x.score for x in r.ranked])
    alike = similarity(weights(now, CHOSEN["level"]), weights(past, CHOSEN["level"]), CHOSEN["measure"])
    notes = store.meta.get("event_notes") or {}
    out = []
    for i in np.lexsort((-np.arange(len(past)), -np.round(alike, 9))):  # ties: the latest first
        shared = [c for c, a, b in zip(names, now, past[i]) if a >= FLAG and b >= FLAG]
        if shared:
            out.append(Match(*r.past[i], float(alike[i]), shared, notes.get("|".join(map(str, r.past[i])), {})))
    return out[:NEAR]


def lines(store: Store, r: RankResult) -> list[str]:
    """What the report says, one line per event, or one line on why there is nothing to show."""
    if not store.meta["known_events"]:
        return ["No past events to compare with. List them under known_events in the mapping file, with their cause and fix, "
                "and similar ones appear here."]
    if not r.past:
        return ["No listed past event has enough history before it to compare with."]
    found = matches(store, r)
    if not found or not found[0].close:
        n = len(r.past)
        nearest = f" The nearest is only {found[0].similarity:.0%} alike." if found else ""
        return [f"None of the {n} past event{'s' if n > 1 else ''} compared looks like this one.{nearest} "
                "This may be a new kind of problem."]
    return [m.text() for m in found if m.close]
