"""
The language: one plain-text form for what any input says, whether it was a photo, a table or a machine's log.

One statement per line: a word, the source it is about, what was found, then details as name=value.

    universal-record 1
    source page "screenshot.png" type=image width=1280 height=800 sha256=9f2c...
    text page "Version 0.4.0 is out" at=40,112,310,22 sure=0.97
    object sky "bright spot" at=1021,2200,9,9 strength=41.5 sure=0.99
    column temps "oil temperature" kind=number count=8760 min=11.2 max=84.1 mean=51.3
    event K01 "Pitch run-away" role=problem from=2018-01-03T02:23:56Z to=2018-01-03T02:50:55Z
    watched K01 "" from=2018-01-01T00:00:00Z to=2019-01-01T00:00:00Z
    affected DemoSat "batt_voltage" from=2026-01-24T06:00:00Z place=1 score=9.80 unusual=yes

``sure`` is the chance that the statement is right, always above 0 and below 1. A statement without it was copied, not estimated.
``at`` is a place in a picture: left, top, width, height in pixels. ``second`` is a time in a video. ``from`` and ``to`` are times in UTC.
``watched`` says that somebody looked in that time, so that no event written down means no event. ``affected`` is a channel of the
problem that began at that time, in the order in which to check them. What is not written is not known.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

import pandas as pd

HEADER = "universal-record 1"
WORDS = ("source", "text", "object", "scene", "column", "event", "watched", "cause", "affected")
ROLES = ("problem", "work", "stop")
_TOKEN = re.compile(r'\s*(?:([A-Za-z_][\w-]*)=)?("(?:[^"\\]|\\.)*"|[^\s"=]+)(?=\s|$)')
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")
_NEEDS = {"event": ("role", "from"), "watched": ("from", "to"), "cause": ("from",), "affected": ("from", "place"), "object": ("at",), "scene": ("second",)}


class RecordError(ValueError):
    """Something that is not in the language; the message names the line."""


@dataclass(frozen=True)
class Statement:
    word: str
    source: str
    text: str = ""
    more: dict[str, str] = field(default_factory=dict)

    @property
    def start(self) -> pd.Timestamp | None:
        return _time(self.more["from"]) if "from" in self.more else None

    @property
    def end(self) -> pd.Timestamp | None:
        return _time(self.more["to"]) if "to" in self.more else None

    @property
    def sure(self) -> float | None:
        return float(self.more["sure"]) if "sure" in self.more else None

    @property
    def at(self) -> tuple[int, ...] | None:
        return tuple(map(int, self.more["at"].split(","))) if "at" in self.more else None


def _time(t: str) -> pd.Timestamp:
    if not _TIME.fullmatch(t):
        raise ValueError(f"{t!r} is not a time like 2018-01-03T02:23:56Z")
    return pd.Timestamp(t).tz_localize(None)


def iso(t: pd.Timestamp) -> str:
    return t.isoformat() + "Z"


def check(s: Statement) -> Statement:
    if s.word not in WORDS:
        raise ValueError(f"starts with {s.word!r}, not with one of {', '.join(WORDS)}")
    if missing := [k for k in _NEEDS.get(s.word, ()) if k not in s.more]:
        raise ValueError(f"{s.word} needs {' and '.join(missing)}")
    if s.word == "event" and s.more["role"] not in ROLES:
        raise ValueError(f"the role of an event is one of {', '.join(ROLES)}")
    if s.start is not None and s.end is not None and s.end < s.start:
        raise ValueError("the end is before the start")
    if "sure" in s.more and not 0 < s.sure < 1:
        raise ValueError("sure must be above 0 and below 1: nothing that is estimated is certain")
    if "at" in s.more and not re.fullmatch(r"\d+,\d+,\d+,\d+", s.more["at"]):
        raise ValueError("at is left,top,width,height in pixels")
    return s


def _statement(line: str) -> Statement:
    out, at = [], 0
    while line[at:].strip():
        m = _TOKEN.match(line, at)
        if not m:
            raise ValueError(f"cannot read {line[at:].strip()[:40]!r}")
        out.append((m[1] or "", json.loads(m[2]) if m[2].startswith('"') else m[2]))
        at = m.end()
    plain, more = [v for k, v in out[:3] if not k], out[3:]
    if len(plain) != 3 or not all(k for k, _ in more):
        raise ValueError("a statement is a word, a source and a text, then details as name=value")
    if len(dict(more)) != len(more):
        raise ValueError("the same detail is given twice")
    return check(Statement(*plain, dict(more)))


def loads(text: str) -> list[Statement]:
    lines = text.split("\n")
    if lines[0].strip() != HEADER:
        raise RecordError(f"line 1: a record starts with {HEADER!r}")
    out = []
    for n, line in enumerate(lines[1:], 2):
        if line.strip() and not line.lstrip().startswith("#"):
            try:
                out.append(_statement(line))
            except ValueError as e:
                raise RecordError(f"line {n}: {e}") from None
    return out


def _quoted(s: str) -> str:
    return s if re.fullmatch(r"[\w.:,+-]+", s, re.ASCII) else json.dumps(s, ensure_ascii=False)


def dumps(statements: Iterable[Statement]) -> str:
    out = [HEADER]
    for s in statements:
        check(s)
        out.append(" ".join([s.word, _quoted(s.source), json.dumps(s.text, ensure_ascii=False), *(f"{k}={_quoted(v)}" for k, v in s.more.items())]))
    return "\n".join(out) + "\n"
