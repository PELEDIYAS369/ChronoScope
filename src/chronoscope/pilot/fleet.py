"""
Fleet view: one page for several satellites.

    chronoscope pilot fleet --stores sat1_store sat2_store sat3_store
    chronoscope pilot fleet --stores fleet_folder --time 2026-03-01T12:00:00Z

Each satellite keeps its own store and is ranked against its own history, exactly as `pilot rank` does.
Without --time, each satellite's latest hour is compared with its history (a health snapshot).
With --time, every satellite is ranked at the same moment, which shows whether an event touched one
satellite or several. Several at once is a hint to check a shared factor; it is not a finding.

Writes fleet.html (self-contained, no scripts, no network) and fleet.json (for dashboards).
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.ranking import RankResult, rank
from src.chronoscope.pilot.report import SHORT_LIMITS
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import replace
from src.chronoscope.pilot.store import Store

RECENT = pd.Timedelta(hours=1)
STALE = pd.Timedelta(hours=6)
# A channel can be "unusual" by chance. On invented pure-noise telemetry (EXP-022) 1.9% of channel checks were,
# and 46% of 31-channel satellites had at least one. So a satellite only "stands out" when it has more unusual
# channels than chance explains, or one channel far beyond anything seen on noise. Both levels were set on
# invented data (EXP-022) and are not validated on a real fleet.
CHANCE_RATE = 0.02
CHANCE_P = 0.01
STRONG = 10.0  # highest score in 105 pure-noise rankings was 6.84

SHARED_HINT = ("{n} satellites show unusual channels in the same window. A shared factor, such as space weather, a "
               "ground station or ground software change, or a command sent to the whole fleet, is worth checking. "
               "This is a hint, not a finding: ChronoScope does not find causes.")
SNAPSHOT_NOTE = ("Health snapshot: each satellite's latest hour of data is compared with its own history. Live "
                 "automatic detection is not validated (EXP-015), so treat the flags as a reading list, not as alarms.")


@dataclass
class Satellite:
    name: str
    store: str
    last_data: pd.Timestamp | None = None
    result: RankResult | None = None
    error: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def unusual(self) -> list[str]:
        return [x.channel for x in self.result.ranked if x.flagged] if self.result else []

    @property
    def expected(self) -> float:
        """Unusual channels expected by chance alone (EXP-022 rate)."""
        return CHANCE_RATE * len(self.result.ranked) if self.result else 0.0

    @property
    def stands_out(self) -> bool:
        if not self.result or not self.unusual:
            return False
        return (self.result.ranked[0].score >= STRONG or
                chance_of(len(self.unusual), len(self.result.ranked)) < CHANCE_P)

    def row(self) -> dict:
        r = self.result
        return {
            "satellite": self.name, "store": self.store,
            "last_data": _iso(self.last_data),
            "window": [_iso(r.window[0]), _iso(r.window[1])] if r else None,
            "channels": len(r.ranked) if r else 0,
            "unusual": len(self.unusual), "expected_by_chance": round(self.expected, 1),
            "stands_out": self.stands_out,
            "top3": [{"channel": x.channel, "score": round(x.score, 2), "unusual": x.flagged, "detail": x.detail}
                     for x in r.ranked[:3]] if r else [],
            "warnings": (r.warnings if r else []) + self.notes,
            "error": self.error,
        }


@dataclass
class Fleet:
    mode: str  # "snapshot" or "event"
    satellites: list[Satellite]
    time: pd.Timestamp | None = None
    end: pd.Timestamp | None = None
    created: pd.Timestamp = field(default_factory=lambda: pd.Timestamp.now(tz="UTC").tz_localize(None))

    @property
    def flagged(self) -> list[Satellite]:
        """Satellites that stand out (not merely one with an unusual channel, which chance often gives)."""
        return [s for s in self.satellites if s.stands_out]

    def shared_channels(self) -> list[tuple[str, int]]:
        """Channel names that are unusual on two or more of the satellites that stand out."""
        c = Counter(ch for s in self.flagged for ch in set(s.unusual))
        return sorted(((k, n) for k, n in c.items() if n >= 2), key=lambda kn: (-kn[1], kn[0]))

    def hints(self) -> list[str]:
        out = []
        if len(self.flagged) >= 2:
            out.append(SHARED_HINT.format(n=len(self.flagged)))
            shared = self.shared_channels()
            if shared:
                out.append("Unusual on more than one satellite: " +
                           ", ".join(f"{k} ({n} satellites)" for k, n in shared[:10]) + ".")
        return out

    def summary(self) -> str:
        n, ok = len(self.satellites), sum(1 for s in self.satellites if s.result)
        f = len(self.flagged)
        when = (f"at {_t(self.time)} UTC" if self.mode == "event" else "in their latest hour of data")
        failed = f" {n - ok} could not be ranked." if ok < n else ""
        return f"{f} of {ok} satellites stood out {when}.{failed}"

    def to_dict(self) -> dict:
        return {"mode": self.mode, "time": _iso(self.time), "end": _iso(self.end), "created": _iso(self.created),
                "summary": self.summary(), "hints": self.hints(),
                "shared_channels": [{"channel": k, "satellites": n} for k, n in self.shared_channels()],
                "satellites": [s.row() for s in self.satellites], "limits": SHORT_LIMITS}


def chance_of(k: int, n: int, rate: float = CHANCE_RATE) -> float:
    """Probability of k or more unusual channels out of n by chance alone (binomial)."""
    return float(max(0.0, 1.0 - sum(math.comb(n, i) * rate ** i * (1 - rate) ** (n - i) for i in range(k))))


def _iso(t) -> str | None:
    return None if t is None else pd.Timestamp(t).strftime("%Y-%m-%dT%H:%M:%SZ")


def _t(t) -> str:
    return pd.Timestamp(t).strftime("%Y-%m-%d %H:%M")


def find_stores(paths: list[str | Path]) -> list[Path]:
    """Store folders. A folder that is not a store but holds stores counts as all of them."""
    out: list[Path] = []
    for p in map(Path, paths):
        if (p / "meta.json").exists():
            out.append(p)
        elif p.is_dir():
            inner = sorted(q for q in p.iterdir() if (q / "meta.json").exists())
            if not inner:
                raise PilotError(f"{p} is not a telemetry store and holds none")
            out.extend(inner)
        else:
            raise PilotError(f"no telemetry store at {p}")
    if len(set(map(str, out))) != len(out):
        raise PilotError("the same store is listed twice")
    return out


def fleet(stores: list[str | Path], time=None, end=None, *, baseline_days: float | None = None) -> Fleet:
    """Rank every store, at `time` if given, else over each store's latest hour."""
    time = utc(time) if time is not None else None
    end = utc(end) if end is not None else None
    if end is not None and time is None:
        raise PilotError("--end needs --time")
    sats = []
    for path in find_stores(stores):
        st = Store(path)
        sat = Satellite(st.meta.get("name") or path.name, str(path))
        try:
            sat.last_data = st.newest(now())
            if sat.last_data is None:
                raise PilotError("the store is empty")
            if time is None:
                sat.result = rank(st, sat.last_data - RECENT, sat.last_data, baseline_days=baseline_days, finer=False)
            else:
                if sat.last_data < time:
                    raise PilotError(f"no data at that time; the latest is {_t(sat.last_data)} UTC")
                sat.result = rank(st, time, end, baseline_days=baseline_days, finer=False)
        except PilotError as e:
            sat.error = str(e)
        sats.append(sat)
    names = Counter(s.name for s in sats)
    for s in sats:  # two stores with the same satellite name: show the folder too
        if names[s.name] > 1:
            s.name = f"{s.name} ({s.store})"
    newest = max((s.last_data for s in sats if s.last_data is not None), default=None)
    for s in sats:
        if s.last_data is not None and newest - s.last_data > STALE:
            hours = (newest - s.last_data) / pd.Timedelta(hours=1)
            s.notes.append(f"No data for {hours:.0f} h before the newest satellite's last sample.")
    return Fleet("event" if time is not None else "snapshot", sats, time, end)


