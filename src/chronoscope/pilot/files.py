"""
CSV and Parquet -> ChronoScope's telemetry form: {channel: values indexed by naive-UTC time}.

wide: one column per channel.  long: one row per sample (time, channel, value).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError

MISSING = ["", "nan", "NaN", "null", "NULL"]
_UNIX = {"unix_s": 1e9, "unix_ms": 1e6, "unix_us": 1e3, "unix_ns": 1.0}
_OFFSET = r"(?:[zZ]|[+-]\d{2}:?\d{2})$"


def parse_times(values: pd.Series, fmt: str | None = None, timezone: str = "UTC") -> pd.DatetimeIndex:
    """Naive-UTC times; NaT where unreadable. Times without an offset are in ``timezone``."""
    if isinstance(values.dtype, pd.DatetimeTZDtype):
        return pd.DatetimeIndex(values).tz_convert("UTC").tz_localize(None).as_unit("ns")
    if fmt in _UNIX:
        v = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float) * _UNIX[fmt]
        ok = np.isfinite(v) & (np.abs(v) < 9e18)
        # whole microseconds: a float second count is no more precise than that
        ns = np.where(ok, np.round(np.where(ok, v, 0) / 1e3) * 1e3, 0).astype("int64")
        return pd.DatetimeIndex(pd.Series(pd.to_datetime(ns)).where(ok))
    if pd.api.types.is_numeric_dtype(values) and fmt is None:
        raise PilotError("the time column holds numbers: set source.time_format to unix_s, unix_ms, unix_us or unix_ns")
    if pd.api.types.is_datetime64_dtype(values):
        t, offset = values.reset_index(drop=True), pd.Series(False, index=range(len(values)))
    else:
        text = values.astype("string").str.strip().reset_index(drop=True)
        seen = text.dropna()
        if fmt is None and len(seen) and pd.to_numeric(seen, errors="coerce").notna().all():
            raise PilotError("the time column holds numbers: set source.time_format to unix_s, unix_ms, unix_us or "
                             "unix_ns (or a pattern such as %Y%m%d%H%M%S)")
        if fmt:
            t = pd.to_datetime(text, format=fmt, errors="coerce", utc=True)
            offset = pd.Series("%z" in fmt, index=text.index)
        else:
            t = pd.to_datetime(text, format="ISO8601", errors="coerce", utc=True)
            offset = text.str.contains(_OFFSET, regex=True, na=False).astype(bool)
        t = t.dt.tz_localize(None)
    t = pd.Series(t).astype("datetime64[ns]")
    if timezone.upper() != "UTC":
        try:
            local = t.dt.tz_localize(timezone, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC").dt.tz_localize(None)
        except Exception as e:
            raise PilotError(f"unknown time zone {timezone!r}") from e
        t = t.where(offset, local)
    return pd.DatetimeIndex(t)


def _read(path: Path, src: dict) -> pd.DataFrame:
    if src["type"] == "parquet":
        df = pd.read_parquet(path)
        if src.get("time_column") not in df.columns and isinstance(df.index, pd.DatetimeIndex):
            df.index.name = src.get("time_column") or "time"
            src["time_column"] = df.index.name
            df = df.reset_index()
        return df
    sep = src.get("delimiter") or ("\t" if path.suffix.lower() == ".tsv" else ",")
    df = pd.read_csv(path, dtype=str, sep=sep, skiprows=src.get("skip_rows", 0), encoding="utf-8-sig",
                     keep_default_na=False, na_values=src.get("missing", MISSING), skipinitialspace=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def read_file(path: str | Path, cfg: PilotConfig) -> tuple[dict[str, pd.Series], int]:
    """All wanted channels of one file, and the number of rows dropped for an unreadable time."""
    src, path = dict(cfg.source), Path(path)
    try:
        df = _read(path, src)
    except pd.errors.EmptyDataError:
        return {}, 0
    except (pd.errors.ParserError, UnicodeDecodeError, OSError) as e:
        raise PilotError(f"cannot read {path}: {e}") from e
    tcol = src.get("time_column")
    need = [tcol] + ([src["channel_column"], src["value_column"]] if src["layout"] == "long" else [])
    for c in need:
        if c not in df.columns:
            raise PilotError(f"{path.name} has no column {c!r}; its columns are: {', '.join(map(str, df.columns[:30]))}")
    if df.empty:
        return {}, 0
    times = parse_times(df[tcol], src.get("time_format"), src.get("timezone", "UTC"))
    good = ~times.isna()
    if good.mean() < 0.5:
        raise PilotError(f"{path.name}: most times are unreadable, e.g. {df[tcol].iloc[int(np.argmin(good))]!r}. "
                         "Set source.time_format (for example \"%d/%m/%Y %H:%M:%S\").")
    df, times = df[good], times[good]
    out = {}
    if src["layout"] == "wide":
        for c in df.columns:
            if c != tcol and cfg.wants(str(c)):
                s = pd.Series(df[c].to_numpy(), index=times).dropna()
                if len(s):
                    out[str(c)] = s
    else:
        val = df[src["value_column"]]
        for c, idx in df.groupby(src["channel_column"], sort=False).indices.items():
            if cfg.wants(str(c)):
                s = pd.Series(val.to_numpy()[idx], index=times[idx]).dropna()
                if len(s):
                    out[str(c)] = s
    return out, int((~good).sum())


def source_files(cfg: PilotConfig) -> list[Path]:
    """The file, every file of the folder, or every match of the pattern."""
    p = cfg.path(cfg.source["path"])
    if p.is_dir():
        if cfg.source["type"] == "ccsds":  # packet files often have no extension
            return sorted(f for f in p.iterdir() if f.is_file() and not f.name.startswith("."))
        ext = {"csv": (".csv", ".tsv", ".txt"), "parquet": (".parquet", ".pq")}[cfg.source["type"]]
        return sorted(f for f in p.iterdir() if f.suffix.lower() in ext)
    if p.exists():
        return [p]
    return sorted(p.parent.glob(p.name)) if p.parent.is_dir() else []
