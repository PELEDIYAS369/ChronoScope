# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
EXP-026: NOAA's daily DSCOVR files on the NASA SDB mirrors, read with ChronoScope's own reader.

Run by .github/workflows/space-weather.yml, because the development sandbox cannot reach the mirrors or GFZ.
Each finding is printed as a GitHub annotation, so it can be read on the check run without signing in.

  coverage   days with an f1m (plasma) and an m1m (field) file, per year, July 2016 to now
  sample     two days a month through the corpus writer and the hourly feature matrix:
             rows kept and dropped per year by each gate, and a physics check against GFZ Kp
             before and after 2019-06-27 (the end of CDAWeb's plasma), which should look alike
  fields     one f1m day a year: per plasma variable, fill, NOAA's published valid range, and how many
             minutes that range blanks as written and in ChronoScope's reader

    python scripts/space_weather_check.py coverage
    python scripts/space_weather_check.py sample --cache .cache/ncei --work /tmp/exp026
    python scripts/space_weather_check.py fields --cache .cache/ncei 2017-06-15 2022-06-15
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.chronoscope.domain.constants import SPACECRAFT_DSCOVR  # noqa: E402
from src.chronoscope.domain.exceptions import DataSourceUnavailableError  # noqa: E402
from src.chronoscope.ingestion.ncei_dscovr import NCEIDscovrIngester, newest_per_day  # noqa: E402

FIRST_MONTH = (2016, 7)
PLASMA_END = datetime(2019, 6, 27, tzinfo=timezone.utc)  # DSCOVR_H1_FC's last day (DEC-006)


def note(title: str, payload) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str, separators=(",", ":"))
    text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::notice title={title}::{text[:4000]}", flush=True)


