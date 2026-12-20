# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Rank every window of the older ISS Live recording with the pilot kit, and count the channels each window flags
(EXP-030). Nothing in the recording is labelled, so this measures how often the ranking calls something unusual
on real station telemetry, and which windows stand out most; it does not measure accuracy.

    python scripts/iss_feed.py archive --out examples/pilot/iss_archive/2025-08.csv.gz
    chronoscope pilot ingest --store /tmp/iss_store --config examples/pilot/iss_archive.yaml
    python scripts/iss_archive_scan.py --store /tmp/iss_store --out iss_scan.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.chronoscope.pilot.config import PilotError  # noqa: E402
from src.chronoscope.pilot.ranking import rank  # noqa: E402
from src.chronoscope.pilot.store import Store  # noqa: E402


def scan(store: Store, start: pd.Timestamp, end: pd.Timestamp, step: pd.Timedelta) -> list[dict]:
    rows, t = [], start
    while t < end:
        try:
            r = rank(store, t.isoformat(), (t + step).isoformat())
        except PilotError as e:  # for example no data in the window
            rows.append({"start": t.isoformat(), "skipped": str(e)})
        else:
            rows.append({"start": t.isoformat(), "ranked": len(r.ranked), "flagged": sum(x.flagged for x in r.ranked),
                         "top": [[x.channel, round(x.score, 2)] for x in r.ranked[:3]]})
        t += step
    return rows


def summary(rows: list[dict]) -> str:
    done = [r for r in rows if "flagged" in r]
    if not done:
        return f"no window could be ranked ({len(rows)} tried)"
    flagged = sorted(r["flagged"] for r in done)
    some = [r for r in done if r["flagged"]]
    tops = Counter(r["top"][0][0] for r in some)
    lines = [
        f"{len(done)} windows ranked, {len(rows) - len(done)} skipped (no data)",
        f"windows with at least one channel flagged: {len(some)} ({len(some) / len(done):.0%})",
        f"channels flagged per window: median {flagged[len(flagged) // 2]}, 90th percentile "
        f"{flagged[int(len(flagged) * 0.9)]}, most {flagged[-1]}",
        "top channel of the flagged windows, most often: " + ", ".join(f"{c} {n}" for c, n in tops.most_common(5)),
        "windows with the highest top score:",
    ]
    for r in sorted(done, key=lambda r: -r["top"][0][1])[:8]:
        lines.append(f"  {r['start']}  {r['flagged']:>3} flagged  " + ", ".join(f"{c} {s}" for c, s in r["top"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--store", required=True, type=Path, help="pilot store made from examples/pilot/iss_archive.yaml")
    p.add_argument("--start", default="2025-08-10T10:00:00Z",
                   help="first window (the ranking needs about 4 days of history before it)")
    p.add_argument("--end", default="2025-08-17T15:30:00Z")
    p.add_argument("--minutes", type=float, default=30.0, help="window length")
    p.add_argument("--out", type=Path, help="every window's result, as JSON")
    a = p.parse_args(argv)
    rows = scan(Store(a.store), pd.Timestamp(a.start), pd.Timestamp(a.end), pd.Timedelta(minutes=a.minutes))
    if a.out:
        a.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(summary(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
