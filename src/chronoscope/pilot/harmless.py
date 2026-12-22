"""
"That alert was harmless": an operator's answer to an unusual-change alert (``unusual.py``), kept in harmless.jsonl.

From then on what the channel did during that alert counts as normal for it, so the same level does not alert again.
Going further than that still does. It can be undone. Only the named channels change, and only unusual-change alerts can
be marked: an alert about the operator's own limits is answered by changing the limits.

The price, measured on a year of real wind turbine data (EXP-038): fewer false alarms, but also fewer failures found.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.state import append_line, read_lines

FILE = "harmless.jsonl"
TOGETHER = pd.Timedelta(minutes=30)  # alerts this close belong to one happening
SECOND = pd.Timedelta(seconds=1)  # alerts.log holds whole seconds
TAIL = 256 * 1024  # bytes of alerts.log that are read: it grows for as long as the watch runs
ALERT_LINE = re.compile(r"^UNVALIDATED ALERT (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC (.+?): (.+)$")
UNUSUAL = "unusual change"


def recent(root) -> list[tuple[pd.Timestamp, str, str]]:
    """The newest alerts in alerts.log as (time, channel, message), oldest first; lines it cannot read are left out."""
    try:
        with (Path(root) / "alerts.log").open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - TAIL))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    return [(utc(m[1]), m[2], m[3]) for m in (ALERT_LINE.match(x.strip()) for x in lines) if m]


def marks(root) -> dict[str, set[pd.Timestamp]]:
    """Per channel, the times of the alerts that are marked harmless now."""
    out: dict[str, set[pd.Timestamp]] = {}
    rows, _bad = read_lines(Path(root) / FILE, lambda r: (str(r["channel"]), utc(r["time"]), bool(r["harmless"])))
    for channel, time, harmless in rows:
        times = out.setdefault(channel, set())
        times.add(time) if harmless else times.discard(time)
    return {c: t for c, t in out.items() if t}


def mark(root, time, channel: str | None = None, undo: bool = False) -> list[str]:
    """Mark (or ``undo``) the channel's alert at ``time``; without a channel, every one within TOGETHER of it."""
    at = utc(time).floor("s")
    found = [(t, c, m) for t, c, m in recent(root)
             if (t == at if channel is not None else abs(t - at) <= TOGETHER) and channel in (None, c)]
    unusual = sorted({(c, t) for t, c, m in found if m.startswith(UNUSUAL)})
    if not unusual:
        raise PilotError("only unusual-change alerts can be marked harmless; for an alert about a limit or a range, change "
                         "channels.limits in the mapping file" if found else f"no alert at {at} UTC"
                         + (f" in {channel}" if channel else "") + " among the recent ones in alerts.log")
    now = marks(root)
    for c, t in unusual:
        if (t in now.get(c, ())) == undo:
            append_line(Path(root) / FILE, json.dumps({"channel": c, "time": str(t), "harmless": not undo}))
    return sorted({c for c, _ in unusual})
