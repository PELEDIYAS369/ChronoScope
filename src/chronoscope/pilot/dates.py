# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
How are the times in a file written? For ``pilot start`` and the list of past anomalies of ``pilot blind``.

03/02/2026 is 3 February in most of the world and 2 March in the United States. A wrong guess shifts every anomaly by
weeks without any error, so nothing is guessed: a way of reading counts only when all the times together allow no other.
"""

from __future__ import annotations

import re

import pandas as pd

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.files import parse_times

GOOD = 0.95  # share of the times that a way of reading must understand
UNIX = {"unix_s": 1.0, "unix_ms": 1e3, "unix_us": 1e6, "unix_ns": 1e9}
EARLY, LATE = pd.Timestamp("1990-01-01"), pd.Timestamp("2100-01-01")
_OFFSET = r"\s?(?P<zone>Z|[+-]\d{2}:?\d{2})?"
_CLOCK = r"(?:(?P<gap>T|, ?| +)(?P<clock>\d{1,2}:\d{2}(?P<sec>:\d{2})?(?P<frac>\.\d+)?)(?P<ampm> ?[AaPp][Mm])?)?" + _OFFSET + "$"
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}.*)?$")
_PARTS = re.compile(r"(?P<a>\d{1,4})(?P<sep>[./-])(?P<b>\d{1,2})(?P=sep)(?P<c>\d{4}|\d{2})" + _CLOCK)
_MONTH = re.compile(r"(?:(?P<d1>\d{1,2})(?P<s1>[ -])(?P<m1>[A-Za-z]{3,9})(?P=s1)|(?P<m2>[A-Za-z]{3,9}) (?P<d2>\d{1,2}),? )(?P<y>\d{4})" + _CLOCK)
_CLOCK_FIRST = re.compile(r"(?P<time>\d{1,2}:\d{2}(?P<sec>:\d{2})?(?P<frac>\.\d+)?)(?P<gap>,? (?:- )?)(?P<date>\d{1,4}[./ -].*)$")
_YEARDAY = re.compile(r"\d{4}(?P<sep>[-/.])\d{3}" + _CLOCK)


def _clock(m: re.Match) -> str:
    if not m["clock"]:
        return ""
    hours = "%I" if m["ampm"] else "%H"
    text = f"{m['gap']}{hours}:%M" + (":%S" if m["sec"] else "") + (".%f" if m["frac"] else "")
    if m["ampm"]:
        text += (" " if m["ampm"].startswith(" ") else "") + "%p"
    if m["zone"]:
        text += "%z"
    return text


def _candidates(text: str) -> list[str | None]:
    """Every way the one time ``text`` could be meant; None stands for ISO 8601."""
    if _ISO.match(text):
        return [None]
    if re.fullmatch(r"\d{14}", text):
        return ["%Y%m%d%H%M%S"]
    if m := _CLOCK_FIRST.match(text):  # 16:43:55 - 28/04/2020
        clock = "%H:%M" + (":%S" if m["sec"] else "") + (".%f" if m["frac"] else "") + m["gap"]
        return [clock + (f or "%Y-%m-%d") for f in _candidates(m["date"]) if "%H" not in (f or "")]
    if m := _YEARDAY.match(text):
        return [f"%Y{m['sep']}%j{_clock(m)}"]
    if m := _MONTH.match(text):  # 1 Jan 2026 or Jan 1, 2026: no doubt about the month
        month = "%b" if len(m["m1"] or m["m2"]) == 3 else "%B"
        if m["d1"]:
            return [f"%d{m['s1']}{month}{m['s1']}%Y{_clock(m)}"]
        return [f"{month} %d{',' if ',' in text[:m.start('y')] else ''} %Y{_clock(m)}"]
    if m := _PARTS.match(text):
        s, rest = m["sep"], _clock(m)
        if len(m["a"]) == 4:
            return [f"%Y{s}%m{s}%d{rest}"] if len(m["c"]) == 2 else []
        if len(m["a"]) == 3:
            return []
        y = "%Y" if len(m["c"]) == 4 else "%y"
        day_first = f"%d{s}%m{s}{y}{rest}"
        return [day_first] if s == "." else [day_first, f"%m{s}%d{s}{y}{rest}"]  # nobody writes the month first with dots
    return []


def readings(values: pd.Series, timezone: str = "UTC", good: float = GOOD) -> dict[str | None, pd.DatetimeIndex]:
    """The ways of reading that understand at least ``good`` of the texts, with the times each one gives."""
    text = values.astype("string").str.strip()
    text = text[text.notna() & (text != "")]
    if not len(text):
        return {}
    number = pd.to_numeric(text.head(1000), errors="coerce")
    if number.notna().mean() >= GOOD and not re.fullmatch(r"(19|20)\d{12}", text.iloc[0]):
        mid = number.median()
        for name, unit in UNIX.items():
            if EARLY.timestamp() <= mid / unit <= LATE.timestamp():
                return {name: parse_times(text, name)}
        return {}
    out: dict[str | None, pd.DatetimeIndex] = {}
    for sample in text.iloc[[0, len(text) // 2, -1]]:
        for fmt in _candidates(sample):
            if fmt not in out:
                t = parse_times(text, fmt, timezone)
                if t.notna().mean() >= good:
                    out[fmt] = t
    return out


def in_order(t: pd.DatetimeIndex) -> bool:
    t = t[t.notna()]
    step = t[1:] - t[:-1]
    return len(t) > 2 and bool((step >= pd.Timedelta(0)).mean() >= 0.999 or (step <= pd.Timedelta(0)).mean() >= 0.999)


def choose(found: dict[str | None, pd.DatetimeIndex], example: str, how: str, *, ordered: bool = False) -> str | None:
    """
    The one way of reading left, or an error that says what to do (``how``). ``ordered``: the times come from a
    recording, so of two readings only one that runs in order can be right.
    """
    if len(found) > 1 and ordered:
        found = {f: t for f, t in found.items() if in_order(t)} or found
    if len(found) == 1:
        return next(iter(found))
    if not found:
        raise PilotError(f"cannot read the time {example!r}; {how}")
    a, b = list(found.values())[:2]
    k = next((i for i in range(len(a)) if a[i] != b[i]), 0)
    raise PilotError(f"the times can be read in two ways: one of them is {a[k]:%d %B %Y} or {b[k]:%d %B %Y}; {how}")