def months_until(today: date) -> list[tuple[int, int]]:
    y, m, out = *FIRST_MONTH, []
    while (y, m) <= (today.year, today.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def listing(ing: NCEIDscovrIngester, today: date) -> dict[tuple[int, int], dict]:
    """Per month: the newest file of each day, per product (or the error)."""
    out = {}
    for y, m in months_until(today):
        try:
            best = newest_per_day(ing.month_files(y, m))
            out[(y, m)] = {p: sorted((f for (q, _d), f in best.items() if q == p), key=lambda f: f.day)
                           for p in ("f1m", "m1m")}
        except DataSourceUnavailableError as e:
            out[(y, m)] = {"error": str(e)[:200]}
        print(f"{y}-{m:02d}: " + (out[(y, m)].get("error") or
                                  f"f1m {len(out[(y, m)]['f1m'])} m1m {len(out[(y, m)]['m1m'])}"), flush=True)
    return out


def coverage(_args) -> int:
    today = datetime.now(timezone.utc).date()
    ing = NCEIDscovrIngester(("f1m", "m1m"), timeout_seconds=60)
    months = listing(ing, today)
    per_year: dict[int, dict] = defaultdict(lambda: {"f1m": 0, "m1m": 0, "months_listed": 0})
    gaps, errors, days_f, days_m = {}, {}, [], []
    for (y, m), v in months.items():
        if "error" in v:
            errors[f"{y}-{m:02d}"] = v["error"]
            continue
        per_year[y]["months_listed"] += 1
        for p in ("f1m", "m1m"):
            per_year[y][p] += len(v[p])
        days_f += [f.day for f in v["f1m"]]
        days_m += [f.day for f in v["m1m"]]
        length = (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days
        if len(v["f1m"]) < length or len(v["m1m"]) < length:
            gaps[f"{y}-{m:02d}"] = [len(v["f1m"]), len(v["m1m"]), length]
    note("Days with files per year (f1m plasma and m1m field)", dict(sorted(per_year.items())))
    note("First and last day with files", {"f1m": [min(days_f, default=None), max(days_f, default=None)],
                                           "m1m": [min(days_m, default=None), max(days_m, default=None)],
                                           "f1m_days": len(days_f), "m1m_days": len(days_m)})
    note("Months not complete [f1m days / m1m days / days in month]", gaps)
    if errors:
        note("Months no mirror answered", errors)
    gzipped = sum(f.url.endswith(".gz") for v in months.values() if "error" not in v for f in v["f1m"] + v["m1m"])
    note("Files that are gzipped", gzipped)
    return 0


def _sample_days(months: dict, per_month: int) -> list[date]:
    """Up to ``per_month`` days a month with both files, spread over the month (1st, 15th, ...)."""
    out = []
    for v in months.values():
        if "error" in v:
            continue
        both = sorted({f.day for f in v["f1m"]} & {f.day for f in v["m1m"]})
        if not both:
            continue
        step = max(1, len(both) // per_month)
        out += both[::step][:per_month]
    return out


def sample(args) -> int:
    import numpy as np
    import pandas as pd

    from src.chronoscope.corpus.storage import write_partitioned_parquet
    from src.chronoscope.corpus.training import build_hourly_features
    from src.chronoscope.labels.geomagnetic import fetch_kp_ap, write_kp_labels
    from src.chronoscope.labels.icme import write_icme_labels

    today = datetime.now(timezone.utc).date()
    cache = Path(args.cache)
    ing = NCEIDscovrIngester(("f1m", "m1m"), timeout_seconds=90, cache_dir=cache)
    months = listing(ing, today)
    days = _sample_days(months, args.per_month)
    files = [f for v in months.values() if "error" not in v for f in v["f1m"] + v["m1m"] if f.day in set(days)]
    print(f"sample: {len(days)} days, {len(files)} files", flush=True)

    failed = []

    def fetch(f):
        try:
            ing.download(f)
        except DataSourceUnavailableError as e:
            failed.append((f.url, str(e)[:120]))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(fetch, files))
    if failed:
        note("Downloads that failed", {"count": len(failed), "first": failed[:3]})

    # NOAA's own flags, read straight from the files (the reader drops flagged field minutes before the writer)
    from src.chronoscope.ingestion.ncei_dscovr import read_netcdf

    flags: dict[tuple[str, int], dict] = defaultdict(lambda: defaultdict(int))
    for f in files:
        try:
            v = read_netcdf(ing.download(f))
        except Exception:  # noqa: BLE001
            continue
        q = v.get("overall_quality")
        fill = v.get("fill_flag")
        g = flags[(f.product, f.day.year)]
        g["minutes"] += len(v["time"].data)
        if q is not None:
            for value, count in zip(*np.unique(np.asarray(q.data).ravel(), return_counts=True)):
                g[f"quality_{int(value)}"] += int(count)
        if fill is not None:
            g["fill_flag_1"] += int((np.asarray(fill.data).ravel() == 1).sum())
    for product in ("f1m", "m1m"):
        rows = {}
        for (prod, year), g in sorted(flags.items()):
            if prod != product or not g["minutes"]:
                continue
            rows[year] = {"minutes": g["minutes"], **{k: round(100 * c / g["minutes"], 2) for k, c in g.items()
                                                       if k != "minutes"}}
        note(f"NOAA flags on sample days in percent of minutes: {product}", rows)

    work = Path(args.work or tempfile.mkdtemp(prefix="exp026-"))
    gates: dict[tuple[int, str], dict] = defaultdict(lambda: defaultdict(int))
    for d in days:
        start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        try:
            packets = list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, start + timedelta(days=1)))
        except Exception as e:  # noqa: BLE001 - one unreadable day must not end the check
            gates[(d.year, "unreadable_days")]["days"] += 1
            print(f"{d}: unreadable: {e!r}", flush=True)
            continue
        for inst, rep in write_partitioned_parquet(packets, work).items():
            g = gates[(d.year, inst)]
            g["days"] += 1
            for k in ("rows_seen", "rows_written", "rows_dropped_fill", "rows_dropped_dqf",
                      "rows_dropped_implausible", "rows_dropped_other"):
                g[k] += getattr(rep, k)

    table = {}
    for (year, inst), g in sorted(gates.items()):
        seen = g.get("rows_seen", 0)
        table.setdefault(inst, {})[year] = {
            "days": g["days"], "seen": seen,
            "kept_pct": round(100 * g.get("rows_written", 0) / seen, 1) if seen else None,
            "fill_pct": round(100 * g.get("rows_dropped_fill", 0) / seen, 1) if seen else None,
            "quality_pct": round(100 * g.get("rows_dropped_dqf", 0) / seen, 1) if seen else None,
            "implausible_pct": round(100 * g.get("rows_dropped_implausible", 0) / seen, 2) if seen else None,
        }
    for inst, rows in table.items():
        note(f"Sample days through the corpus writer: {inst}", rows)

    # Physics check on the product's own hourly matrix (Kp from GFZ; no ICME catalogue needed here)
    first = min(days)
    kp_rows = fetch_kp_ap(datetime(first.year, first.month, 1, tzinfo=timezone.utc),
                          datetime(today.year, today.month, today.day, tzinfo=timezone.utc))
    write_kp_labels(kp_rows, work)
    write_icme_labels([], work)
    hourly = pd.read_parquet(build_hourly_features(work))
    hourly["timestamp"] = pd.to_datetime(hourly["timestamp"], utc=True)
    hourly = hourly[(hourly["mag_n"] >= 30)]
    hourly["ey_mv_m"] = hourly["sw_speed_mean"] * np.clip(-hourly["bz_mean"], 0, None) * 1e-3
    out = {}
    for name, part in (("before_2019-06-27", hourly[hourly["timestamp"] < PLASMA_END]),
                       ("after_2019-06-27", hourly[hourly["timestamp"] >= PLASMA_END])):
        both = part.dropna(subset=["kp", "bz_min"])
        ey = part.dropna(subset=["kp", "ey_mv_m"])
        out[name] = {
            "hours_with_field": int(len(both)),
            "hours_with_plasma": int(part["plasma_n"].gt(0).sum()),
            "corr_bz_min_kp": round(float(both["bz_min"].corr(both["kp"])), 3) if len(both) > 30 else None,
            "corr_ey_kp": round(float(ey["ey_mv_m"].corr(ey["kp"])), 3) if len(ey) > 30 else None,
            "median_speed_km_s": round(float(part["sw_speed_mean"].median()), 1) if part["plasma_n"].gt(0).any()
            else None,
            "median_density_cc": round(float(part["density_mean"].median()), 2) if part["plasma_n"].gt(0).any()
            else None,
        }
    note("Physics check on sample days: hourly field and plasma against GFZ Kp", out)
    return 0


