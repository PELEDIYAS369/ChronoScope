# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Orbits joined to the storm corpus: the first step toward LEO drag (DEC-035).

A geomagnetic storm heats the upper atmosphere, the air gets denser at satellite heights, and LEO
satellites lose height faster (February 2022: 38 new Starlinks lost). To study that we need each
satellite's orbit over time next to the storm level at the same time. This module builds that table.

Orbits come as OMM element sets (the JSON/CSV that CelesTrak's GP API serves, and the same keys that
Space-Track's GP history uses), one row per satellite per epoch. From each element set it derives the
semi-major axis and perigee/apogee heights; from two consecutive element sets of one satellite it derives
how fast the orbit decayed in between.

Storm level is the corpus Kp label (labels/geomagnetic/kp_ap.parquet, GFZ, DEC-008) or any table with
the same columns (timestamp = START of the 3-hour interval, kp). Each Kp value is used only from the END
of its interval, when it is known in full (the same rule as DEC-036), so an element set is never joined
with storm activity measured after its epoch.

Outputs (under the corpus root):
    derived/orbit_epochs.parquet     one row per element set: orbit, drag terms, Kp context before epoch
    derived/orbit_intervals.parquet  one row per pair of consecutive element sets: decay rate, Kp in between

What this is not: CelesTrak serves only each satellite's newest element set. A real drag study needs
history: Space-Track's GP history (free account) or our own snapshots taken day after day (``snapshot``).

CLI:
    python -m src.chronoscope.corpus.orbits snapshot --root <corpus> --group starlink
    python -m src.chronoscope.corpus.orbits join --root <corpus> [--orbits file.json ...] [--kp kp.parquet]
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
import requests
import structlog

logger = structlog.get_logger(__name__)

GP_URL = "https://celestrak.org/NORAD/elements/gp.php"
SWPC_KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
USER_AGENT = "ChronoScope (orbit and storm join)"

MU_EARTH_KM3_S2 = 398600.4418       # WGS-84
EARTH_RADIUS_KM = 6378.137          # equatorial, WGS-84
KP_INTERVAL = pd.Timedelta(hours=3)
STORM_KP = 5.0                      # G1 and above; GFZ's 5- (4.667) is below this, as in EXP-011
LOOKBACK = pd.Timedelta(hours=24)   # Kp context before each epoch

SNAPSHOT_RELPATH = Path("orbits") / "gp"
EPOCHS_RELPATH = Path("derived") / "orbit_epochs.parquet"
INTERVALS_RELPATH = Path("derived") / "orbit_intervals.parquet"
KP_RELPATH = Path("labels") / "geomagnetic" / "kp_ap.parquet"

OMM_COLUMNS = {
    "NORAD_CAT_ID": "norad_id", "OBJECT_NAME": "name", "OBJECT_ID": "intl_designator", "EPOCH": "epoch",
    "MEAN_MOTION": "mean_motion_rev_day", "ECCENTRICITY": "eccentricity", "INCLINATION": "inclination_deg",
    "BSTAR": "bstar", "MEAN_MOTION_DOT": "mean_motion_dot", "MEAN_MOTION_DDOT": "mean_motion_ddot",
    "ELEMENT_SET_NO": "element_set_no", "REV_AT_EPOCH": "rev_at_epoch",
}


# --------------------------------------------------------------------------- #
# Element sets
# --------------------------------------------------------------------------- #

def read_omm(records: Iterable[dict] | pd.DataFrame) -> pd.DataFrame:
    """
    OMM records (CelesTrak GP JSON/CSV or Space-Track GP history) as a clean table, one row per
    (norad_id, epoch), sorted, with derived orbit size and heights.
    """
    df = records.copy() if isinstance(records, pd.DataFrame) else pd.DataFrame(list(records))
    missing = [k for k in ("NORAD_CAT_ID", "EPOCH", "MEAN_MOTION") if k not in df.columns]
    if missing:
        raise ValueError(f"not OMM element sets: missing {missing}")
    df = df[[c for c in OMM_COLUMNS if c in df.columns]].rename(columns=OMM_COLUMNS)
    for c in OMM_COLUMNS.values():
        if c not in df.columns:
            df[c] = np.nan if c not in ("name", "intl_designator") else ""
    df["norad_id"] = pd.to_numeric(df["norad_id"], errors="coerce").astype("Int64")
    df["epoch"] = pd.to_datetime(df["epoch"], utc=True, errors="coerce", format="ISO8601")
    for c in ("mean_motion_rev_day", "eccentricity", "inclination_deg", "bstar", "mean_motion_dot",
              "mean_motion_ddot", "element_set_no", "rev_at_epoch"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["norad_id", "epoch", "mean_motion_rev_day"])
    df = df[df["mean_motion_rev_day"] > 0]
    n_rad_s = df["mean_motion_rev_day"] * 2 * math.pi / 86400.0
    df["semi_major_axis_km"] = (MU_EARTH_KM3_S2 / n_rad_s ** 2) ** (1.0 / 3.0)
    ecc = df["eccentricity"].fillna(0.0)
    df["perigee_km"] = df["semi_major_axis_km"] * (1 - ecc) - EARTH_RADIUS_KM
    df["apogee_km"] = df["semi_major_axis_km"] * (1 + ecc) - EARTH_RADIUS_KM
    df["period_min"] = 1440.0 / df["mean_motion_rev_day"]
    df = df.sort_values(["norad_id", "epoch"]).drop_duplicates(["norad_id", "epoch"], keep="last")
    return df.reset_index(drop=True)


def fetch_gp(group: str | None = None, catnr: int | None = None, *, timeout: float = 120) -> pd.DataFrame:
    """Newest element sets from CelesTrak's GP API (one group, or one catalogue number)."""
    if (group is None) == (catnr is None):
        raise ValueError("give exactly one of group or catnr")
    params = {"FORMAT": "json", **({"GROUP": group} if group else {"CATNR": str(catnr)})}
    r = requests.get(GP_URL, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    try:
        records = r.json()
    except ValueError as e:  # CelesTrak answers "No GP data found" as plain text
        raise ValueError(f"CelesTrak returned no element sets for {params}: {r.text[:120]!r}") from e
    return read_omm(records)


def snapshot(root: str | Path, group: str, *, gp: pd.DataFrame | None = None) -> Path:
    """
    Save today's element sets for a group under <root>/orbits/gp/, so history builds up day by day.
    CelesTrak asks users not to download the same data more than once every two hours.
    """
    gp = fetch_gp(group=group) if gp is None else gp
    taken = datetime.now(timezone.utc)
    out = Path(root) / SNAPSHOT_RELPATH / f"group={group}" / f"{taken:%Y%m%dT%H%M%SZ}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    gp.assign(snapshot_utc=pd.Timestamp(taken)).to_parquet(out, index=False)
    logger.info("orbit_snapshot_saved", group=group, element_sets=len(gp), path=str(out))
    return out


def load_snapshots(root: str | Path) -> pd.DataFrame:
    """Every saved snapshot, de-duplicated to one row per (norad_id, epoch)."""
    files = sorted((Path(root) / SNAPSHOT_RELPATH).glob("group=*/*.parquet"))
    if not files:
        return pd.DataFrame()
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    return df.sort_values(["norad_id", "epoch"]).drop_duplicates(["norad_id", "epoch"], keep="last").reset_index(drop=True)


def load_omm_file(path: str | Path) -> pd.DataFrame:
    """An OMM JSON or CSV file (CelesTrak GP or Space-Track GP history)."""
    path = Path(path)
    if path.suffix.lower() == ".json":
        return read_omm(json.loads(path.read_text(encoding="utf-8")))
    return read_omm(pd.read_csv(path))


# --------------------------------------------------------------------------- #
# Kp
# --------------------------------------------------------------------------- #

def load_kp(path: str | Path) -> pd.DataFrame:
    """A Kp table (timestamp = start of the 3-hour interval, kp), sorted, as the corpus label stores it."""
    kp = pd.read_parquet(path, columns=["timestamp", "kp"])
    return _clean_kp(kp)


def fetch_swpc_kp(*, timeout: float = 60) -> pd.DataFrame:
    """NOAA SWPC's planetary Kp for the last week (time_tag = start of the 3-hour interval)."""
    r = requests.get(SWPC_KP_URL, timeout=timeout, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    rows = r.json()
    if rows and isinstance(rows[0], list):  # older form: a header row, then lists
        rows = [dict(zip(rows[0], x)) for x in rows[1:]]
    kp = pd.DataFrame(rows).rename(columns={"time_tag": "timestamp", "Kp": "kp"})
    return _clean_kp(kp[["timestamp", "kp"]])


def _clean_kp(kp: pd.DataFrame) -> pd.DataFrame:
    kp = kp.copy()
    kp["timestamp"] = pd.to_datetime(kp["timestamp"], utc=True)
    kp["kp"] = pd.to_numeric(kp["kp"], errors="coerce")
    kp = kp.dropna().sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    return kp.reset_index(drop=True)


def _ns(t) -> np.ndarray:
    """UTC times as int64 nanoseconds, for searchsorted."""
    return pd.to_datetime(pd.Series(t), utc=True).dt.tz_localize(None).to_numpy("datetime64[ns]").astype("int64")


def _kp_known_by(kp: pd.DataFrame, t: pd.Series, lookback: pd.Timedelta) -> pd.DataFrame:
    """For each time t: the Kp intervals that ENDED in (t - lookback, t]: max, mean, count, latest."""
    ends = _ns(kp["timestamp"] + KP_INTERVAL)
    values = kp["kp"].to_numpy()
    tv = _ns(t)
    hi = np.searchsorted(ends, tv, side="right")
    lo = np.searchsorted(ends, tv - lookback.value, side="right")
    out = {"kp_latest": [], "kp_max": [], "kp_mean": [], "kp_intervals": []}
    for a, b in zip(lo, hi):
        seg = values[a:b]
        out["kp_latest"].append(values[b - 1] if b > 0 else np.nan)
        out["kp_max"].append(seg.max() if len(seg) else np.nan)
        out["kp_mean"].append(seg.mean() if len(seg) else np.nan)
        out["kp_intervals"].append(len(seg))
    return pd.DataFrame(out, index=t.index)


def _kp_between(kp: pd.DataFrame, a: pd.Series, b: pd.Series) -> pd.DataFrame:
    """For each (a, b]: Kp intervals that ended in it, and the fraction of those at storm level."""
    ends = _ns(kp["timestamp"] + KP_INTERVAL)
    values = kp["kp"].to_numpy()
    lo = np.searchsorted(ends, _ns(a), side="right")
    hi = np.searchsorted(ends, _ns(b), side="right")
    out = {"kp_max": [], "kp_mean": [], "storm_fraction": [], "kp_intervals": []}
    for x, y in zip(lo, hi):
        seg = values[x:y]
        out["kp_max"].append(seg.max() if len(seg) else np.nan)
        out["kp_mean"].append(seg.mean() if len(seg) else np.nan)
        out["storm_fraction"].append(float((seg >= STORM_KP).mean()) if len(seg) else np.nan)
        out["kp_intervals"].append(len(seg))
    return pd.DataFrame(out, index=a.index)


# --------------------------------------------------------------------------- #
# The join
# --------------------------------------------------------------------------- #

def join_epochs(orbits: pd.DataFrame, kp: pd.DataFrame, *, lookback: pd.Timedelta = LOOKBACK) -> pd.DataFrame:
    """One row per element set with the Kp known at its epoch and over the day before."""
    ctx = _kp_known_by(kp, orbits["epoch"], lookback)
    out = pd.concat([orbits.reset_index(drop=True), ctx.reset_index(drop=True)], axis=1)
    out["storm_before_epoch"] = out["kp_max"] >= STORM_KP
    if len(kp):
        # Every 3-hour interval that ended in the look-back window is in the Kp table.
        first, last = kp["timestamp"].iloc[0], kp["timestamp"].iloc[-1]
        out["kp_covered"] = (out["epoch"] >= first + lookback) & (out["epoch"] < last + 2 * KP_INTERVAL)
    else:
        out["kp_covered"] = False
    return out


def join_intervals(orbits: pd.DataFrame, kp: pd.DataFrame, *, max_gap_days: float = 10.0) -> pd.DataFrame:
    """
    One row per pair of consecutive element sets of the same satellite: how fast the orbit shrank
    (km/day; negative = decaying) and the storm level in between. Pairs further apart than
    ``max_gap_days`` are left out (a long gap mixes too much).
    """
    o = orbits.sort_values(["norad_id", "epoch"]).reset_index(drop=True)
    nxt = o.groupby("norad_id").shift(-1)
    pair = o.assign(epoch_end=nxt["epoch"], sma_end_km=nxt["semi_major_axis_km"],
                    perigee_end_km=nxt["perigee_km"], bstar_end=nxt["bstar"]).dropna(subset=["epoch_end"])
    days = (pair["epoch_end"] - pair["epoch"]).dt.total_seconds() / 86400.0
    pair = pair.assign(days=days)
    pair = pair[(pair["days"] > 0) & (pair["days"] <= max_gap_days)].copy()
    pair["decay_km_per_day"] = (pair["sma_end_km"] - pair["semi_major_axis_km"]) / pair["days"]
    pair["mean_perigee_km"] = (pair["perigee_km"] + pair["perigee_end_km"]) / 2
    ctx = _kp_between(kp, pair["epoch"], pair["epoch_end"])
    cols = ["norad_id", "name", "epoch", "epoch_end", "days", "semi_major_axis_km", "sma_end_km",
            "mean_perigee_km", "decay_km_per_day", "bstar", "bstar_end"]
    return pd.concat([pair[cols], ctx], axis=1).reset_index(drop=True)


def build(root: str | Path, orbits: pd.DataFrame, kp: pd.DataFrame) -> dict:
    """Write both tables under <root>/derived/ and return a short summary."""
    root = Path(root)
    epochs = join_epochs(orbits, kp)
    intervals = join_intervals(orbits, kp)
    for rel, df in ((EPOCHS_RELPATH, epochs), (INTERVALS_RELPATH, intervals)):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(root / rel, index=False)
    return summarize(epochs, intervals)


def summarize(epochs: pd.DataFrame, intervals: pd.DataFrame) -> dict:
    covered = epochs[epochs["kp_covered"]]
    leo = covered[covered["perigee_km"] < 1000]
    out = {
        "element_sets": int(len(epochs)),
        "satellites": int(epochs["norad_id"].nunique()) if len(epochs) else 0,
        "epochs": [str(epochs["epoch"].min()), str(epochs["epoch"].max())] if len(epochs) else None,
        "with_kp_context": int(len(covered)),
        "leo_below_1000km": int(len(leo)),
        "storm_before_epoch": int(covered["storm_before_epoch"].sum()) if len(covered) else 0,
        "intervals": int(len(intervals)),
    }
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Join satellite orbits to the storm corpus (first step to LEO drag).")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot", help="Save today's CelesTrak element sets for a group.")
    s.add_argument("--root", required=True)
    s.add_argument("--group", required=True, help="CelesTrak group, e.g. starlink, oneweb, stations.")
    j = sub.add_parser("join", help="Join element sets with Kp and write derived/orbit_*.parquet.")
    j.add_argument("--root", required=True)
    j.add_argument("--orbits", nargs="*", default=[], help="OMM JSON/CSV files (default: saved snapshots).")
    j.add_argument("--kp", help="Kp parquet (default: the corpus label file).")
    j.add_argument("--swpc-kp", action="store_true", help="Use NOAA SWPC's last-week Kp instead (quick look).")
    args = p.parse_args(argv)
    if args.cmd == "snapshot":
        print(snapshot(args.root, args.group))
        return 0
    orbits = (pd.concat([load_omm_file(f) for f in args.orbits], ignore_index=True) if args.orbits
              else load_snapshots(args.root))
    if orbits.empty:
        print("No element sets: pass --orbits files or run 'snapshot' first.")
        return 1
    kp = fetch_swpc_kp() if args.swpc_kp else load_kp(args.kp or Path(args.root) / KP_RELPATH)
    print(json.dumps(build(args.root, read_omm_like(orbits), kp), indent=1))
    return 0


def read_omm_like(df: pd.DataFrame) -> pd.DataFrame:
    """Tables that were already cleaned by read_omm (snapshots) pass through; raw OMM is cleaned."""
    return df if "semi_major_axis_km" in df.columns else read_omm(df)


if __name__ == "__main__":
    raise SystemExit(main())
