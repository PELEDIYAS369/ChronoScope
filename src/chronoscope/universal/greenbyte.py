"""Status logs of wind turbines as Greenbyte exports them (Kelmarsh, Penmanshiel) -> statements."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from src.chronoscope.universal.language import Statement, iso

ON_SITE = ("Manual stop - on site", "Manual stop without login", "Manual brake")


def _word(message: str, category: str) -> str:
    """Somebody's work on site, a fault of the machine, or any other stop (tests, wind, grid, a stop by hand from afar)."""
    if message.startswith(ON_SITE):
        return "work"
    return "problem" if category == "Forced outage" and not message.startswith("Manual") else "stop"


def read(files: list[Path]) -> list[Statement]:
    out = set()
    for f in files:
        with f.open(encoding="utf-8-sig") as h:
            head = "".join(next(h) for _ in range(9))
        name = re.search(r"# Turbine: (\w)\w* (\d+)", head)
        span = re.search(r"# Time interval: ([\d :-]+?) - ([\d :-]+?) \(", head)
        if not name or not span or "# Time zone: UTC" not in head:
            raise ValueError(f"{f.name}: not a status log in UTC")
        machine = f"{name[1]}{int(name[2]):02d}"
        out.add(("watched", machine, pd.Timestamp(span[1]), pd.Timestamp(span[2]), "", ""))
        d = pd.read_csv(f, skiprows=9, dtype=str)
        d = d[(d.Status == "Stop") & d.Message.notna()]
        starts, ends = pd.to_datetime(d["Timestamp start"]), pd.to_datetime(d["Timestamp end"].replace("-", None))
        for a, b, m, code, cat in zip(starts, ends, d.Message, d.Code, d["IEC category"], strict=True):
            out.add((_word(m, cat), machine, a, b if b >= a else None, m.strip(), code if isinstance(code, str) else ""))  # an end before the start is a slip: unknown
    rows = sorted(out, key=lambda r: (r[1], r[2], r[0], r[4], str(r[3]), r[5]))
    return [Statement("watched", m, "", {"from": iso(a), "to": iso(b)}) if w == "watched" else
            Statement("event", m, t, {"role": w, "from": iso(a)} | ({"to": iso(b)} if b is not None else {}) | ({"code": c} if c else {}))
            for w, m, a, b, t, c in rows]
