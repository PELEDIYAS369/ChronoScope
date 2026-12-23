"""
EXP-049: live alerts on a real small satellite, EIRSAT-1 (zenodo 15256385, CC BY 4.0).

    python -m src.chronoscope.spacecraft.eirsat practice --zip "EIRSAT-1 Dataset.zip" --json p.json
    python -m src.chronoscope.spacecraft.eirsat test --zip "EIRSAT-1 Dataset.zip" --json t.json     # run once
"""

from __future__ import annotations

import argparse
import json
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.change_alert import ChangeAlert, Together
from src.chronoscope.spacecraft.range_alert import RangeAlert

ROOT = "EIRSAT-1 Dataset/"
STAGED, REAL = "Flight Test Data/flighttest_dataset.csv", "TVAC Test Data/tvac_dataset.csv"
MONTHS = ("Dec", "Jan", "feb", "Mar")
WARM = 1_000  # samples of a channel before a rule says anything
MERGE = 250  # alerts of one channel at most this many samples apart are one, told once
K = 10.5  # the threshold of EXP-034, in standard deviations from the mean
EPISODE = 7_200  # seconds: labelled rows closer than this are one fault
EARLY, SOON = 60, 3_600  # an alarm counts for a fault from EARLY before its first labelled row to SOON after it
LEARN = 14  # days of flight before alarms count
LARGEST = 1e30  # packed bits read as a number are larger
RULES = {"threshold, together": ("threshold", 3), "threshold, any channel": ("threshold", 1), "shipped, any channel": ("shipped", 1),
         "shipped, together": ("shipped", 3), "new, any channel": ("new", 1), "new, together": ("new", 3)}
CANDIDATE, TODAY = "threshold, together", "shipped, any channel"
LEAST, CHANCE, QUIET = 4, 0.01, 1.0  # faults found, probability by luck, flight alarms a week


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #


