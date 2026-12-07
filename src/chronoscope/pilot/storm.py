"""Does this satellite reset more often in geomagnetic storms? The EXP-011 comparison on a pilot store."""

from __future__ import annotations

import pandas as pd

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft.satnogs import _auto_columns
from src.chronoscope.spacecraft.storm_pool import analyze, clean_counter, uptime_to_counter


def storm_check(store: Store, kp: pd.Series, *, reset_counter: str | None = None, uptime: str | None = None,
                uptime_scale: float = 1.0, storm_kp: float = 5.0) -> dict:
    """``uptime_scale``: seconds per unit of the uptime clock."""
    if not (reset_counter or uptime):
        ups, resets = _auto_columns(pd.DataFrame(columns=store.channels))
        if not (ups or resets):
            raise PilotError("no reset counter or uptime channel found; name one with --reset-counter or --uptime")
        reset_counter, uptime = (resets[0], None) if resets else (None, ups[0])
    name = reset_counter or uptime
    kind, s = store.load(name)
    if kind != "numeric":
        raise PilotError(f"{name} is not a number")
    s.index = s.index.tz_localize("UTC")
    counter = clean_counter(s) if reset_counter else uptime_to_counter(s, scale=uptime_scale)
    sat = analyze({"sat": counter}, kp, storm_kp=storm_kp)["satellites"].get("sat")
    if sat is None:
        raise PilotError("no readings close enough together, or the Kp file does not cover them")
    c, m = sat["crude"], sat["within_month"]
    if c["hours_storm"] < 24 or c["resets_storm"] + c["resets_quiet"] < 5 or m["ci95"] is None:
        verdict = "Not enough data: it takes at least 24 h of storm time, 5 resets, and both kinds of time in a month."
    else:
        lo, hi = m["ci95"]
        tail = f"(ratio {m['ratio']:.2f}, 95% CI {lo:.2f} to {hi:.2f}, comparing within months)"
        verdict = (f"Resets are more frequent in storms {tail}. That is a link, not proof of cause." if lo > 1 else
                   f"Resets are less frequent in storms {tail}." if hi < 1 else
                   f"No clear difference between storm and quiet time {tail}.")
    return {"channel": name, "storm_kp": storm_kp, **c, "within_month": m, "verdict": verdict}