def fields(args) -> int:
    """Per plasma variable on a few days: how many minutes are fill, out of range, or left after masking."""
    import numpy as np

    from src.chronoscope.ingestion.ncei_dscovr import masked, plasma_rows, read_netcdf

    ing = NCEIDscovrIngester(("f1m",), timeout_seconds=90, cache_dir=Path(args.cache))
    keys = ("proton_density", "proton_speed", "proton_temperature", "proton_vx_gse", "proton_vy_gse",
            "proton_vz_gse", "overall_quality")
    for text in args.days:
        d = date.fromisoformat(text)
        start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        files = ing.files_for("f1m", start, start + timedelta(days=1))
        if not files:
            note(f"f1m fields {d}", "no file")
            continue
        v = read_netcdf(ing.download(files[0]))
        out = {"file": files[0].url.rsplit("/", 1)[-1], "variables": len(v)}
        for k in keys:
            if k not in v:
                out[k] = "absent"
                continue
            raw = np.asarray(v[k].data, dtype="float64").ravel()
            fill = v[k].attrs.get("missing_value", v[k].attrs.get("_FillValue"))
            as_written = masked(v[k], len(raw))
            in_reader = masked(v[k], len(raw), signed=k.startswith("proton_v"))
            out[k] = {"fill": int((raw == fill).sum()) if fill is not None else None,
                      "nan_range_as_written": int(np.isnan(as_written).sum()),
                      "nan_in_reader": int(np.isnan(in_reader).sum()), "n": int(len(raw)),
                      "min": float(np.nanmin(raw)) if len(raw) else None,
                      "max": float(np.nanmax(raw)) if len(raw) else None,
                      "valid": [v[k].attrs.get("valid_min"), v[k].attrs.get("valid_max")]}
        rows = plasma_rows(v)
        out["rows_with_any_nan"] = sum(any(isinstance(x, float) and x != x for x in r.values()) for r in rows)
        note(f"f1m fields {d}", out)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("coverage")
    s = sub.add_parser("sample")
    s.add_argument("--cache", default=".cache/ncei")
    s.add_argument("--work", default=None)
    s.add_argument("--per-month", type=int, default=2)
    f = sub.add_parser("fields")
    f.add_argument("--cache", default=".cache/ncei")
    f.add_argument("days", nargs="+", help="YYYY-MM-DD")
    a = ap.parse_args(argv)
    return {"coverage": coverage, "sample": sample, "fields": fields}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
