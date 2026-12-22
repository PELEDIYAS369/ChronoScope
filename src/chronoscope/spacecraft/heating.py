"""
EXP-039: the live alert and the report as shipped, on real district heating stations (PreDist, zenodo 19496480).

Test A: how often the live rule (range_alert.py) alerts in the week before a customer's report and in ordinary weeks.
``--matched`` compares with ordinary weeks that have the same length of history: the fairer comparison, added after the test.
Test B: whether ``pilot rank``'s method points at the hot water or the heating part when the customer missed that one.

    python -m src.chronoscope.spacecraft.heating --root "<unpacked>/manufacturer 1"
"""

from __future__ import annotations

import argparse
import json
import re
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.ranking import FLAG, rank
from src.chronoscope.pilot.unusual import MIN_PAST
from src.chronoscope.spacecraft.range_alert import alerts
from src.chronoscope.spacecraft.root_channel import f_half

DAY = pd.Timedelta(days=1)
WEEK = 7 * DAY
METERS = ("energy", "volume")  # counters
LEAD, SHARE = 36, 0.99  # the plain threshold, set on manufacturer 1
N_BOOT, SEED = 10_000, 39
CHANCE = 0.5


def part(channel: str) -> str:
    return "water" if "_dhw_" in channel else "heating" if "_hc1" in channel else "other"


def complaint(text: str) -> str | None:
    """The part of the station that the customer missed, if it is exactly one."""
    text = str(text).lower()
    water, heating = "dhw" in text or "hot water" in text, bool(re.search(r"\bheat\b", text))
    return None if water == heating else "water" if water else "heating"


def station(root: Path, number: int) -> pd.DataFrame:
    x = pd.read_csv(root / "operational_data" / f"substation_{number}.csv", sep=";", index_col=0, parse_dates=True)
    x = x.apply(pd.to_numeric, errors="coerce")
    return x[~x.index.duplicated(keep="last")].sort_index().drop(columns=[c for c in x if c.endswith(METERS)])


def tables(root: Path) -> dict[str, pd.DataFrame]:
    out = {}
    for name, dates in (("faults", ["Report date", "Possible anomaly start", "Training start", "Training end"]),
                        ("normal_events", ["Event start", "Event end", "Training start", "Training end"]),
                        ("disturbances", ["Event start"])):
        out[name] = pd.read_csv(root / f"{name}.csv", sep=";", parse_dates=dates).rename(columns={"substation ID": "station"})
    return out


def fault_weeks(faults: pd.DataFrame) -> list[dict]:
    """The week up to each usable report, or the first week of a fault that was visible for longer."""
    out = []
    for _, r in faults[faults["efd_possible"].astype(str).str.lower() == "true"].iterrows():
        end = r["Report date"]
        if r["Possible anomaly start"] < end - WEEK:
            end = r["Possible anomaly start"] + WEEK
        last = end - 14 * DAY
        out.append({"id": int(r["Event ID"]), "station": int(r.station), "kind": "fault", "start": end - WEEK, "end": end, "from": r["Training start"],
                    "to": min(last, r["Training end"]) if pd.notna(r["Training end"]) else last, "missed": complaint(r["Problem EN"])})
    return out


def picked_weeks(normal: pd.DataFrame) -> list[dict]:
    return [{"id": int(r["Event ID"]), "station": int(r.station), "kind": "picked", "start": r["Event start"], "end": r["Event end"],
             "from": r["Training start"], "to": min(r["Training end"], r["Event start"])} for _, r in normal.iterrows()]


def ordinary_weeks(number: int, first: pd.Timestamp, last: pd.Timestamp, listed: pd.Series) -> list[dict]:
    """Every 28 days from day 180, unless a report or maintenance is listed within 14 days."""
    out, t = [], first + 180 * DAY
    while t + WEEK <= last:
        if not ((listed > t - 14 * DAY) & (listed < t + WEEK + 14 * DAY)).any():
            out.append({"id": len(out), "station": number, "kind": "ordinary", "start": t, "end": t + WEEK,
                        "from": max(first + 30 * DAY, t - 730 * DAY), "to": t - WEEK})
        t += 28 * DAY
    return out


def lead(alert: np.ndarray) -> int:
    """The most that alerting samples ever outweigh quiet ones."""
    level = top = 0
    for a in alert:
        level = level + 1 if a else max(level - 1, 0)
        top = max(top, level)
    return top


