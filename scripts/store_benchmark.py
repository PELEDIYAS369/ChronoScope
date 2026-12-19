"""
How long one `pilot watch` round takes once a store holds a long history (EXP-029).

Builds a store of invented telemetry (CHANNELS channels, one sample every STEP seconds, for DAYS days), marks
one anomaly a week before the end and lets live mode write its report, then times ROUNDS rounds that each
bring one new minute of data in a new CSV file: import, alerts, late-data checks, everything a round does.

With --one-file the whole history is instead one CSV file that live mode reads first, and each round appends
its minute to that file, as a logger that keeps writing to one file does.

    python scripts/store_benchmark.py --channels 20 --step 10 --days 365
    python scripts/store_benchmark.py --channels 20 --step 10 --days 365 --folder bench_store --keep
    python scripts/store_benchmark.py --channels 20 --step 10 --days 30 --one-file
    python scripts/store_benchmark.py --channels 1000 --step 60 --days 30

Only the times depend on the computer; run the same command before and after a change.
"""

from __future__ import annotations

import argparse
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.chronoscope.pilot import watch as w  # noqa: E402
from src.chronoscope.pilot.config import load_config  # noqa: E402
from src.chronoscope.pilot.store import Store  # noqa: E402


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--channels", type=int, default=20)
    p.add_argument("--step", type=int, default=10, help="seconds between samples")
    p.add_argument("--days", type=float, default=365)
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--folder", type=Path, help="where to build it (default: a temporary folder)")
    p.add_argument("--keep", action="store_true", help="keep the folder afterwards")
    p.add_argument("--one-file", action="store_true", help="history and new minutes in one growing CSV file")
    a = p.parse_args(argv)
    root = a.folder or Path(tempfile.mkdtemp(prefix="chronoscope_bench_"))
    shutil.rmtree(root, ignore_errors=True)
    (root / "incoming").mkdir(parents=True)
    names = [f"ch{i:03d}" for i in range(a.channels)]
    rng = np.random.default_rng(1)
    try:
        n = int(a.days * 86400 // a.step)
        idx = pd.date_range("2026-01-01", periods=n, freq=f"{a.step}s")
        t = time.perf_counter()
        st = Store(root / "store", create=True)
        log = root / "incoming" / "log.csv"
        if a.one_file:  # the first round reads it
            pd.DataFrame({"time": idx, **{c: rng.normal(size=n).round(3) for c in names}}).to_csv(log, index=False)
        else:
            st.append({c: pd.Series(rng.normal(size=n).round(3), index=idx) for c in names})
            # live mode reads new CSV files from a folder; the first one only starts it off
            pd.DataFrame({"time": [idx[-1]], **{c: [0.0] for c in names}}).to_csv(root / "incoming" / "0000.csv",
                                                                                  index=False)
        build = time.perf_counter() - t
        (root / "sat.yaml").write_text("name: Bench\nsource: {type: csv, path: incoming, time_column: time}\n")
        cfg = load_config(root / "sat.yaml")
        quiet = []
        w.mark(st, idx[-1] - pd.Timedelta(days=7))
        t = time.perf_counter()
        w.cycle(cfg, st, root / "reports", log=quiet.append)
        first = time.perf_counter() - t
        if not any("report written" in x for x in quiet):
            raise SystemExit("no report was written: " + " | ".join(quiet[-3:]))

        times, last = [], idx[-1]
        for r in range(1, a.rounds + 1):
            new = pd.date_range(last + pd.Timedelta(seconds=a.step), periods=max(1, 60 // a.step), freq=f"{a.step}s")
            last = new[-1]
            minute = pd.DataFrame({"time": new, **{c: rng.normal(size=len(new)).round(3) for c in names}})
            if a.one_file:
                minute.to_csv(log, mode="a", header=False, index=False)
            else:
                minute.to_csv(root / "incoming" / f"{r:04d}.csv", index=False)
            t = time.perf_counter()
            w.cycle(cfg, st, root / "reports", log=quiet.append)
            times.append(time.perf_counter() - t)
        print(f"store: {a.channels} channels x {n:,} samples ({a.days:g} days at {a.step} s)"
              + (f", one growing CSV file of {log.stat().st_size / 1e6:,.0f} MB" if a.one_file else ""))
        print(f"{'write the CSV file:' if a.one_file else 'build the store:':33s}{build:7.1f} s")
        print(f"first round (writes the report): {first:7.1f} s")
        print(f"one round with a new minute:     {statistics.median(times):7.2f} s (median of {a.rounds}; "
              f"min {min(times):.2f}, max {max(times):.2f})")
    finally:
        if not a.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
