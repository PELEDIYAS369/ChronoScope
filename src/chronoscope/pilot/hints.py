"""
Hints about the kind of event, shown in reports. None of them finds the cause.

- command: EXP-017's frozen rule (15 minutes, alpha 0.01): was an unusual telecommand sent just before?
- first movers: which unusual channels may have moved first. Unvalidated.
- late steps: what practically always follows a change of a signal and did not come this time (EXP-057, pilot/steps.py).
- groups: unusual channels per subsystem, if the mapping file names subsystems. Unvalidated.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, utc
from src.chronoscope.pilot.files import parse_times
from src.chronoscope.pilot.ranking import RankResult
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft import command_hint as ch

WINDOW, ALPHA = 15, 0.01  # EXP-017, frozen
MIN_HISTORY = pd.Timedelta(days=30)
FILE = "commands.parquet"
NOTE = ("Hints, not causes. The command hint was tested on two ESA missions (EXP-017); it relies on a list of past events, "
        "and one mission had too few anomalies to be sure. Late steps were tested on one station with a real control and simulated "
        "sensors and valves (EXP-057); steps also go missing when a machine stops for another reason. The other hints are not validated.")


def read_commands(cfg: PilotConfig, store: Store) -> int:
    """Copy the command log (CSV) into the store."""
    src, path = cfg.commands, cfg.path(cfg.commands["path"])
    if not path.exists():
        raise PilotError(f"command log not found: {path}")
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig", sep=src.get("delimiter", ","), skipinitialspace=True)
    for c in (src["time_column"], src["name_column"]):
        if c not in df.columns:
            raise PilotError(f"{path.name} has no column {c!r}; its columns are: {', '.join(map(str, df.columns[:30]))}")
    t = parse_times(df[src["time_column"]], src.get("time_format"), src.get("timezone", "UTC"))
    out = pd.DataFrame({"time": t, "name": df[src["name_column"]].to_numpy()}).dropna().sort_values("time")
    if len(df) and len(out) < len(df) / 2:
        raise PilotError(f"{path.name}: most rows have an unreadable time; set commands.time_format")
    out.to_parquet(store.root / FILE, index=False)
    return len(out)


def unusual_commands(store: Store, start: pd.Timestamp, history: pd.Timestamp, events: list) -> list[str] | str | None:
    """
    For each start in ``events``, none later than ``start``: the unusual command sent around it, or "". A sentence if the log
    cannot tell, None without a log. Only data from before ``start`` is the reference.
    """
    path = store.root / FILE
    if not path.exists():
        return None
    df = pd.read_parquet(path)
    w = pd.Timedelta(minutes=WINDOW)
    if df.empty or df["time"].iloc[-1] < start - w:
        return "The command log ends before the anomaly, or is empty, so it gives no hint."
    lo, hi = max(history, df["time"].iloc[0]), start - w
    busy = [(utc(a), utc(b)) for a, b in store.meta["known_events"] if utc(a) < hi]
    no_history = "There is too little normal history in the command log for a hint."
    if hi - lo < MIN_HISTORY:
        return no_history
    try:
        ref = ch.reference_starts(lo, hi, w + ch.AFTER, busy)
    except ValueError:
        return no_history
    cmds = {str(n): np.sort(g.to_numpy().astype("datetime64[ns]")) for n, g in df.groupby("name")["time"]}
    s, name = ch.CommandHint(cmds, ref, w + ch.AFTER).surprise(np.array([t - w for t in events], dtype="datetime64[ns]"))
    return [n if n and q <= ALPHA else "" for n, q in zip(name, s)]


def command_hint(store: Store, start: pd.Timestamp, history: pd.Timestamp) -> str | None:
    """One sentence, or None without a command log."""
    found = unusual_commands(store, start, history, [start])
    if found is None or isinstance(found, str):
        return found
    if found[0]:
        return (f"Command-linked: {found[0]} was sent between {WINDOW} minutes before and 5 minutes after the start, which is "
                "unusual. This may be an expected reaction to a command.")
    return (f"Not command-linked: no unusual command between {WINDOW} minutes before and 5 minutes after the start. "
            "That points more to a true anomaly.")


def first_movers(r: RankResult) -> str | None:
    f = [x for x in r.ranked if x.flagged and x.onset is not None]
    if len(f) < 2:
        return None
    limit = min(x.onset_late if x.onset_late is not None else r.window[1] for x in f)
    first = [x.channel for x in sorted(f, key=lambda x: x.onset) if x.onset <= limit]
    if len(first) == len(f):
        return f"Which of the {len(f)} unusual channels moved first cannot be told."
    shown = ", ".join(first[:8]) + (", ..." if len(first) > 8 else "")
    return f"May have moved first: {shown} (of {len(f)} unusual channels)."


def groups(store: Store, r: RankResult) -> str | None:
    names = store.meta.get("groups") or {}
    total, odd = {}, {}
    for x in r.ranked:
        g = names.get(x.channel)
        if g is not None:
            total[g] = total.get(g, 0) + 1
            odd[g] = odd.get(g, 0) + x.flagged
    hit = sorted((g for g in odd if odd[g]), key=lambda g: -odd[g] / total[g])
    return "Unusual channels by subsystem: " + ", ".join(f"{g} {odd[g]} of {total[g]}" for g in hit) + "." if hit else None


def hints(store: Store, r: RankResult) -> list[str]:
    return [h for h in (command_hint(store, r.start, r.reference[0]), *r.steps, first_movers(r), groups(store, r)) if h]
