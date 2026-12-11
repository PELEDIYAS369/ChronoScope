"""
SatNOGS CubeSat telemetry -> resets vs real geomagnetic storms (DEC-015).

The ESA Anomalies Dataset has anonymised timelines (EXP-008), so it cannot be
joined with space weather. SatNOGS DB holds telemetry frames received by a
worldwide network of amateur ground stations, with REAL timestamps, for
hundreds of CubeSats. This module turns those frames into a housekeeping time
series and asks one honest question per satellite:

    Does this satellite reset more often during geomagnetic storms than in
    quiet times, once we account for how much of each we actually observed?

Pipeline:
1. ``fetch_frames``      -- page through the SatNOGS DB telemetry API (needs a
                            free API key from db.satnogs.org -> Settings).
2. ``decode_frames``     -- decode with the community ``satnogs-decoders``
                            Kaitai structs (e.g. decoder "grbalpha"); frames
                            heard by several stations are de-duplicated.
3. ``detect_resets``     -- a reset is a drop in an uptime counter or a rise in
                            a reset counter between two consecutive frames.
4. ``storm_reset_rates`` -- each reset is placed in the gap between the two
                            frames that bracket it and tagged with the MAX Kp in
                            that gap. Exposure (hours observed) is counted the
                            same way, so rates are comparable. A rate ratio with
                            an exact 95 % interval says whether storms matter.

HONEST LIMITS
- Coverage is irregular (amateur stations); long gaps are excluded (max_gap).
- A reset attributed to a storm gap may still be caused by something else
  (software bug, power budget, eclipse season). The rate ratio is evidence
  across many events, not proof for any single one.
- Kp is a planetary index; radiation dose in LEO also depends on orbit and the
  South Atlantic Anomaly, which this first version does not model.

CLI:
    python -m src.chronoscope.spacecraft.satnogs fetch  --norad 47959 --start 2021-04-01 --end 2026-12-01 --out grbalpha.jsonl
    python -m src.chronoscope.spacecraft.satnogs decode --frames grbalpha.jsonl --decoder grbalpha --out grbalpha.parquet
    python -m src.chronoscope.spacecraft.satnogs analyze --hk grbalpha.parquet --kp E:\\chronoscope_corpus\\labels\\geomagnetic\\kp_ap.parquet [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

import numpy as np
import pandas as pd

API_BASE = "https://db.satnogs.org/api/telemetry/"
STORM_KP = 5.0  # Kp 5o and above; 5- (4.667), which NOAA already calls G1, counts as quiet


# --------------------------------------------------------------------------- #
# 1. Fetch
# --------------------------------------------------------------------------- #


def fetch_frames(norad: int, start: str, end: str, *, token: str | None = None,
                 session=None, max_pages: int | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> Iterator[dict]:
    """Yield raw telemetry rows from SatNOGS DB (paged, rate-limit aware)."""
    import requests

    sess = session or requests.Session()
    headers = {"Accept": "application/json"}
    token = token or os.environ.get("SATNOGS_DB_TOKEN")
    if token:
        headers["Authorization"] = f"Token {token}"
    url = API_BASE
    params = {"satellite": norad, "start": start, "end": end, "format": "json"}
    pages = 0
    while url:
        resp = sess.get(url, params=params, headers=headers, timeout=60)
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", 30))
            sleep(wait)
            continue
        if resp.status_code in (401, 403):
            raise PermissionError("SatNOGS DB refused the request: set SATNOGS_DB_TOKEN to your "
                                  "free API key (db.satnogs.org -> Settings / API Key).")
        resp.raise_for_status()
        payload = resp.json()
        rows = payload["results"] if isinstance(payload, dict) else payload
        yield from rows
        url = payload.get("next") if isinstance(payload, dict) else None
        params = None  # the next link already carries the query
        pages += 1
        if max_pages is not None and pages >= max_pages:
            break


# --------------------------------------------------------------------------- #
# 2. Decode
# --------------------------------------------------------------------------- #


def _default_decoder(name: str) -> Callable[[bytes], dict]:
    from satnogsdecoders import decoder as sd

    cls = getattr(sd, name[:1].upper() + name[1:].lower(), None) or getattr(sd, name, None)
    if cls is None:
        raise KeyError(f"satnogs-decoders has no decoder named {name!r}")

    def decode(raw: bytes) -> dict:
        return sd.get_fields(cls.from_bytes(raw))

    return decode


def decode_frames(rows: Iterable[dict], decoder: str | Callable[[bytes], dict]) -> pd.DataFrame:
    """
    Decode frames into a numeric housekeeping DataFrame (UTC DatetimeIndex).

    The same frame heard by several stations is kept once, at its earliest
    timestamp. Frames the decoder rejects (other packet types, corruption)
    are skipped and counted in ``df.attrs['frames_failed']``.
    """
    decode = _default_decoder(decoder) if isinstance(decoder, str) else decoder
    seen: dict[str, pd.Timestamp] = {}
    records: dict[str, dict] = {}
    failed = 0
    total = 0
    for row in rows:
        total += 1
        frame = str(row.get("frame") or "").strip()
        if not frame:
            failed += 1
            continue
        ts = pd.Timestamp(row["timestamp"])
        ts = ts.tz_convert("UTC") if ts.tzinfo else ts.tz_localize("UTC")
        if frame in seen:
            if ts < seen[frame]:
                seen[frame] = ts
            continue
        try:
            fields = decode(bytes.fromhex(frame))
        except Exception:
            failed += 1
            continue
        numeric = {k: float(v) for k, v in fields.items()
                   if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool)}
        if not numeric:
            failed += 1
            continue
        seen[frame] = ts
        records[frame] = numeric
    if not records:
        df = pd.DataFrame(index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    else:
        df = pd.DataFrame.from_records([records[f] for f in records],
                                       index=pd.DatetimeIndex([seen[f] for f in records], name="timestamp"))
        df = df.sort_index()
    df.attrs.update({"frames_total": total, "frames_unique_decoded": len(records), "frames_failed": failed})
    return df


# --------------------------------------------------------------------------- #
# 3. Resets
# --------------------------------------------------------------------------- #


def _auto_columns(df: pd.DataFrame) -> tuple[list[str], list[str]]:
    uptime = [c for c in df.columns if "uptime" in c.lower() and "total" not in c.lower()]
    resets = [c for c in df.columns if "reset" in c.lower() or "boot" in c.lower()]
    return uptime, resets


def detect_resets(df: pd.DataFrame, *, uptime_cols: list[str] | None = None,
                  reset_cols: list[str] | None = None) -> pd.DataFrame:
    """
    Resets between consecutive frames.

    Each counter is compared with its OWN previous reading (frames of other
    packet types, where it is missing, are skipped), so interleaved packet
    types (e.g. COM and OBC beacons) do not hide resets. A reset seen at frame
    i is placed in the gap between frames i-1 and i. A drop in any uptime
    column or a rise in any reset/boot counter counts; several signals at the
    same frame count as one reset. A change must be confirmed by the counter's
    next reading not falling back below the new value (filters single corrupted
    frames). Returns columns: t_prev, t, evidence.
    """
    auto_up, auto_rs = _auto_columns(df)
    uptime_cols = auto_up if uptime_cols is None else uptime_cols
    reset_cols = auto_rs if reset_cols is None else reset_cols
    if not uptime_cols and not reset_cols:
        raise ValueError("no uptime or reset counter columns found; pass them explicitly")
    times = df.index
    why: dict[int, list[str]] = {}
    for cols, is_reset in ((uptime_cols, lambda a, b: b < a), (reset_cols, lambda a, b: b > a)):
        for c in cols:
            pos = np.flatnonzero(df[c].notna().to_numpy())
            vals = df[c].to_numpy()[pos]
            for j in range(1, len(pos)):
                a, b = vals[j - 1], vals[j]
                # confirmed by the next reading of the same counter (a single corrupted
                # frame that jumps and comes back is not a reset)
                if j + 1 < len(pos) and vals[j + 1] < b:
                    continue
                if is_reset(a, b):
                    why.setdefault(int(pos[j]), []).append(f"{c} {a:g}->{b:g}")
    out = [{"t_prev": times[i - 1], "t": times[i], "evidence": "; ".join(why[i])}
           for i in sorted(why) if i > 0]
    return pd.DataFrame(out, columns=["t_prev", "t", "evidence"])


# --------------------------------------------------------------------------- #
# 4. Storm vs quiet
# --------------------------------------------------------------------------- #


def load_kp(path: str | Path) -> pd.Series:
    """Kp series (UTC index) from ChronoScope's labels/geomagnetic/kp_ap.parquet."""
    kp = pd.read_parquet(path, columns=["timestamp", "kp"])
    ts = pd.to_datetime(kp["timestamp"], utc=True)
    return pd.Series(kp["kp"].to_numpy(dtype=float), index=ts, name="kp").sort_index()


