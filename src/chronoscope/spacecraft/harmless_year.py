"""
EXP-038: what marking harmless alerts does over a year, on wind turbine data that was used before (CARE to Compare).

``python -m src.chronoscope.spacecraft.harmless_year CARE_To_Compare.zip`` runs the shipped live rule over every recording:
PAST samples as history, then the rest of the healthy year, then the stretch that leads up to a failure or is healthy.
It runs twice: nobody answers the alerts, or each alert of the healthy year is marked harmless DELAY samples later.
"""

from __future__ import annotations

import json
import sys
import zipfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.chronoscope.spacecraft.range_alert import NEVER, RangeAlert
from src.chronoscope.spacecraft.turbines import held, recording, score, table

PAST = 20_000
DELAY = 144  # samples (a day) until someone marks an alert
MERGE = 250  # alerts at most this many samples apart are one


def one_channel(past: np.ndarray, new: np.ndarray, delay: int | None, year: int) -> tuple[np.ndarray, int]:
    """(which samples alert, how many marks). ``delay``: None, or samples until an alert before ``year`` is marked harmless."""
    rule, out = RangeAlert(past), np.zeros(len(new), bool)
    began, quiet, marks = None, MERGE + 1, 0
    for t, v in enumerate(new.tolist()):
        out[t] = rule.step(v)
        if delay is None:
            continue
        x = sum(rule.last) / len(rule.last)
        if out[t] and began is None and quiet > MERGE and t < year:
            began, low, high = t, x, x
        quiet = 0 if out[t] else quiet + 1
        if began is not None:
            low, high = min(low, x), max(high, x)
            if t - began >= delay:
                rule.lo, rule.hi, rule.alerted = min(rule.lo, low), max(rule.hi, high), NEVER
                began, quiet, marks = None, MERGE + 1, marks + 1
    return out, marks


def incidents(alert: np.ndarray) -> int:
    at = np.flatnonzero(alert)
    return int(len(at) > 0) + int((np.diff(at) > MERGE).sum())


def judge(job: tuple) -> dict:
    path, farm, event, first, last, failure = job
    r = recording(path, farm, event)
    new = np.vstack([r["past"][PAST:], r["new"][r["normal"]]])
    year = len(r["past"]) - PAST
    start, end = (int(np.searchsorted(r["id"], v)) for v in (first, last))
    out: dict = {"farm": farm, "event": event, "failure": failure}
    for name, delay in (("unanswered", None), ("marked", DELAY)):
        alert, marks = np.zeros(len(new), bool), 0
        for c in range(new.shape[1]):
            a, m = one_channel(r["past"][:PAST, c], new[:, c], delay, year)
            alert |= a
            marks += m
        out[name] = {"alarm": score(held(alert[year:], r["normal"]), r["normal"], start, end, failure)["alarm"], "marks": marks,
                     "year alerting": float(alert[:year].mean()), "year incidents": incidents(alert[:year]), "year days": year / 144}
    return out


def main(argv: list[str] | None = None) -> None:
    path = (argv if argv is not None else sys.argv[1:])[0]
    jobs = []
    with zipfile.ZipFile(path) as z:
        for farm in "ABC":
            for e in table(z, f"Wind Farm {farm}/event_info.csv").itertuples():
                jobs.append((path, farm, int(e.event_id), int(e.event_start_id), int(e.event_end_id), e.event_label == "anomaly"))
    with Pool(4) as pool:
        rows = pool.map(judge, jobs, chunksize=1)
    Path("harmless_year.json").write_text(json.dumps(rows))
    fail = [r for r in rows if r["failure"]]
    fine = [r for r in rows if not r["failure"]]
    for name in ("unanswered", "marked"):
        print(name, {"found": f"{sum(r[name]['alarm'] for r in fail)} of {len(fail)}",
                     "false": f"{sum(r[name]['alarm'] for r in fine)} of {len(fine)}",
                     "share of the year alerting": round(float(np.mean([r[name]["year alerting"] for r in rows])), 3),
                     "incidents per 30 days": round(30 * sum(r[name]["year incidents"] for r in rows) / sum(r[name]["year days"] for r in rows), 2),
                     "marks per recording": round(float(np.mean([r[name]["marks"] for r in rows])), 1)})


if __name__ == "__main__":
    main()