def judge(x: pd.DataFrame, week: dict, reports: pd.Series) -> dict:
    """Which channels the live rule alerts on in the week, and whether the plain threshold does."""
    begin = x.index[0] if pd.isna(week["from"]) else week["from"]
    past = x[(x.index >= begin) & (x.index <= week["to"])]
    for t in reports:
        past = past[(past.index < t - 2 * DAY) | (past.index > t + 2 * DAY)]
    new = x[(x.index > week["start"]) & (x.index <= week["end"])]
    hit = []
    for c in x:
        p, n = past[c].dropna().to_numpy(float), new[c].dropna().to_numpy(float)
        if len(p) >= MIN_PAST and len(n) and alerts(p, n).any():
            hit.append(c)
    use = [c for c in x if past[c].notna().mean() > 0.5 and past[c].max() > past[c].min()]
    plain = False
    if use and len(new):
        mean, sd = past[use].mean(), past[use].std()
        a, b = (((v[use] - mean) / sd).abs().max(axis=1).fillna(0).to_numpy() for v in (past, new))
        plain = lead(b > np.quantile(a, SHARE)) >= LEAD
    return {"alert": bool(hit), "channels": hit, "plain": bool(plain), "past_days": round(len(past) / 144, 1), "samples": len(new)}


class Loaded:
    """A station in memory, as ``rank`` reads a store."""

    def __init__(self, x: pd.DataFrame, known: list) -> None:
        self.x, self.channels, self.meta = x, list(x), {"known_events": known, "units": {}}

    def load(self, c: str, end: pd.Timestamp | None = None) -> tuple[str, pd.Series]:
        s = self.x[c].dropna()
        return "numeric", s if end is None else s.loc[:end]


def report(x: pd.DataFrame, end: pd.Timestamp, reports: pd.Series) -> list[tuple[str, float]] | str:
    """The report's ranking of the 24 hours up to ``end``; earlier reports are known events."""
    known = [(str(t - DAY), str(t + DAY)) for t in reports if t + DAY < end - DAY]
    try:
        return [(r.channel, r.score) for r in rank(Loaded(x, known), end - DAY, end, compare=False).ranked]
    except PilotError as e:
        return str(e)


def pointed(ranked: list[tuple[str, float]] | str) -> str | None:
    """The part of the highest-ranked channel of the two parts; None unless both have one."""
    parts = [part(c) for c, _ in ranked] if isinstance(ranked, list) else []
    return next(p for p in parts if p != "other") if {"water", "heating"} <= set(parts) else None


def one(job: tuple) -> list[dict]:
    root, number, weeks, listed, reports = job
    x = station(root, number)
    weeks = weeks + ordinary_weeks(number, x.index[0], x.index[-1], listed)
    for i, w in enumerate(weeks):
        w.update(judge(x, w, reports))
        if w["kind"] == "fault" or (w["kind"] == "ordinary" and w["id"] % 3 == 0):  # ordinary days: every third, for time
            ranked = report(x, w["end"], reports)
            w["pointed"] = pointed(ranked)
            w["top"] = ranked[:3] if isinstance(ranked, list) else ranked
    return weeks


def like(x: pd.DataFrame, number: int, faults: list[dict], listed: pd.Series, reports: pd.Series) -> list[dict]:
    """Added after the test: ordinary weeks of one station with as long a history as each fault had, at the same time of year."""
    out = []
    for f in faults:
        gap, span = f["start"] - f["to"], f["to"] - f["from"]
        for year in range(x.index[0].year, x.index[-1].year + 1):
            for days in (-28, -14, 0, 14, 28):
                t = f["end"].replace(year=year, day=min(f["end"].day, 28)) + days * DAY - WEEK
                near = (listed > t - 14 * DAY) & (listed < t + WEEK + 14 * DAY)
                if t - gap - span < x.index[0] + 30 * DAY or t + WEEK > x.index[-1] or near.any():
                    continue
                r = judge(x, {"from": t - gap - span, "to": t - gap, "start": t, "end": t + WEEK}, reports)
                if r["samples"] > 500 and r["past_days"] > 0.7 * f["past_days"]:
                    out.append({"fault": f["id"], "station": number, "alert": r["alert"], "plain": r["plain"]})
    return out


def _like(job: tuple) -> list[dict]:
    root, number, faults, listed, reports = job
    return like(station(root, number), number, faults, listed, reports)


def matched(root: Path, rows: list[dict], processes: int = 4) -> dict:
    """Faults found against what the same faults' matched ordinary weeks give by chance (every station counts equally)."""
    listed, faults = tables(root)["disturbances"], [dict(r) for r in rows if r["kind"] == "fault"]
    numbers = sorted(int(f.stem.split("_")[1]) for f in (root / "operational_data").glob("substation_*.csv"))
    for f in faults:
        first = station(root, f["station"]).index[0]
        f["from"] = first if pd.isna(f["from"]) else max(first, f["from"])
    jobs = []
    for n in numbers:
        own = listed[listed.station == n]
        jobs.append((root, n, faults, own["Event start"], own["Event start"][own.type == "fault"]))
    with Pool(processes) as pool:
        weeks = pd.DataFrame([w for ws in pool.imap_unordered(_like, jobs) for w in ws])
    size = weeks.groupby("fault").size()
    chance = weeks.groupby(["fault", "station"])[["alert", "plain"]].mean().groupby("fault").mean()
    faults = [f for f in faults if size.get(f["id"], 0) >= 5]
    out: dict = {"faults": len(faults), "weeks": len(weeks)}
    for key in ("alert", "plain"):
        for f in faults:
            f["extra"] = f[key] - chance[key][f["id"]]
        out[key] = {"found": sum(f[key] for f in faults), "by chance": round(float(sum(chance[key][f["id"]] for f in faults)), 1),
                    "extra share": round(float(np.mean([f["extra"] for f in faults])), 3),
                    "ci": interval(faults, lambda rs: float(np.mean([r["extra"] for r in rs])))}
    return out


