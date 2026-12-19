# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
EXP-027: do PCMCI's weak reverse edges (Kp "driving" the solar wind, EXP-006) go away when Kp is joined
from the end of its 3-hour interval instead of the start?

Run by .github/workflows/causal-experiments.yml (the sandbox cannot reach the NASA SDB mirrors or GFZ):

  1. NOAA's daily 1-minute magnetometer files (m1m) for July 2016 to January 2026, through the corpus writer
  2. GFZ Kp for the same span
  3. the hourly feature matrix twice: Kp joined from the interval start (as EXP-005/006) and from the end
  4. PCMCI on [bz_min, bt_max, kp], tau_max 6, alpha 0.01, raw (no effect-size floor) and with the
     0.1 floor, each without and with a 27-day trailing detrend

Each result is printed as a GitHub annotation.

    python scripts/kp_timing_experiment.py --cache .cache/ncei --root /tmp/exp027
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

START = datetime(2016, 7, 27, tzinfo=timezone.utc)
END = datetime(2026, 2, 1, tzinfo=timezone.utc)
VARIABLES = ["bz_min", "bt_max", "kp"]


def note(title: str, payload) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str, separators=(",", ":"))
    text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    # GitHub cuts a title at an unescaped comma or colon (EXP-027's first run lost half of each title)
    title = title.replace("%", "%25").replace(",", "%2C").replace(":", "%3A")
    print(f"::notice title={title}::{text[:4000]}", flush=True)


def build_corpus(root: Path, cache: Path, start: datetime, end: datetime) -> dict:
    from src.chronoscope.corpus.storage import write_partitioned_parquet
    from src.chronoscope.domain.constants import SPACECRAFT_DSCOVR
    from src.chronoscope.ingestion.ncei_dscovr import NCEIDscovrIngester, _months, download_range

    t0 = time.time()
    got = download_range(start, end, cache, products=("m1m",), workers=8)
    print(f"downloaded {got['files']} files ({len(got['failed'])} failed) in {time.time() - t0:.0f} s", flush=True)
    ing = NCEIDscovrIngester(("m1m",), cache_dir=cache)
    written = seen = 0
    for y, m in _months(start, end):
        a = max(start, datetime(y, m, 1, tzinfo=timezone.utc))
        b = min(end, datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc))
        packets = list(ing.fetch_packets(SPACECRAFT_DSCOVR, a, b))
        rep = write_partitioned_parquet(packets, root).get("mag")
        if rep is not None:
            written += rep.rows_written
            seen += rep.rows_seen
        print(f"{y}-{m:02d}: {len(packets)} minutes", flush=True)
    return {"files": got["files"], "failed": len(got["failed"]), "days_per_year": got["days_per_year"]["m1m"],
            "minutes_seen": seen, "minutes_written": written, "seconds": round(time.time() - t0)}


def run_configs(root: Path) -> list[dict]:
    import numpy as np
    import pandas as pd

    from src.chronoscope.causal.discovery import run_pcmci, trailing_detrend
    from src.chronoscope.causal.evaluation import score_against_known_physics
    from src.chronoscope.corpus.training import build_hourly_features

    results = []
    for stamp in ("start", "end"):
        path = build_hourly_features(root, out_relpath=f"derived/hourly_kp_{stamp}.parquet", kp_stamp=stamp)
        df = pd.read_parquet(path).sort_values("timestamp").reset_index(drop=True)
        data = df[VARIABLES].astype(float).to_numpy()
        corr = float(df["bz_min"].corr(df["kp"]))
        for detrend_days in (0, 27):
            x = trailing_detrend(data, detrend_days * 24) if detrend_days else data
            t0 = time.time()
            raw = run_pcmci(x, VARIABLES, tau_max=6, pc_alpha=0.01, min_strength=0.0)
            card = score_against_known_physics(raw)
            floored = run_pcmci(x, VARIABLES, tau_max=6, pc_alpha=0.01, min_strength=0.1)

            def edges(graph, src, dst):
                return [[e.lag, round(e.strength, 3)] for e in graph.edges() if e.source == src and e.target == dst]

            reverse = [e for e in card.violations]
            results.append({
                "kp_stamp": stamp, "detrend_days": detrend_days, "rows": len(df),
                "hours_with_field": int(np.isfinite(data[:, 0]).sum()), "corr_bz_min_kp": round(corr, 3),
                "bz_min_to_kp": edges(raw, "bz_min", "kp"), "bt_max_to_kp": edges(raw, "bt_max", "kp"),
                "reverse_edges": [[e.source, e.target, e.lag, round(e.strength, 3)] for e in reverse],
                "reverse_count": len(reverse),
                "reverse_max_abs": round(max((abs(e.strength) for e in reverse), default=0.0), 3),
                "raw_passed": card.passed,
                "floored_passed": score_against_known_physics(floored).passed,
                "floored_edges": [[e.source, e.target, e.lag, round(e.strength, 3)] for e in floored.edges()
                                  if e.source != e.target],
                "seconds": round(time.time() - t0),
            })
            note(f"PCMCI, Kp joined from interval {stamp}, detrend {detrend_days} d", results[-1])
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", default=".cache/ncei", type=Path)
    ap.add_argument("--root", default="/tmp/exp027", type=Path)
    ap.add_argument("--start", default=START.date().isoformat())
    ap.add_argument("--end", default=END.date().isoformat(), help="exclusive")
    a = ap.parse_args(argv)
    start = datetime.fromisoformat(a.start).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(a.end).replace(tzinfo=timezone.utc)

    from src.chronoscope.labels.geomagnetic import fetch_kp_ap, write_kp_labels
    from src.chronoscope.labels.icme import write_icme_labels

    corpus = build_corpus(a.root, a.cache, start, end)
    note("NOAA m1m files through the corpus writer", corpus)
    kp = fetch_kp_ap(datetime(start.year, start.month, 1, tzinfo=timezone.utc), end)
    write_kp_labels(kp, a.root)
    write_icme_labels([], a.root)  # not used by these variables; the matrix builder wants the view
    note("GFZ Kp", {"intervals": len(kp), "first": kp[0]["timestamp"], "last": kp[-1]["timestamp"]})
    results = run_configs(a.root)
    summary = {f"{r['kp_stamp']}/detrend{r['detrend_days']}": [r["reverse_count"], r["reverse_max_abs"],
                                                               r["raw_passed"]] for r in results}
    note("Summary [reverse edges, largest |r|, raw scorecard passed]", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
