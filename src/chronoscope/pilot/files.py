"""
CSV and Parquet -> ChronoScope's telemetry form: {channel: values indexed by naive-UTC time}.

wide: one column per channel.  long: one row per sample (time, channel, value).

A CSV file that grows (a logger appending lines) is read from where the last read stopped, once the part
read before is found unchanged; see ``read_csv_new``.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, utc

MISSING = ["", "nan", "NaN", "null", "NULL"]
_UNIX = {"unix_s": 1e9, "unix_ms": 1e6, "unix_us": 1e3, "unix_ns": 1.0}
_OFFSET = r"(?:[zZ]|[+-]\d{2}:?\d{2})$"
ISO = "iso"  # in a list of formats: 2026-03-01T12:00:00Z and the like
BLOCK = 1 << 22  # bytes hashed at a time
COMPRESSED = (".gz", ".bz2", ".xz", ".zip", ".zst")  # pandas reads these by their name, as one whole file


def parse_times(values: pd.Series, fmt: str | list[str] | None = None, timezone: str = "UTC") -> pd.DatetimeIndex:
    """Naive-UTC times; NaT where unreadable. Times without an offset are in ``timezone``. With several formats, each time
    gets the first that reads it."""
    if isinstance(fmt, list):
        out = parse_times(values, fmt[0], timezone)
        for f in fmt[1:]:
            if not (left := np.asarray(out.isna())).any():
                break
            out = out.to_series(index=range(len(out)))
            out[left] = parse_times(values[left], f, timezone)
            out = pd.DatetimeIndex(out)
        return out
    fmt = None if fmt == ISO else fmt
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


def after(epoch: str | None, times: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Times of a clock that was zero at ``epoch`` instead of 1970."""
    return times if epoch is None else times + (utc(epoch) - pd.Timestamp(0))


def _read(path: Path, src: dict, data: bytes | None = None) -> pd.DataFrame:
    if src["type"] == "parquet":
        df = pd.read_parquet(path)
        if src.get("time_column") not in df.columns and isinstance(df.index, pd.DatetimeIndex):
            df.index.name = src.get("time_column") or "time"
            src["time_column"] = df.index.name
            df = df.reset_index()
        return df
    sep = src.get("delimiter") or ("\t" if path.suffix.lower() == ".tsv" else ",")
    df = pd.read_csv(path if data is None else io.BytesIO(data), dtype=str, sep=sep,
                     skiprows=src.get("skip_rows", 0), encoding=src.get("encoding") or "utf-8-sig",
                     keep_default_na=False, na_values=src.get("missing", MISSING), skipinitialspace=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df


_COMMA_NUMBER = r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d*),\d+(?:[eE][+-]?\d+)?"


def decimal_points(values: pd.Series) -> pd.Series:
    """7,6 and 1.234,5 as 7.6 and 1234.5; everything else as it is."""
    text = values.astype("string")
    if not (hit := text.str.fullmatch(_COMMA_NUMBER).fillna(False).astype(bool)).any():
        return values
    return values.where(~hit, text.str.replace(".", "", regex=False).str.replace(",", ".", regex=False).astype(object))


def read_file(path: str | Path, cfg: PilotConfig,
              data: bytes | None = None) -> tuple[dict[str, pd.Series], int]:
    """
    All wanted channels of one file, and the number of rows dropped for an unreadable time.

    ``data``: the CSV file's bytes, when they were read already (``path`` then only names the file).
    """
    src, path = dict(cfg.source), Path(path)
    try:
        df = _read(path, src, data)
    except pd.errors.EmptyDataError:
        return {}, 0
    except UnicodeDecodeError as e:
        raise PilotError(f"{path} is not UTF-8. If it comes from Excel on Windows, set source.encoding: cp1252") from e
    except (pd.errors.ParserError, OSError) as e:
        raise PilotError(f"cannot read {path}: {e}") from e
    tcol = src.get("time_column")
    need = [tcol] + ([src["channel_column"], src["value_column"]] if src["layout"] == "long" else [])
    for c in need:
        if c not in df.columns:
            raise PilotError(f"{path.name} has no column {c!r}; its columns are: {', '.join(map(str, df.columns[:30]))}")
    if df.empty:
        return {}, 0
    times = after(src.get("epoch"), parse_times(df[tcol], src.get("time_format"), src.get("timezone", "UTC")))
    good = ~times.isna()
    if good.mean() < 0.5:
        raise PilotError(f"{path.name}: most times are unreadable, e.g. {df[tcol].iloc[int(np.argmin(good))]!r}. "
                         "Set source.time_format (for example \"%d/%m/%Y %H:%M:%S\").")
    df, times = df[good], times[good]
    if src.get("decimal") == ",":
        for c in ([src["value_column"]] if src["layout"] == "long" else [c for c in df.columns if c != tcol]):
            df[c] = decimal_points(df[c])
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