def html(f: Fleet) -> str:
    e = escape
    rows = []
    for s in sorted(f.satellites, key=lambda s: (bool(s.error), not s.stands_out, -(s.result.ranked[0].score if s.result else 0), s.name)):
        if s.error:
            rows.append(f"<tr class='err'><td>{e(s.name)}</td><td>-</td><td colspan='2'>Not ranked: {e(s.error)}</td>"
                        f"<td>{e(_t(s.last_data)) if s.last_data is not None else '-'}</td>"
                        f"<td>{'<br>'.join(e(n) for n in s.notes)}</td></tr>")
            continue
        r = s.result
        top = "<ol>" + "".join(f"<li{' class=hit' if x.flagged else ''}>{e(x.channel)}: {e(x.detail)}</li>"
                               for x in r.ranked[:3]) + "</ol>"
        cls = " class='hit'" if s.stands_out else ""
        warn = "<br>".join(e(w) for w in r.warnings + s.notes)
        rows.append(f"<tr{cls}><td>{e(s.name)}</td><td>{len(s.unusual)} of {len(r.ranked)}<br><small>about {s.expected:.1f} by chance</small></td><td>{top}</td>"
                    f"<td>{e(_t(r.window[0]))} to {e(_t(r.window[1]))}</td><td>{e(_t(s.last_data))}</td>"
                    f"<td>{warn}</td></tr>")
    hints = "".join(f"<p class='hint'>{e(h)}</p>" for h in f.hints())
    note = f"<p>{e(SNAPSHOT_NOTE)}</p>" if f.mode == "snapshot" else ""
    title = "Fleet health snapshot" if f.mode == "snapshot" else f"Fleet at {_t(f.time)} UTC"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>
body{{font:15px/1.45 system-ui,sans-serif;margin:2em auto;max-width:1100px;padding:0 1em;color:#1b1f24}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #d0d7de;padding:.45em;text-align:left;vertical-align:top}}
tr.hit td:first-child{{border-left:4px solid #b35900;font-weight:600}}tr.err{{color:#57606a}}
li.hit{{font-weight:600}}ol{{margin:0;padding-left:1.2em}}.hint{{background:#fff8e6;border-left:4px solid #b35900;padding:.5em .8em}}
small{{color:#57606a}}
</style></head><body>
<h1>{e(title)}</h1>
<p><b>{e(f.summary())}</b></p>
{hints}{note}
<table><thead><tr><th>Satellite</th><th>Unusual channels</th><th>Top 3</th><th>Window (UTC)</th>
<th>Latest data (UTC)</th><th>Warnings</th></tr></thead><tbody>
{''.join(rows)}
</tbody></table>
<p><small>A satellite stands out when it has more unusual channels than chance explains, or one channel far
beyond anything seen on noise (levels set on invented data, EXP-022). {e(SHORT_LIMITS)} Made {e(_t(f.created))} UTC.</small></p>
</body></html>
"""


def write(f: Fleet, folder: str | Path) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    page, data = folder / "fleet.html", folder / "fleet.json"
    for path, text in ((page, html(f)), (data, json.dumps(f.to_dict(), indent=1))):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        replace(tmp, path)  # a reader (GET /fleet) never sees half a file
    return page, data
