"""
EXP-048: two real satellites followed live (GOES-18 and GOES-19, scripts/goes_feed.py).

    python -m src.chronoscope.spacecraft.goes_live delay --feed DIR --store STORE --json d.json    # after a live run
    python -m src.chronoscope.spacecraft.goes_live flares --feed DIR --since T --until T --json f.json   # run once
"""

from __future__ import annotations

import argparse
import json
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.short_faults import plant_score

SEED = 48
MINUTES = (2, 5, 10, 30)
MAIN = 10
LEVEL = 3.29
LEAST, CHANCE = 8, 0.01  # flares; largest probability of doing as well by chance
FAST = ("_xray_", "_euv_", "_mag_")  # channels with a sample every minute
PART = "_xray_"
SETTLED = pd.Timedelta(minutes=10)


def feed(folder: Path) -> dict[str, pd.Series]:
    """The channels of feed.csv; of a corrected sample the last value counts."""
    df = pd.read_csv(folder / "feed.csv").drop_duplicates(["time_utc", "channel"], keep="last")
    df["time_utc"] = pd.to_datetime(df["time_utc"]).dt.tz_localize(None)
    return {c: g.set_index("time_utc")["value"].sort_index() for c, g in df.groupby("channel")}


def seconds(t: pd.Series) -> dict:
    return {"samples": len(t), "median": float(t.median()), "95%": float(t.quantile(0.95)), "longest": float(t.max())} if len(t) else {"samples": 0}


def delay(folder: Path, store) -> dict:
    """How old a sample is when it arrives, and whether the store holds every one of them."""
    a = pd.read_csv(folder / "arrivals.csv")
    for c in ("time_utc", "arrived_utc"):
        a[c] = pd.to_datetime(a[c]).dt.tz_localize(None)
    a = a.drop_duplicates(["time_utc", "channel"])
    age = (a["arrived_utc"] - a["time_utc"]).dt.total_seconds()
    fast = a["channel"].str.contains("|".join(FAST))
    until, missing, wrong, n = a["arrived_utc"].max() - SETTLED, 0, 0, 0
    for c, s in feed(folder).items():
        have = store.load(c)[1] if c in store.channels else pd.Series(dtype=float, index=pd.DatetimeIndex([]))
        s = s.loc[:until]
        have = have.reindex(s.index)
        n, missing = n + len(s), missing + int(have.isna().sum())
        wrong += int((have.notna() & ~np.isclose(have, s, rtol=1e-9, atol=0)).sum())
    return {"every minute": seconds(age[fast]), "every 5 minutes": seconds(age[~fast]), "samples checked": n, "missing": missing, "different": wrong}


def score(s: pd.Series, start: pd.Timestamp, minutes: int) -> tuple[float, float]:
    """(the score of ``pilot rank`` for a short event, z-score) from the samples up to ``minutes`` after the start."""
    i, j = s.index.searchsorted(start), s.index.searchsorted(start + pd.Timedelta(minutes=minutes), "right")
    if j <= i or i < 2:
        return 0.0, 0.0
    v = s.to_numpy(float)[:j]
    return plant_score(v, i, j), float(np.abs(v[i:] - v[:i].mean()).max() / max(v[:i].std(), 1e-30))


def look(data: dict[str, pd.Series], start: pd.Timestamp, rng: np.random.Generator) -> dict:
    names, out = list(data), {}
    tie = rng.permutation(len(names))
    for m in MINUTES:
        s = np.array([score(data[c], start, m) for c in names])
        top = {k: [names[i] for i in np.lexsort((tie, -s[:, q]))[:3]] for q, k in enumerate(("ours", "z"))}
        out[str(m)] = {"highest": float(s[:, 0].max()), **{k: {"top3": t, "in3": any(PART in c for c in t)} for k, t in top.items()}}
    return out


def flares(folder: Path, since: pd.Timestamp, until: pd.Timestamp, ordinary: int = 100) -> dict:
    data, rng = feed(folder), np.random.default_rng(SEED)
    known = sorted({pd.Timestamp(r["begin_time"]).tz_localize(None): r["max_class"] for r in json.loads((folder / "flares.json").read_text())
                    if r.get("begin_time")}.items())
    rows = [{"start": str(t), "class": c, **look(data, t, rng)} for t, c in known if since <= t < until]
    calm = []
    while len(calm) < ordinary:
        t = since + pd.Timedelta(minutes=int(rng.integers(0, max(1, (until - since) // pd.Timedelta(minutes=1) - 30))))
        if all(abs(t - f) > pd.Timedelta(minutes=40) for f, _ in known):
            calm.append(max(look(data, t, rng)[str(m)]["highest"] for m in (2, 5, 10)) >= LEVEL)
    n, inside = len(data), sum(PART in c for c in data)
    hit = 1 - comb(n - inside, 3) / comb(n, 3)
    right = {k: {str(m): sum(r[str(m)][k]["in3"] for r in rows) for m in MINUTES} for k in ("ours", "z")}
    a, z = right["ours"][str(MAIN)], right["z"][str(MAIN)]
    chance = float(sum(comb(len(rows), k) * hit**k * (1 - hit) ** (len(rows) - k) for k in range(a, len(rows) + 1)))
    if len(rows) < LEAST:
        verdict = "TOO FEW FLARES"
    else:
        verdict = "PASS" if 2 * a >= len(rows) and chance < CHANCE and a > z else "FAIL"
    return {"flares": len(rows), "channels": n, "right": right, "chance": chance, "ordinary moments": len(calm),
            "early answers at ordinary moments": int(sum(calm)), "verdict": verdict, "rows": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-048: GOES followed live.")
    p.add_argument("part", choices=["delay", "flares"])
    p.add_argument("--feed", required=True, type=Path)
    p.add_argument("--store", type=Path)
    p.add_argument("--since", type=pd.Timestamp)
    p.add_argument("--until", type=pd.Timestamp)
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    if a.part == "delay":
        from src.chronoscope.pilot.store import Store

        out = delay(a.feed, Store(a.store))
    else:
        out = flares(a.feed, a.since, a.until)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