def numeric(d: pd.DataFrame, clock: np.ndarray, columns: list[str]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Each channel's (seconds, values), without empty cells, packed bits and channels that never change."""
    out = {}
    for c in columns:
        v = pd.to_numeric(d[c], errors="coerce").to_numpy(float)
        ok = np.isfinite(v) & (np.abs(v) < LARGEST) & np.isfinite(clock)
        if ok.sum() > WARM and np.ptp(v[ok]) > 0:
            out[c] = clock[ok], v[ok]
    return out


def ground(z: zipfile.ZipFile, name: str) -> tuple[dict, list[tuple[float, float, str]], tuple[float, float]]:
    """(channels, faults as (first, last, label), span) of one recording of the test campaign."""
    with z.open(ROOT + name) as fh:
        d = pd.read_csv(fh, low_memory=False)
    labels = [c for c in d if c.startswith("Anomaly")]
    clock = d["OBT"].to_numpy(float)
    marked = d[labels].apply(pd.to_numeric, errors="coerce").fillna(0).to_numpy() != 0
    rows = np.flatnonzero(marked.any(1))
    faults = [(clock[p[0]], clock[p[-1]], "+".join(c for c, on in zip(labels, marked[p].any(0)) if on))
              for p in np.split(rows, np.flatnonzero(np.diff(clock[rows]) > EPISODE) + 1)]
    channels = [c for c in d if c not in {*labels, "OBT", "Channel", "Row_ID"} and not c.startswith("Unnamed")]
    return numeric(d, clock, channels), faults, (clock[0], clock[-1])


def flight(z: zipfile.ZipFile) -> tuple[dict, np.ndarray]:
    """(channels, clock) of the main housekeeping frames in orbit, December 2023 to March 2024."""
    names = {n.rsplit("/", 1)[-1].lower().replace("_", ""): n for n in z.namelist() if "Flight Data/CSVs" in n and "MACOSX" not in n}
    parts = []
    for m in MONTHS:
        with z.open(names[f"channel15{m.lower()}.csv"]) as fh:
            parts.append(pd.read_csv(fh, low_memory=False))
    d = pd.concat(parts, ignore_index=True)
    d["OBT"] = pd.to_numeric(d["OBT"], errors="coerce")
    d = d.dropna(subset=["OBT"]).drop_duplicates("OBT", keep="last").sort_values("OBT", kind="stable")
    skip = {"OBT", "RowID"}
    return numeric(d, d["OBT"].to_numpy(float), [c for c in d if c and c not in skip and not c.startswith("Unnamed")]), d["OBT"].to_numpy(float)


# --------------------------------------------------------------------------- #
# Rules
# --------------------------------------------------------------------------- #


def threshold(v: np.ndarray) -> np.ndarray:
    """More than K standard deviations from the mean of everything before."""
    n = np.arange(len(v))
    x = v - v[0]
    s, q = np.r_[0, np.cumsum(x)[:-1]], np.r_[0, np.cumsum(x * x)[:-1]]
    with np.errstate(all="ignore"):
        mean = s / n
        sd = np.sqrt(np.maximum(q / n - mean**2, 0))
    floor = np.maximum(0.01 * np.maximum.accumulate(np.abs(v)), 1e-9)
    return np.abs(x - mean) > K * np.where(sd > 0, sd, floor)


def told(job: tuple[str, np.ndarray, np.ndarray, str]) -> list[tuple[float, str]]:
    """The times at which one channel tells of something new."""
    name, t, v, kind = job
    if kind == "threshold":
        on = threshold(v)[WARM:]
    else:
        rule = (ChangeAlert if kind == "new" else RangeAlert)(v[:WARM])
        on = np.fromiter((rule.step(x) for x in v[WARM:].tolist()), bool, len(v) - WARM)
    at = np.flatnonzero(on)
    return [(float(t[WARM + i]), name) for i in at[np.diff(at, prepend=-10 * MERGE) > MERGE]]


def alarms(messages: list[tuple[float, str]], channels: int) -> list[tuple[float, list[str]]]:
    both = Together(channels=channels)
    return [(t, names) for t, c in sorted(messages) if (names := both.add(t, c))]


def run(channels: dict) -> dict[str, list[tuple[float, list[str]]]]:
    jobs = [(c, t, v, kind) for kind in ("new", "shipped", "threshold") for c, (t, v) in channels.items()]
    by = {"new": [], "shipped": [], "threshold": []}
    with ProcessPoolExecutor() as pool:
        for job, m in zip(jobs, pool.map(told, jobs, chunksize=8)):
            by[job[3]] += m
    return {name: alarms(by[kind], n) for name, (kind, n) in RULES.items()}


# --------------------------------------------------------------------------- #
# Scores
# --------------------------------------------------------------------------- #


def luck(p: list[float], k: int) -> float:
    """Probability of k or more hits, each with its own chance."""
    d = np.array([1.0])
    for x in p:
        d = np.convolve(d, [1 - x, x])
    return float(d[k:].sum())


def faults_found(found: list, faults: list, span: tuple[float, float]) -> dict:
    times = np.array([t for t, _ in found])
    rows = []
    for a, b, label in faults:
        hit = [(t, names) for t, names in found if a - EARLY <= t <= a + SOON]
        rows.append({"start": a, "hours": round((b - a) / 3600, 2), "label": label, "minutes": round((hit[0][0] - a) / 60, 1) if hit else None,
                     "channels": hit[0][1][:8] if hit else []})
    # by luck: the share of the time outside the faults from which an alarm follows within the same window
    grid = np.arange(span[0], span[1], 60.0)
    free = grid[~np.any([(grid >= a - SOON) & (grid <= b + SOON) for a, b, _ in faults], axis=0)]
    share = float(np.mean([np.any((times >= g - EARLY) & (times <= g + SOON)) for g in free])) if len(times) else 0.0
    other = [t for t in times if not any(a - EARLY <= t <= b + SOON for a, b, _ in faults)]
    n = sum(r["minutes"] is not None for r in rows)
    return {"found": int(n), "faults": len(rows), "by luck": luck([share] * len(rows), n), "other alarms": len(other),
            "other alarms a day": round(len(other) / (len(free) / 1440), 2), "rows": rows}


def quiet(found: list, clock: np.ndarray) -> dict:
    """Alarms in flight. Time counts only where frames were received: pauses over an hour are left out."""
    step = np.minimum(np.diff(clock, prepend=clock[0]), 3600)
    late = clock >= clock[0] + LEARN * 86_400
    weeks = {"learning": step[~late].sum() / 604_800, "counted": step[late].sum() / 604_800}
    start = clock[0] + LEARN * 86_400
    out = {"learning": int(sum(t < start for t, _ in found)), "counted": int(sum(t >= start for t, _ in found))}
    return {"weeks": {k: round(float(v), 2) for k, v in weeks.items()}, "alarms": out, "a week": round(float(out["counted"] / weeks["counted"]), 2),
            "rows": [{"day": round((t - clock[0]) / 86_400, 2), "channels": names[:8]} for t, names in found if t >= start][:60]}


def test(z: zipfile.ZipFile) -> dict:
    channels, faults, span = ground(z, REAL)
    out = {"ground channels": len(channels)}
    found = run(channels)
    out["real faults"] = {k: faults_found(v, faults, span) for k, v in found.items()}
    channels, clock = flight(z)
    out["flight channels"], out["flight samples"] = len(channels), int(sum(len(v) for _, v in channels.values()))
    out["flight"] = {k: quiet(v, clock) for k, v in run(channels).items()}
    a, b = out["real faults"][CANDIDATE], out["flight"][CANDIDATE]
    today = out["real faults"][TODAY]["found"], out["flight"][TODAY]["a week"]
    passed = {"faults": a["found"] >= LEAST, "luck": a["by luck"] < CHANCE, "flight": b["a week"] <= QUIET,
              "better than today": a["found"] >= today[0] and b["a week"] < today[1]}
    return {"verdict": "PASS" if all(passed.values()) else "FAIL", "marks": passed, **out}


def practice(z: zipfile.ZipFile) -> dict:
    channels, faults, span = ground(z, STAGED)
    return {"ground channels": len(channels), "staged faults": {k: faults_found(v, faults, span) for k, v in run(channels).items()}}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-049: live alerts on EIRSAT-1.")
    p.add_argument("part", choices=["practice", "test"])
    p.add_argument("--zip", required=True, type=Path)
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.part == "test" and a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    with zipfile.ZipFile(a.zip) as z:
        out = (test if a.part == "test" else practice)(z)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for part in ("staged faults", "real faults", "flight"):
        for name, r in out.get(part, {}).items():
            print(f"{part:<14} {name:<24}", {k: v for k, v in r.items() if k != "rows"})
    print({k: out[k] for k in ("verdict", "marks") if k in out})


if __name__ == "__main__":
    main()