def max_kp_between(kp: pd.Series, t0: pd.Timestamp, t1: pd.Timestamp) -> float:
    """Max Kp over the blocks overlapping [t0, t1): the block running at t0 plus any starting before t1."""
    if kp.empty:
        return float("nan")
    pos = kp.index.searchsorted(t0, side="right") - 1
    if pos < 0:
        return float("nan")
    end = max(kp.index.searchsorted(t1, side="left"), pos + 1)
    window = kp.iloc[pos:end]
    return float(window.max()) if not window.empty else float("nan")


@dataclass
class StormResetResult:
    storm_kp: float
    max_gap_hours: float
    frames: int
    gaps_used: int
    gaps_skipped_long: int
    exposure_storm_h: float
    exposure_quiet_h: float
    resets_storm: int
    resets_quiet: int
    resets_skipped_long_gap: int
    rate_storm_per_day: float | None
    rate_quiet_per_day: float | None
    rate_ratio: float | None
    ratio_ci95: tuple[float, float] | None
    verdict: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ratio_ci95"] = list(self.ratio_ci95) if self.ratio_ci95 else None
        return d


def storm_reset_rates(df: pd.DataFrame, resets: pd.DataFrame, kp: pd.Series, *,
                      storm_kp: float = STORM_KP, max_gap: pd.Timedelta = pd.Timedelta(hours=12),
                      ) -> StormResetResult:
    """Reset rate in storm vs quiet gaps, exposure-weighted, with an exact CI."""
    times = df.index
    reset_gaps = set(zip(resets["t_prev"], resets["t"])) if len(resets) else set()
    exp = {"storm": 0.0, "quiet": 0.0}
    cnt = {"storm": 0, "quiet": 0}
    used = skipped = skipped_resets = 0
    for i in range(1, len(times)):
        t0, t1 = times[i - 1], times[i]
        gap = t1 - t0
        is_reset = (t0, t1) in reset_gaps
        if gap > max_gap:
            skipped += 1
            skipped_resets += int(is_reset)
            continue
        k = max_kp_between(kp, t0, t1)
        if np.isnan(k):
            skipped += 1
            skipped_resets += int(is_reset)
            continue
        bucket = "storm" if k >= storm_kp else "quiet"
        exp[bucket] += gap.total_seconds() / 3600
        cnt[bucket] += int(is_reset)
        used += 1

    def rate(b):
        return cnt[b] / (exp[b] / 24) if exp[b] > 0 else None

    rs, rq = rate("storm"), rate("quiet")
    ratio = ci = None
    if rs is not None and rq is not None and rq > 0:
        ratio = rs / rq
        ci = _rate_ratio_ci(cnt["storm"], exp["storm"], cnt["quiet"], exp["quiet"])
    verdict = _verdict(cnt, exp, ratio, ci)
    return StormResetResult(storm_kp, max_gap.total_seconds() / 3600, len(df), used, skipped,
                            round(exp["storm"], 2), round(exp["quiet"], 2), cnt["storm"], cnt["quiet"],
                            skipped_resets, rs, rq, ratio, ci, verdict)


