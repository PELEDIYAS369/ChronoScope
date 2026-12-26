"""
Questions in plain words, answered only from the statements. Every answer names what it rests on; without a statement that fits, it is "not known".

This finds and counts; it does not understand language. A question is matched by its words, so one that uses quite other words than the record
is not answered. That errs on the side of "not known".
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from math import log

from src.chronoscope.universal import forecast
from src.chronoscope.universal.forecast import percent
from src.chronoscope.universal.language import Statement, dumps

COMMON = set("""a about all an and any are at be been by can chance come could did do does for from give had has have how i in into is it its last likely list
many me most much my of on or our say says show tell that the their them there these this to was we were what when where which who why will with
would you picture photo image screenshot video page table file data time times often""".split())
ENOUGH = 0.6  # share of the question's meaning, by rarity of its words, that a statement must hold
SAME = {"highest": "max", "largest": "max", "maximum": "max", "biggest": "max", "lowest": "min", "smallest": "min", "minimum": "min", "average": "mean", "middle": "median"}


@dataclass
class Answer:
    text: str
    known: bool = True
    sure: float | None = None  # that what it rests on was read or found rightly; None if nothing was estimated
    because: list[Statement] = field(default_factory=list)

    def __str__(self) -> str:
        out = [self.text]
        if self.sure is not None:
            out.append(f"Chance that this was read rightly: {percent(self.sure)}")
        return "\n".join(out + ["  from: " + line for line in dumps(self.because[:3]).splitlines()[1:]])


NOT_KNOWN = "Not known: nothing in the converted data answers this."


def tokens(text: str) -> list[str]:
    """Lower case, without a plural s."""
    return [re.sub(r"(?<=[a-z]{3})s$", "", w) for w in re.findall(r"[a-z0-9]+(?:[.][0-9]+)*", text.lower())]


def _wanted(question: str) -> list[str]:
    plain = {t for w in COMMON for t in tokens(w)}
    return [t for t in dict.fromkeys(tokens(question)) if t not in plain]


def _place(s: Statement) -> str:
    return f"at x {s.more['peak'].split(',')[0]}, y {s.more['peak'].split(',')[1]}" if "peak" in s.more else ""


def _objects(record: Sequence[Statement], q: set[str]) -> Answer | None:
    found = [s for s in record if s.word == "object"]
    if not found or not q & {"object", "star", "galaxy", "galaxie", "spot", "bright", "brightest"}:
        return None
    if q & {"star", "galaxy", "galaxie"}:
        note = " This finds bright objects; it cannot tell a star from a galaxy or a bright knot of gas."
    else:
        note = ""
    if "many" in q or "count" in q or "number" in q:
        total = next((int(s.more["found"]) for s in record if s.word == "source" and s.source == found[0].source and "found" in s.more), len(found))
        real = sum(s.sure for s in found) / len(found) * total
        return Answer(f"{total} bright objects were found; by their chances about {real:.0f} of them are real objects and not noise.{note}", because=[s for s in record if s.word == "source" and s.source == found[0].source])
    if q & {"brightest", "max", "strongest"}:
        s = max(found, key=lambda s: float(s.more["bright"]))
        level = sum(float(o.more["bright"]) >= 0.95 * float(s.more["bright"]) for o in found)
        note += f" {level - 1} others are within 5% of it, so the picture hardly tells which is brightest." if level > 1 else ""
        return Answer(f"The brightest object is {_place(s)}.{note}", sure=s.sure, because=[s])
    return None


def _events(record: Sequence[Statement], question: str, q: set[str]) -> Answer | None:
    events = [s for s in record if s.word == "event" and s.more["role"] == "problem"]
    if not events:
        return None
    asked = set(tokens(question))
    named = {s.source for s in events if asked & (set(tokens(s.source.replace("_", " "))) - {"data"})}
    names = {t for n in named for t in tokens(n.replace("_", " "))}
    kinds = {t: len(q & set(tokens(t))) / len(set(tokens(t))) for t in {s.text for s in events}}
    kind = max(sorted(kinds), key=kinds.get)
    kind = kind if kinds[kind] >= ENOUGH else None
    if kind is None and "flare" in asked and any("flare" in t for t in kinds):
        kind, events = "solar flare", [Statement(s.word, s.source, "solar flare", s.more) for s in events if "flare" in s.text]
        if q & {"again", "back", "chance", "likely", "next", "future", "happen"}:
            return Answer("Not known: ask about one class, for example \"solar flare class M\".", known=False)
    asks = {"again", "back", "return", "chance", "likely", "hold", "next", "outcome", "future", "happen", "why", "cause", "reason", "problem", "failure", "fault", "event",
            "latest", "count", "number", "within", "day", "days", "affected", "channel", "check", "first", "fix", "fixed", "repair", "solution", "strongest", "max"}
    if kind is None and (named or q & asks) and (other := [t for t in _wanted(question) if t not in asks and t not in names]):
        return Answer(f"Not known: no problem in the record is called that ({' '.join(other)}).", known=False) if named else None
    if q & {"why", "cause", "reason"}:
        causes = [s for s in record if s.word == "cause" and (not named or s.source in named)]
        if kind:
            begun = {(s.source, s.start) for s in events if s.text == kind}
            causes = [s for s in causes if (s.source, s.start) in begun]
        if not causes:
            return Answer("Not known: nobody wrote down a cause. The record says what happened, not why.", known=False)
        return Answer("Written down as cause: " + "; ".join(f"{t} ({n} time{'s' * (n > 1)})" for t, n in Counter(s.text for s in causes).most_common(3)), because=causes)
    if q & {"affected", "check"} and any(s.word == "affected" for s in record):
        s = max((s for s in events if (not named or s.source in named) and kind in (None, s.text)), key=lambda s: s.start, default=None)
        ranked = sorted((a for a in record if s and a.word == "affected" and (a.source, a.start) == (s.source, s.start)), key=lambda a: int(a.more["place"]))
        if not ranked:
            return Answer("Not known: the channels were not ranked for this problem.", known=False)
        listed = "; ".join(f"{a.more['place']}. {a.text}" + ("" if a.more["unusual"] == "yes" else " (not unusual)") for a in ranked)
        return Answer(f'"{s.text}" at {s.source}, {s.start} UTC. Check first: {listed}. This is where it shows, not why.', because=ranked)
    if q & {"fix", "fixed", "repair", "solution"}:
        fixes = [s for s in events if "fix" in s.more and (not named or s.source in named) and kind in (None, s.text)]
        if not fixes:
            return Answer("Not known: nobody wrote down a fix.", known=False)
        return Answer("Written down as fix: " + "; ".join(f"{t} ({n} time{'s' * (n > 1)})" for t, n in Counter(s.more["fix"] for s in fixes).most_common(3)), because=fixes)
    if q & {"again", "back", "return", "chance", "likely", "hold", "next", "outcome", "future", "happen"}:
        if not named and len({s.source for s in events}) > 1:
            return Answer("Not known: name the machine, one of " + ", ".join(sorted({s.source for s in events})), known=False)
        try:
            o = forecast.outlook(record, min(named or {events[0].source}), kind=kind)
        except ValueError as e:
            return Answer(f"Not known: {e}", known=False)
        rests = [s for s in events if s.source == o.now.machine and s.start == o.now.start]
        return Answer(forecast.tell(o), known=bool(o.back), because=rests)
    if "strongest" in q or "max" in q:
        flares = [s for s in events if "peak_class" in s.more]
        if flares and q & {"flare"}:
            s = max(flares, key=lambda s: ("ABCMX".index(s.more["peak_class"][0]), float(s.more["peak_class"][1:])))
            return Answer(f"The strongest solar flare was {s.more['peak_class']}, {s.start} UTC", because=[s])
    chosen = [s for s in events if (not named or s.source in named) and (kind is None or s.text == kind)]
    if kind is None and not q & {"problem", "failure", "fault", "event"}:
        return None
    if "many" in q or "count" in q or "often" in q:
        what = f'times "{kind}"' if kind else "problems"
        return Answer(f"{len(chosen)} {what}" + (f" at {', '.join(sorted(named))}" if named else ""), because=chosen[-3:])
    if q & {"when", "last", "latest"} and chosen:
        s = max(chosen, key=lambda s: s.start)
        return Answer(f'The last one: "{s.text}" at {s.source}, {s.start} UTC', because=[s])
    return None


def _column(record: Sequence[Statement], q: set[str]) -> Answer | None:
    best, share = None, 0.0
    for s in record:
        name = set(tokens(s.text.replace("_", " "))) - {"time", "utc"}
        if s.word == "column" and name and (now := len(q & name) / len(name)) > share:
            best, share = s, now
    if best is None or share < ENOUGH:
        return None
    for k in ("max", "min", "mean", "median", "first", "last"):
        if k in q and k in best.more:
            where = f", at {best.more[k + '_at']}" if k + "_at" in best.more else ""
            return Answer(f"{best.text}: {k} {best.more[k]}{where}", because=[best])
    if "many" in q or "count" in q:
        return Answer(f"{best.text}: {best.more['count']} values, {best.more['empty']} empty", because=[best])
    if best.more["kind"] == "words" and q & {"common", "often"}:
        return Answer(f"{best.text}: most often {best.more['most_common']}, {best.more['times']} times", because=[best])
    return None


def _text(record: Sequence[Statement], question: str) -> Answer | None:
    lines = [s for s in record if s.word == "text"]
    want = _wanted(question)
    if not lines or not want:
        return None
    have = [set(tokens(s.text)) for s in lines]
    often = Counter(t for h in have for t in h)
    weight = {t: log(1 + len(lines) / (1 + often[t])) for t in want}
    score = [sum(weight[t] for t in want if t in h) / sum(weight.values()) for h in have]
    if len(want) > 1:  # one shared word is a coincidence
        score = [x if len(h & set(want)) > 1 else 0.0 for x, h in zip(score, have, strict=True)]
    i = max(range(len(lines)), key=lambda i: (score[i], lines[i].sure or 1.0))
    if score[i] < ENOUGH:
        return None
    s = lines[i]
    when = f" (second {s.more['second']})" if "second" in s.more else ""
    return Answer(f'It says{when}: "{s.text}"', sure=s.sure, because=[s])


def ask(record: Sequence[Statement], question: str) -> Answer:
    said = set(re.findall(r"[a-z0-9]+", question.lower())) | set(tokens(question))
    q = said | {SAME[w] for w in said if w in SAME}
    refused = None
    for way in (lambda: _objects(record, q), lambda: _events(record, question, q), lambda: _column(record, q), lambda: _text(record, question)):
        answer = way()
        if answer is not None and answer.known:
            return answer
        if answer is not None and answer.text.startswith("Not known: no problem"):
            refused = refused or answer  # a column or a line of text may still say it
        elif answer is not None:
            return answer
    return refused or Answer(NOT_KNOWN, known=False)