def read_csv_new(path: str | Path, cfg: PilotConfig,
                 tail: dict | None) -> tuple[dict[str, pd.Series], int, dict | None, bool]:
    """
    The samples a CSV file holds beyond those an earlier read took, for a file that a logger keeps appending to.

    ``tail`` is what the earlier read returned for this file: where its header ends, how far it read (up to a
    line break), a SHA-256 of those bytes and the reading settings. When the file still starts with exactly
    those bytes and the settings are the same, only the lines after them are read. Otherwise (the file was
    rewritten, cut short or edited anywhere; the mapping file changed how to read it or which channels to
    keep; the new lines cannot be read on their own) the whole file is read, as for a new file. A compressed
    file (``COMPRESSED``, for example .csv.gz) is always read whole.

    A last line without a line break may still be being written: it is read again next time (a sample read
    again replaces itself), and left out until then if its time cannot be read.

    Returns the samples, the rows dropped for an unreadable time, the ``tail`` for the next read (None when
    the file's header is not complete yet) and whether only new lines were read.
    """
    path, settings = Path(path), _settings(cfg)
    if path.suffix.lower() in COMPRESSED:  # its bytes are not lines: read it whole, by name, every time it changes
        batch, bad = read_file(path, cfg)
        return batch, bad, None, False
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if tail and tail.get("settings") == settings and 0 < tail["offset"] <= size and tail["head"] <= tail["offset"]:
            h, left = hashlib.sha256(), tail["offset"]
            while left and (block := f.read(min(BLOCK, left))):
                h.update(block)
                left -= len(block)
            if not left and h.hexdigest() == tail["sha256"]:
                rest = f.read(size - tail["offset"])
                f.seek(0)
                head = f.read(tail["head"])
                try:
                    batch, bad, cut = _read_lines(path, cfg, head, rest)
                except PilotError:
                    pass  # for example a block of unreadable times: then the whole file decides
                else:
                    h.update(rest[:cut])
                    return batch, bad, {**tail, "offset": tail["offset"] + cut, "sha256": h.hexdigest()}, True
        f.seek(0)
        data = f.read(size)
    skip = cfg.source.get("skip_rows") or 0
    head = _header_end(data, skip) if isinstance(skip, int) else None
    if head is None:
        batch, bad = read_file(path, cfg, data)
        return batch, bad, None, False
    batch, bad, cut = _read_lines(path, cfg, data[:head], data[head:])
    offset = head + cut
    return batch, bad, {"head": head, "offset": offset, "sha256": hashlib.sha256(memoryview(data)[:offset]).hexdigest(),
                        "settings": settings}, False


def _read_lines(path: Path, cfg: PilotConfig, head: bytes, rest: bytes) -> tuple[dict[str, pd.Series], int, int]:
    """The complete lines of ``rest`` read under the header ``head``, plus an unfinished last line whose time
    can be read; with the rows dropped and the length of the complete lines."""
    cut = rest.rfind(b"\n") + 1
    batch, bad = read_file(path, cfg, head + rest[:cut])
    if cut < len(rest):
        try:
            more, unreadable = read_file(path, cfg, head + rest[cut:])
        except PilotError:
            more, unreadable = {}, 1
        if not unreadable:
            batch = {**batch, **{c: pd.concat([batch[c], s]) if c in batch else s for c, s in more.items()}}
    return batch, bad, cut


def _header_end(data: bytes, skip: int) -> int | None:
    """Where the lines after the skipped rows and the header start; None if the header is not complete."""
    head = 0
    for _ in range(skip + 1):
        i = data.find(b"\n", head)
        if i < 0:
            return None
        head = i + 1
    return head


def _settings(cfg: PilotConfig) -> str:
    """What decides how a file is read and which channels are kept."""
    keep = {k: v for k, v in cfg.source.items() if k != "path"}
    text = json.dumps([keep, cfg.include, cfg.exclude], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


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
