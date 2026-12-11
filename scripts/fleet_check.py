"""
EXP-022: fleet view on ten invented satellites, and how often chance makes a satellite look unusual.

    python scripts/fleet_check.py [work_folder]

Takes about 5 minutes and about 1 GB of disk. Invented data only; see docs/EXPERIMENTS.md EXP-022.
"""

import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.chronoscope.pilot.config import load_config
from src.chronoscope.pilot.fleet import Satellite, fleet
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.sources import ingest
from src.chronoscope.pilot.store import Store

T0, AT = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-03-20 12:00")
N, DAYS, CH, HIT = 10, 90, 30, {0, 3, 7}


def build(root: Path) -> list[Path]:
    shutil.rmtree(root, ignore_errors=True)
    for i in range(N):
        f = root / f"SAT-{i:02d}"
        f.mkdir(parents=True)
        idx = pd.date_range(T0, periods=288 * DAYS, freq="5min")
        rng = np.random.default_rng(i)
        df = pd.DataFrame({f"ch{k:02d}": rng.normal(size=len(idx)).round(4) for k in range(CH)}, index=idx)
        df["mode"] = "NOMINAL"
        if i in HIT:
            df.loc[AT:AT + pd.Timedelta(minutes=20), "ch05"] += 8
            df.loc[AT:AT + pd.Timedelta(minutes=20), "mode"] = "SAFE"
        df.to_csv(f / "t.csv", index_label="time")
        (f / "sat.yaml").write_text(f"name: SAT-{i:02d}\nsource: {{type: csv, path: t.csv, time_column: time}}\n")
        ingest(load_config(f / "sat.yaml"), Store(f / "store", create=True))
    return [root / f"SAT-{i:02d}" / "store" for i in range(N)]


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "fleet_check")
    stores = build(root)
    rng = np.random.default_rng(0)
    checks = flags = any_flag = out = runs = 0
    tops = []
    for i in sorted(set(range(N)) - HIT):
        st = Store(stores[i])
        for _ in range(15):
            t = pd.Timestamp("2026-02-01") + pd.Timedelta(minutes=5 * int(rng.integers(0, 288 * 55)))
            r = rank(st, t, t + pd.Timedelta(hours=1))
            n = sum(x.flagged for x in r.ranked)
            checks, flags, any_flag, runs = checks + len(r.ranked), flags + n, any_flag + (n > 0), runs + 1
            out += Satellite("x", "x", t, r).stands_out
            tops.append(r.ranked[0].score)
    print(f"chance: {flags}/{checks} channel checks unusual ({flags / checks:.1%}); "
          f"{any_flag}/{runs} satellite-hours with one or more; {out}/{runs} stand out; top score max {max(tops):.2f}")
    for t in (AT, None):
        s = time.time()
        f = fleet(stores, t)
        print(f"{f.summary()} ({time.time() - s:.1f} s) stood out: {[x.name for x in f.flagged]}")
        for h in f.hints():
            print("  hint:", h)


if __name__ == "__main__":
    main()
