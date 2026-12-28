"""
CSV, Parquet and Excel files -> ChronoScope's telemetry form: {channel: values indexed by naive-UTC time}.

wide: one column per channel.  long: one row per sample (time, channel, value).

A CSV file that grows (a logger appending lines) is read from where the last read stopped, once the part
read before is found unchanged; see ``csv_parts``. A large CSV file is read a block of lines at a time, so
that the memory it takes does not grow with the file.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, utc

MISSING = ["", "nan", "NaN", "null", "NULL"]
_UNIX = {"unix_s": 1e9, "unix_ms": 1e6, "unix_us": 1e3, "unix_ns": 1.0}
_OFFSET = r"(?:[zZ]|[+-]\d{2}:?\d{2})$"
ISO = "iso"  # in a list of formats: 2026-03-01T12:00:00Z and the like
BLOCK = 1 << 22  # bytes hashed at a time
PART = 1 << 25  # bytes of a CSV file turned into samples at a time: 32 MB of text take about 0.5 GB of memory meanwhile
COMPRESSED = (".gz", ".bz2", ".xz", ".zip", ".zst")  # pandas reads these by their name, as one whole file
ENDINGS = {"csv": (".csv", ".tsv", ".txt"), "parquet": (".parquet", ".pq"), "excel": (".xlsx", ".xlsm", ".xlsb", ".xls", ".ods")}
EARLIEST, LATEST = pd.Timestamp("1900-01-01"), pd.Timestamp("2190-01-01")  # further apart, two times cannot be subtracted
BROKEN, FEW = 0.01, 3  # share of the lines of a CSV file, or this many, that may be broken and are left out
TITLES = 50  # the line with the column names of a sheet is looked for in this many lines


class NoColumn(PilotError):
    """The file has not the columns that the mapping file names: perhaps another kind of file in the same folder."""


class Part(NamedTuple):
    """Some samples of a CSV file: see ``csv_parts``."""
    batch: dict[str, pd.Series]
    bad: int  # rows dropped for an unreadable time
    tail: dict | None  # where the next read may go on once these samples are stored
    only_new: bool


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


def _cell(x) -> str:
    """A cell of a spreadsheet as text."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, float) and x.is_integer() and abs(x) < 1e15:
        return str(int(x))
    if isinstance(x, (dt.datetime, dt.date, dt.time)):
        return x.isoformat(*([" "] if isinstance(x, dt.datetime) else []))
    return str(x).strip()


def _column(cells: list) -> pd.Series | list:
    """The cells of a column: numbers or dates if they are all of that kind, else texts."""
    kinds = {type(x) for x in cells if x != ""}
    if kinds and kinds <= {int, float}:
        v = np.array([np.nan if x == "" else x for x in cells], dtype=float)
        return v.astype("int64") if (np.abs(v) < 1e15).all() and (v == np.round(v)).all() else v
    if kinds and kinds <= {dt.datetime, dt.date}:  # Excel keeps days as a fraction, so its seconds are a little off
        return pd.to_datetime(pd.Series([None if x == "" else x for x in cells], dtype=object)).dt.round("ms").astype("datetime64[ns]")
    return pd.Series([None if x == "" else _cell(x) for x in cells], dtype=object)


def read_workbook(path: str | Path) -> tuple[pd.DataFrame, list[str], list[str]]:
    """
    The table of an Excel or LibreOffice file: (table, sheets it is from, sheets left out).

    That is the largest sheet, from its line with the column names on, and below it the rows of every other sheet with
    the same column names: a month a sheet, or a table longer than the million rows that a sheet holds.
    """
    import python_calamine

    try:
        book = python_calamine.CalamineWorkbook.from_path(str(path))
        sheets = {n: book.get_sheet_by_name(n) for n, m in zip(book.sheet_names, book.sheets_metadata)
                  if m.typ == python_calamine.SheetTypeEnum.WorkSheet}
        size = {n: s.height * s.width for n, s in sheets.items()}
        if not any(size.values()):
            raise PilotError(f"{Path(path).name} is empty")
        main = max(size, key=size.get)
        head = [[_cell(x) for x in row] for row, _ in zip(sheets[main].iter_rows(), range(TITLES))]
        full = max(sum(map(bool, h)) for h in head)
        first = next(i for i, h in enumerate(head) if sum(map(bool, h)) >= 0.9 * full)
        names, used, columns = head[first], [], None
        for n, sheet in sheets.items():
            if not size[n]:
                continue
            rows, found = sheet.iter_rows(), False
            for row, _ in zip(rows, range(TITLES)):
                if found := [_cell(x) for x in row] == names:
                    break
            if not found:
                continue
            used.append(n)
            columns = columns or [[] for _ in names]
            for row in rows:
                if any(x != "" for x in row):
                    for c, x in zip(columns, row):
                        c.append(x)
    except (python_calamine.CalamineError, OSError) as e:
        raise PilotError(f"cannot read {path}: {e}") from e
    table = {}
    for i, n in enumerate(names):
        n = n or f"Unnamed: {i}"
        table[n if n not in table else f"{n}.{i}"] = _column(columns[i])
        columns[i] = None
    return pd.DataFrame(table), used, [n for n in sheets if n not in used and size[n]]