def interval(rows: list[dict], measure) -> list[float]:
    """95% CI of ``measure(rows)``, resampling stations."""
    by: dict[int, list[dict]] = {}
    for r in rows:
        by.setdefault(r["station"], []).append(r)
    groups, rng = list(by.values()), np.random.default_rng(SEED)
    values = [measure([r for g in rng.integers(0, len(groups), len(groups)) for r in groups[g]]) for _ in range(N_BOOT)]
    return [round(float(v), 3) for v in np.nanquantile(values, [0.025, 0.975])]


def share(rows: list[dict], kind: str, key: str = "alert") -> float:
    v = [r[key] for r in rows if r["kind"] == kind]
    return float(np.mean(v)) if v else float("nan")


def balanced(rows: list[dict]) -> float:
    """Mean of the shares of right answers for hot water and for heating."""
    v = [[r["pointed"] == p for r in rows if r["missed"] == p] for p in ("water", "heating")]
    return float(np.mean([np.mean(a) for a in v])) if all(v) else float("nan")


def summary(rows: list[dict]) -> dict:
    count = lambda kind, key: [int(sum(r[key] for r in rows if r["kind"] == kind)), sum(r["kind"] == kind for r in rows)]
    out: dict = {"stations": len({r["station"] for r in rows})}
    for key in ("alert", "plain"):
        got = {k: count(k, key) for k in ("fault", "picked", "ordinary")}
        gain = lambda rs, key=key: share(rs, "fault", key) - share(rs, "ordinary", key)
        (tp, n), (fp, _) = got["fault"], got["picked"]
        out[key] = {**got, "gain": round(gain(rows), 3), "ci": interval(rows, gain), "f0.5 on picked weeks": round(f_half(tp, fp, n - tp), 3)}
    a = out["alert"]
    out["A"] = {"above ordinary weeks": a["ci"][0] > 0, "quiet": share(rows, "ordinary") <= 0.05, "useful": share(rows, "fault") >= 0.25}
    asked = [r for r in rows if r["kind"] == "fault" and r["missed"] and r["pointed"]]
    out["report"] = {p: [sum(r["pointed"] == p for r in asked if r["missed"] == p), sum(r["missed"] == p for r in asked)] for p in ("water", "heating")}
    ci = interval(asked, balanced)
    out["report"].update({"balanced": round(balanced(asked), 3), "ci": ci})
    out["B"] = ci[0] > CHANCE
    for kind in ("fault", "ordinary"):
        top = [r["top"][0][1] for r in rows if r["kind"] == kind and isinstance(r.get("top"), list)]
        out["report"][f"{kind} days with an unusual channel"] = [int(sum(t >= FLAG for t in top)), len(top)]
    return out


def run(root: Path, processes: int = 4) -> tuple[dict, list[dict]]:
    t = tables(root)
    weeks = fault_weeks(t["faults"]) + picked_weeks(t["normal_events"])
    jobs = []
    for f in sorted((root / "operational_data").glob("substation_*.csv"), key=lambda f: -f.stat().st_size):
        n = int(f.stem.split("_")[1])
        listed = t["disturbances"][t["disturbances"].station == n]
        jobs.append((root, n, [w for w in weeks if w["station"] == n], listed["Event start"], listed["Event start"][listed.type == "fault"]))
    with Pool(processes) as pool:
        rows = [w for ws in pool.imap_unordered(one, jobs) for w in ws]
    rows.sort(key=lambda w: (w["kind"], w["station"], w["id"]))
    return summary(rows), rows


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-039: the shipped alert and report on heating stations.")
    p.add_argument("--root", type=Path, required=True, help="folder of one manufacturer")
    p.add_argument("--out", type=Path)
    p.add_argument("--matched", action="store_true", help="also compare with ordinary weeks of equally short history")
    a = p.parse_args(argv)
    result, rows = run(a.root)
    if a.matched:
        result["matched"] = matched(a.root, rows)
    print(json.dumps(result, indent=1))
    if a.out:
        a.out.write_text(json.dumps({"summary": result, "weeks": rows}, default=str, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
