"""
EXP-050: the alarm for several channels that jump together, on ESA missions, over years.

    python -m src.chronoscope.spacecraft.together_test --mission ESA-Mission1 --leave-out 2006-04-01 2008-01-01 --json m1.json   # run once
    python -m src.chronoscope.spacecraft.together_test --mission ESA-Mission1 --leave-out 2006-04-01 2008-01-01 --repaired --json r.json

``--repaired`` looks at the repaired alert for single channels (``change_alert.py``) instead, with the same counting.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.change_alert import ChangeAlert
from src.chronoscope.spacecraft.eirsat import luck
from src.chronoscope.spacecraft.esa_adb import ESAMission
from src.chronoscope.spacecraft.range_alert import RangeAlert
from src.chronoscope.spacecraft.together import LEAST, MERGE, alarms, jumps

MINUTE, HOUR, DAY = pd.Timedelta(minutes=1), pd.Timedelta(hours=1), pd.Timedelta(days=1)
LEARN = 365 * DAY  # before alarms count
RULES = {"candidate": ("two", 3), "one sample, together": ("one", 3), "two in a row, any channel": ("two", 1),
         "one sample, any channel": ("one", 1), "today": ("shipped", 1), "today, together": ("shipped", 3)}
REPAIRED = {"repaired": ("repaired", 1), "repaired, together": ("repaired", 3)}
FOUND, RIGHT, A_MONTH, CHANCE = 0.40, 0.80, 1.0, 0.01


def _live(rule, v: np.ndarray) -> np.ndarray:
    """Where a live rule built from the first samples tells, once per incident."""
    at = LEAST + np.flatnonzero(np.fromiter(map(rule.step, v[LEAST:].tolist()), bool, len(v) - LEAST))
    return at[np.diff(at, prepend=-10 * MERGE) > MERGE]


def told(mission: str, c: str, shipped: bool = True, repaired: bool = False) -> dict[str, list[tuple[float, str]]]:
    """The times (seconds since 1970) at which one channel tells, by each rule."""
    s = pd.to_numeric(ESAMission(mission).read_channel(c), errors="coerce").dropna()
    s = s[~s.index.duplicated()]
    t, v = s.index.as_unit("ns").asi8 / 1e9, s.to_numpy(float)
    if len(v) <= LEAST or np.ptp(v) == 0:
        return {}
    if repaired:
        out = {"repaired": _live(ChangeAlert(v[:LEAST]), v)}
    else:
        out = {"one": jumps(v, in_a_row=1), "two": jumps(v)}
        if shipped:
            out["shipped"] = _live(RangeAlert(v[:LEAST]), v)
    return {k: [(float(t[i]), c) for i in at] for k, at in out.items()}


def score(times: list[float], events: list, span: tuple[pd.Timestamp, pd.Timestamp], left_out: list) -> dict:
    """Anomalies found, and alarms outside every labelled event, in the time that counts."""
    def counts(t: pd.Timestamp) -> bool:
        return span[0] + LEARN <= t <= span[1] and not any(a <= t < b for a, b in left_out)

    at = [t for t in (pd.Timestamp(x, unit="s") for x in times) if counts(t)]
    near = [(e.start - MINUTE, max(e.end, e.start) + HOUR, e.category) for e in events]
    inside = [{k for a, b, k in near if a <= t <= b} for t in at]
    other = sum(not k for k in inside)
    days = (span[1] - span[0] - LEARN - sum((b - a for a, b in left_out), pd.Timedelta(0))) / DAY
    rows, by_luck = [], []
    for e in events:
        if not counts(e.start):
            continue
        end = min(max(e.end, e.start + HOUR), e.start + DAY)
        hit = [t for t in at if e.start - MINUTE <= t <= end]
        rows.append({"id": e.event_id, "category": e.category, "start": str(e.start), "channels": len(e.channels),
                     "minutes": round((hit[0] - e.start) / MINUTE, 1) if hit else None})
        if e.category == "Anomaly":
            by_luck.append(float(1 - np.exp(-other / days * ((end - e.start) / DAY))))
    anomalies = [r for r in rows if r["category"] == "Anomaly"]
    found, right = sum(r["minutes"] is not None for r in anomalies), sum("Anomaly" in k for k in inside)
    return {"found": found, "anomalies": len(anomalies), "within an hour": sum(r["minutes"] is not None and r["minutes"] <= 60 for r in anomalies),
            "other alarms": other, "other alarms a month": round(other / (days / 30.4), 3), "alarms in an anomaly": right,
            "right": round(right / max(right + other, 1), 3), "by luck": luck(by_luck, found),
            "expected operations noticed": sum(r["minutes"] is not None for r in rows if r["category"] == "Rare Event"),
            "expected operations": sum(r["category"] == "Rare Event" for r in rows), "rows": rows}


def test(root: str, left_out: list, processes: int = 4, shipped: bool = True, repaired: bool = False) -> dict:
    m = ESAMission(root)
    names = list(m.channels)
    with ProcessPoolExecutor(processes) as pool:
        got = list(pool.map(told, [root] * len(names), names, [shipped] * len(names), [repaired] * len(names)))
    events = m.events(None)
    span = min(e.start for e in events).normalize(), max(e.end for e in events)
    out = {name: score([t for t, _ in alarms([x for g in got for x in g.get(kind, [])], n)], events, span, left_out)
           for name, (kind, n) in (REPAIRED if repaired else RULES).items() if shipped or kind != "shipped"}
    about = {"channels": sum(bool(g) for g in got), "counted from": str(span[0] + LEARN), "to": str(span[1]), "rules": out}
    if repaired:
        return about
    r, today = out["candidate"], out.get("today")
    marks = {"found": r["found"] >= FOUND * r["anomalies"], "right": r["right"] >= RIGHT, "a month": r["other alarms a month"] <= A_MONTH,
             "luck": r["by luck"] < CHANCE, "better than today": today is None or r["other alarms"] <= today["other alarms"] / 10}
    return {"verdict": "PASS" if all(marks.values()) else "FAIL", "marks": marks, **about}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-050: several channels together, on ESA missions.")
    p.add_argument("--mission", required=True)
    p.add_argument("--leave-out", nargs=2, type=pd.Timestamp, metavar=("FROM", "TO"))
    p.add_argument("--repaired", action="store_true", help="the repaired alert for single channels instead; no verdict")
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    out = test(a.mission, [tuple(a.leave_out)] if a.leave_out else [], repaired=a.repaired)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for name, r in out["rules"].items():
        print(f"{name:<26}", {k: v for k, v in r.items() if k != "rows"})
    print({k: v for k, v in out.items() if k != "rules"})


if __name__ == "__main__":
    main()