def _read(path: Path, src: dict, data: bytes | None = None) -> pd.DataFrame:
    if src["type"] == "excel":
        return read_workbook(path)[0]
    if src["type"] == "parquet":
        df = pd.read_parquet(path)
        if src.get("time_column") not in df.columns and isinstance(df.index, pd.DatetimeIndex):
            df.index.name = src.get("time_column") or "time"
            src["time_column"] = df.index.name
            df = df.reset_index()
        return df
    sep = src.get("delimiter") or ("\t" if path.suffix.lower() == ".tsv" else ",")
    encoding = src.get("encoding") or "utf-8-sig"

    def parse(what) -> pd.DataFrame:
        return pd.read_csv(what, dtype=str, sep=sep, skiprows=src.get("skip_rows", 0), encoding=encoding,
                           keep_default_na=False, na_values=src.get("missing", MISSING), skipinitialspace=True)

    dropped = 0
    try:
        df = parse(path if data is None else io.BytesIO(data))
    except (pd.errors.ParserError, UnicodeDecodeError):
        if path.suffix.lower() in COMPRESSED:
            raise
        kept = _without_broken(path.read_bytes() if data is None else data, src.get("skip_rows") or 0, sep, encoding)
        if kept is None:
            raise
        rest, dropped = kept
        df = parse(io.BytesIO(rest))
    df.columns = [str(c).strip() for c in df.columns]
    df.attrs["dropped"] = dropped
    return df


def _without_broken(data: bytes, skip, sep: str, encoding: str) -> tuple[bytes, int] | None:
    """
    A CSV file that cannot be read without its broken lines, and how many those were: more cells than the header, a quote that is
    never closed, bytes that are no text. One such line, from a logger that was switched off while writing, must not make
    the whole file unreadable. None if they are more than BROKEN of the lines: then the settings or the file are wrong.
    """
    head = _header_end(data, skip) if isinstance(skip, int) and len(sep) == 1 else None
    if head is None:
        return None
    try:
        names = [r for r in csv.reader(io.StringIO(data[:head].decode(encoding), newline=""), delimiter=sep) if r]
    except UnicodeDecodeError:
        return None
    lines, good = data[head:].splitlines(keepends=True), []
    for line in lines:
        try:
            text = line.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text.count('"') % 2 == 0 and len(next(csv.reader([text], delimiter=sep), [])) <= len(names[-1]):
            good.append(line)
    broken = len(lines) - len(good)
    if not broken or broken > max(BROKEN * len(lines), FEW) or 2 * broken > len(lines):
        return None
    return data[:head] + b"".join(good), broken


_COMMA_NUMBER = r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d*),\d+(?:[eE][+-]?\d+)?"


def decimal_points(values: pd.Series) -> pd.Series:
    """7,6 and 1.234,5 as 7.6 and 1234.5; everything else as it is."""
    text = values.astype("string")
    if not (hit := text.str.fullmatch(_COMMA_NUMBER).fillna(False).astype(bool)).any():
        return values
    return values.where(~hit, text.str.replace(".", "", regex=False).str.replace(",", ".", regex=False).astype(object))