def _rate_ratio_ci(c1: int, e1: float, c2: int, e2: float, level: float = 0.95) -> tuple[float, float]:
    """Exact CI for a Poisson rate ratio via the conditional binomial (Clopper-Pearson)."""
    from scipy.stats import beta

    n = c1 + c2
    a = (1 - level) / 2
    lo_p = beta.ppf(a, c1, n - c1 + 1) if c1 > 0 else 0.0
    hi_p = beta.ppf(1 - a, c1 + 1, n - c1) if c1 < n else 1.0
    scale = e2 / e1

    def to_ratio(p):
        if p >= 1:
            return float("inf")
        return float(p / (1 - p) * scale)

    return (to_ratio(lo_p), to_ratio(hi_p))


def _verdict(cnt, exp, ratio, ci) -> str:
    if exp["storm"] < 24 or cnt["storm"] + cnt["quiet"] < 5:
        return "Not enough data: need at least 24 h of observed storm time and 5 resets."
    if ratio is None or ci is None:
        return "No quiet-time resets to compare against."
    lo, hi = ci
    if lo > 1:
        return f"Resets are {ratio:.1f}x more frequent during storms (95% CI {lo:.1f}-{hi:.1f}): evidence of a space-weather effect."
    if hi < 1:
        return f"Resets are less frequent during storms ({ratio:.2f}x, 95% CI {lo:.2f}-{hi:.2f}): no sign storms cause them."
    return f"No clear difference (ratio {ratio:.2f}, 95% CI {lo:.2f}-{hi:.2f}): storms do not measurably change the reset rate."


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="SatNOGS CubeSat telemetry vs geomagnetic storms.")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="Download telemetry frames to JSONL.")
    f.add_argument("--norad", type=int, required=True)
    f.add_argument("--start", required=True)
    f.add_argument("--end", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--max-pages", type=int, default=None)
    d = sub.add_parser("decode", help="Decode JSONL frames to a Parquet housekeeping table.")
    d.add_argument("--frames", required=True)
    d.add_argument("--decoder", required=True, help="satnogs-decoders name, e.g. grbalpha")
    d.add_argument("--out", required=True)
    a = sub.add_parser("analyze", help="Resets in storm vs quiet time.")
    a.add_argument("--hk", required=True)
    a.add_argument("--kp", required=True, help="labels/geomagnetic/kp_ap.parquet from the corpus")
    a.add_argument("--storm-kp", type=float, default=STORM_KP)
    a.add_argument("--max-gap-hours", type=float, default=12.0)
    a.add_argument("--uptime-cols", default=None, help="Comma-separated, or 'none' (default: auto).")
    a.add_argument("--reset-cols", default=None, help="Comma-separated, or 'none' (default: auto).")
    a.add_argument("--start", default=None, help="Ignore frames before this UTC date (e.g. to skip commissioning).")
    a.add_argument("--end", default=None, help="Ignore frames at or after this UTC date.")
    a.add_argument("--json", default=None)
    args = p.parse_args(argv)

    if args.cmd == "fetch":
        n = 0
        with open(args.out, "w", encoding="utf-8") as fh:
            for row in fetch_frames(args.norad, args.start, args.end, max_pages=args.max_pages):
                fh.write(json.dumps(row) + "\n")
                n += 1
                if n % 5000 == 0:
                    print(f"  {n:,} frames")
        print(f"saved {n:,} frames -> {args.out}")
    elif args.cmd == "decode":
        with open(args.frames, encoding="utf-8") as fh:
            rows = (json.loads(line) for line in fh if line.strip())
            df = decode_frames(rows, args.decoder)
        df.to_parquet(args.out)
        print(f"frames {df.attrs['frames_total']:,}  unique decoded {df.attrs['frames_unique_decoded']:,}  "
              f"failed {df.attrs['frames_failed']:,}  columns {len(df.columns)}")
        if len(df):
            print(f"time range {df.index.min()} -> {df.index.max()}")
        print(f"saved -> {args.out}")
    else:
        df = pd.read_parquet(args.hk)
        if df.index.tz is None:
            df.index = df.index.tz_localize("UTC")
        if args.start:
            df = df[df.index >= pd.Timestamp(args.start, tz="UTC")]
        if args.end:
            df = df[df.index < pd.Timestamp(args.end, tz="UTC")]
        split = lambda s: None if not s else [] if s.lower() == "none" else [c.strip() for c in s.split(",")]  # noqa: E731
        auto_up, auto_rs = _auto_columns(df)
        up, rs = split(args.uptime_cols), split(args.reset_cols)
        up, rs = (auto_up if up is None else up), (auto_rs if rs is None else rs)
        # Only frames that carry a chosen counter can bracket a reset; other packet
        # types would squeeze it into a short, wrongly timed gap (wrong Kp).
        if up + rs:
            df = df.dropna(subset=up + rs, how="all")
        resets = detect_resets(df, uptime_cols=up, reset_cols=rs)
        kp = load_kp(args.kp)
        res = storm_reset_rates(df, resets, kp, storm_kp=args.storm_kp,
                                max_gap=pd.Timedelta(hours=args.max_gap_hours))
        print(f"frames {len(df):,}  resets detected {len(resets)}  Kp coverage {kp.index.min()} -> {kp.index.max()}")
        for k, v in res.to_dict().items():
            print(f"  {k:<26} {v}")
        if args.json:
            payload = {"result": res.to_dict(),
                       "resets": [{"t_prev": str(r.t_prev), "t": str(r.t), "evidence": r.evidence,
                                   "max_kp": max_kp_between(kp, r.t_prev, r.t)} for r in resets.itertuples()]}
            Path(args.json).write_text(json.dumps(payload, indent=2))
            print(f"saved -> {args.json}")


if __name__ == "__main__":
    main()
