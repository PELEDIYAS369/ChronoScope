# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — NOAA SWPC real-time solar wind (RTSW) files

SWPC now serves real-time L1 solar wind as one JSON file per instrument, with one row per minute per
spacecraft and an ``active`` flag on the spacecraft SWPC uses operationally:

    https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json   plasma, about the last 24 hours
    https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json    magnetic field, about the last 24 hours

Checked 2026-12-18: the rows come from SOLAR1 (active), ACE and IMAP. The older 7-day products
(products/solar-wind/plasma-7-day.json, mag-7-day.json, plasma-2-hour.json) answer 404, and SWPC stopped
processing DSCOVR on 2026-06-30, so DSCOVR is no longer in the real-time feed.

The live ingesters (noaa_dscovr.py, ace.py) read these files through ``records`` below. It also accepts the
old layout (a header row, then lists) so a saved 7-day file still loads.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Sequence

RTSW_WIND_URL = "https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json"
RTSW_MAG_URL = "https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json"
# A 60-byte file that names the newest minute of SWPC's active solar wind source: a cheap health check.
SUMMARY_SPEED_URL = "https://services.swpc.noaa.gov/products/summary/solar-wind-speed.json"

PLASMA_FIELDS = ("proton_density", "proton_speed", "proton_temperature")
MAG_FIELDS = ("bx_gsm", "by_gsm", "bz_gsm", "bt")

# Old 7-day layout column names -> RTSW names
_OLD_NAMES = {"density": "proton_density", "speed": "proton_speed", "temperature": "proton_temperature"}


def parse_time_tag(text: str) -> datetime:
    """SWPC time tags as UTC: '2026-12-18T04:24:00', '2026-12-17T04:30:11Z' or '2024-01-15 12:00:00.000'."""
    s = str(text).strip().replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"unknown SWPC time tag {text!r}")


def records(raw: object, fields: Sequence[str], *, source: str | None = None,
            active_only: bool = False) -> list[list]:
    """
    Rows as ``[time_tag, *fields, source]`` lists, oldest first.

    RTSW layout (a list of dicts): keeps rows whose ``source`` matches (when given), and with
    ``active_only`` the rows SWPC marks active. A row with a missing value in ``fields`` or a non-zero
    ``overall_quality`` is left out, rather than turned into a made-up zero.
    Old layout (a header row, then lists): rows pass through unchanged, with ``source`` left empty.
    """
    if not isinstance(raw, list) or not raw:
        return []
    if isinstance(raw[0], dict):
        out = []
        for r in raw:
            if not isinstance(r, dict) or "time_tag" not in r:
                continue
            if source is not None and r.get("source") != source:
                continue
            if active_only and r.get("active") is not True:
                continue
            if r.get("overall_quality") not in (None, 0):
                continue
            values = [r.get(f) for f in fields]
            if any(v is None for v in values):
                continue
            out.append([r["time_tag"], *values, r.get("source") or ""])
        return sorted(out, key=lambda row: parse_time_tag(row[0]))
    header = [str(h) for h in raw[0]] if isinstance(raw[0], list) else []
    wanted = [_OLD_NAMES.get(h, h) for h in header]
    if header and all(f in wanted for f in fields):
        idx = [wanted.index(f) for f in fields]
        return [[row[0], *(row[i] if i < len(row) else None for i in idx), ""]
                for row in raw[1:] if isinstance(row, list) and row]
    return [[*row, ""] for row in raw[1:] if isinstance(row, list) and row]


def sources_seen(raw: Iterable[dict]) -> dict[str, bool]:
    """Each spacecraft in an RTSW file and whether SWPC marks it active (for logs and health pages)."""
    seen: dict[str, bool] = {}
    for r in raw:
        if isinstance(r, dict) and r.get("source"):
            seen[r["source"]] = seen.get(r["source"], False) or r.get("active") is True
    return seen