def read_file(path: str | Path, cfg: PilotConfig, data: bytes | None = None,
              part: str = "") -> tuple[dict[str, pd.Series], int]:
    """
    All wanted channels of one file, and the number of rows dropped for an unreadable time.

    ``data``: the CSV file's bytes, when they were read already (``path`` then only names the file).
    ``part``: these are some lines of a longer file, so whether most of its times can be read is not said here. In the "first"
    ones at least one must be readable, or the format is wrong; "later" ones may be a stretch of broken lines.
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
    broken = df.attrs.pop("dropped", 0)
    tcol = src.get("time_column")
    need = [tcol] + ([src["channel_column"], src["value_column"]] if src["layout"] == "long" else [])
    for c in need:
        if c not in df.columns:
            raise NoColumn(f"{path.name} has no column {c!r}; its columns are: {', '.join(map(str, df.columns[:30]))}")
    if df.empty:
        return {}, broken
    times = after(src.get("epoch"), parse_times(df[tcol], src.get("time_format"), src.get("timezone", "UTC")))
    good = np.asarray(times >= EARLIEST) & np.asarray(times <= LATEST)  # also False where unreadable
    if good.mean() < 0.5 and part != "later" and not (part and good.any()):
        raise _unreadable(path, df[tcol].iloc[int(np.argmin(good))])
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
    return out, int((~good).sum()) + broken


def _unreadable(path: Path, example: str | None = None) -> PilotError:
    return PilotError(f"{path.name}: most times are unreadable{f', e.g. {example!r}' if example else ''}. Set source.time_format (for example \"%d/%m/%Y %H:%M:%S\").")


def csv_parts(path: str | Path, cfg: PilotConfig, tail: dict | None) -> Iterator[Part]:
    """
    The samples a CSV file holds beyond those an earlier read took, about ``PART`` bytes of lines at a time.

    ``tail`` is what the last part of the earlier read carried for this file: where its header ends, how far it read
    (up to a line break), a SHA-256 of those bytes and the reading settings. When the file still starts with exactly
    those bytes and the settings are the same, only the lines after them are read. Otherwise (the file was
    rewritten, cut short or edited anywhere; the mapping file changed how to read it or which channels to
    keep; the new lines cannot be read on their own) the whole file is read, as for a new file. A compressed
    file (``COMPRESSED``, for example .csv.gz) is always read whole.

    A last line without a line break may still be being written: it is read again next time (a sample read
    again replaces itself), and left out until then if its time cannot be read.

    ``tail`` of a part is None when the file cannot be read in parts (compressed, its header not complete yet).
    """
    path, settings = Path(path), _settings(cfg)
    if path.suffix.lower() in COMPRESSED:  # its bytes are not lines: read it whole, by name, every time it changes
        yield Part(*read_file(path, cfg), None, False)
        return
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if tail and tail.get("settings") == settings and 0 < tail["offset"] <= size and tail["head"] <= tail["offset"]:
            h, left = hashlib.sha256(), tail["offset"]
            while left and (block := f.read(min(BLOCK, left))):
                h.update(block)
                left -= len(block)
            if not left and h.hexdigest() == tail["sha256"]:
                f.seek(0)
                head = f.read(tail["head"])
                f.seek(tail["offset"])
                try:
                    yield from _parts(f, path, cfg, head, size, h, tail, True)
                    return
                except PilotError:  # for example a block of unreadable times: then the whole file decides ...
                    if _ends_badly(f, path, cfg, head, size):  # ... but not when this is how the logger writes from now on
                        raise
        f.seek(0)
        skip = cfg.source.get("skip_rows") or 0
        data = f.read(PART) if isinstance(skip, int) else b""
        head = _header_end(data, skip) if isinstance(skip, int) else None
        if head is None:
            yield Part(*read_file(path, cfg, data + f.read()), None, False)
            return
        f.seek(head)
        yield from _parts(f, path, cfg, data[:head], size, hashlib.sha256(data[:head]),
                          {"head": head, "offset": head, "settings": settings}, False)


def _ends_badly(f, path: Path, cfg: PilotConfig, head: bytes, size: int) -> bool:
    """Can none of the last FEW + 1 lines be read? In a long file these few would pass as dropped, round after round, for example when a
    logger has a new column or another way to write times."""
    f.seek(max(len(head), size - (1 << 16)))
    last = f.read(size - f.tell()).splitlines(keepends=True)[-FEW - 2:]
    last = [x for x in last if x.endswith(b"\n")][-FEW - 1:]
    try:
        batch, _ = read_file(path, cfg, head + b"".join(last))
    except PilotError:
        return len(last) > FEW
    return not batch and len(last) > FEW


def _parts(f, path: Path, cfg: PilotConfig, head: bytes, size: int, h, tail: dict, only_new: bool) -> Iterator[Part]:
    """The lines from where ``f`` stands up to ``size``, in blocks that end with a line."""
    rows = bad = 0
    data, end = b"", False
    while not end:
        more = f.read(min(PART, size - f.tell()))
        end = not more or f.tell() >= size
        data += more
        cut = len(data) if end else _whole_lines(data)
        if not cut and not end:
            continue  # one very long line, or a quote that is still open
        batch, dropped, done = _read_lines(path, cfg, head, data[:cut], "later" if rows > bad and not only_new else "first")
        rows, bad = rows + data.count(b"\n", 0, done), bad + dropped
        if end and bad > 0.5 * rows:
            raise _unreadable(path)
        h.update(memoryview(data)[:done])
        tail = {**tail, "offset": tail["offset"] + done, "sha256": h.hexdigest()}
        yield Part(batch, dropped, tail, only_new)
        data = data[cut:]


def _whole_lines(data: bytes) -> int:
    """How many bytes up to the last line break that is not inside quotes."""
    cut = data.rfind(b"\n")
    quotes = data.count(b'"', 0, max(cut, 0))
    while cut >= 0 and quotes % 2:
        quote = data.rfind(b'"', 0, cut)
        before = data.rfind(b"\n", 0, quote)
        quotes -= data.count(b'"', max(before, 0), cut)
        cut = before
    return cut + 1


def _read_lines(path: Path, cfg: PilotConfig, head: bytes, rest: bytes, part: str) -> tuple[dict[str, pd.Series], int, int]:
    """The complete lines of ``rest`` read under the header ``head``, plus an unfinished last line whose time
    can be read; with the rows dropped and the length of the complete lines."""
    cut = rest.rfind(b"\n") + 1
    batch, bad = read_file(path, cfg, head + rest[:cut], part=part)
    if cut < len(rest):
        try:
            more, unreadable = read_file(path, cfg, head + rest[cut:])
        except PilotError:
            more, unreadable = {}, 1
        if not unreadable:
            batch = {**batch, **{c: pd.concat([batch[c], s]) if c in batch else s for c, s in more.items()}}
    return batch, bad, cut


def _header_end(data: bytes, skip: int) -> int | None:
    """Where the lines after the skipped rows and the header start; None if the header is not complete. Empty lines above
    the header do not count, and a column name in quotes may hold a line break."""
    start = head = 0
    while skip >= 0 or not data[start:head].strip() or data.count(b'"', start, head) % 2:
        i = data.find(b"\n", head)
        if i < 0:
            return None
        start, head, skip = head if skip >= 0 else start, i + 1, skip - 1
    return head


def _settings(cfg: PilotConfig) -> str:
    """What decides how a file is read and which channels are kept."""
    keep = {k: v for k, v in cfg.source.items() if k != "path"}
    text = json.dumps([keep, cfg.include, cfg.exclude], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def in_folder(folder: Path, subfolders: bool = False) -> list[Path]:
    """
    The files of a folder, in order. Hidden ones are left out (also what a Mac adds to a zip file) and so is, below the
    folder, what ChronoScope wrote itself: folders with a store or a mapping file of ``pilot start``.
    """
    out = []
    for p in sorted(folder.iterdir()):
        if p.name.startswith(".") or p.name == "__MACOSX":
            continue
        if p.is_file():
            out.append(p)
        elif subfolders and p.is_dir() and not p.is_symlink() and not (p / "meta.json").exists() and not (p / "store" / "meta.json").exists():
            out += in_folder(p, True)
    return out


def source_files(cfg: PilotConfig) -> list[Path]:
    """The file, every file of the folder, or every match of the pattern."""
    p = cfg.path(cfg.source["path"])
    if p.is_dir():
        if cfg.source["type"] == "ccsds":  # packet files often have no extension
            return sorted(f for f in p.iterdir() if f.is_file() and not f.name.startswith("."))
        return [f for f in in_folder(p, bool(cfg.source.get("subfolders"))) if f.suffix.lower() in ENDINGS[cfg.source["type"]]]
    if p.exists():
        return [p]
    return sorted(p.parent.glob(p.name)) if p.parent.is_dir() else []
