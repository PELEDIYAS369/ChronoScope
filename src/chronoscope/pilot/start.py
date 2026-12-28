# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
``pilot start``: from a team's telemetry file to a first test on its own past problems, without writing a mapping file.

It looks at the file (separator, header line, time column and how its times are written, decimal commas, one column per
channel or one row per sample), writes what it found to a mapping file that can be read and changed, imports the data, and
runs ``pilot blind`` when a list of past problems is given. docs/FIRST_TRY.md is the guide.

What it cannot tell for certain it does not guess. It asks the person at the keyboard, or, when there is none, stops and
says which option settles it. A wrong date order would otherwise move every problem to another day without any error.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot import dates
from src.chronoscope.pilot.config import PilotConfig, PilotError, load_config, utc
from src.chronoscope.pilot.files import (COMPRESSED, ENDINGS, ISO, MISSING, after, decimal_points, in_folder, parse_times,
                                         read_workbook, source_files)
from src.chronoscope.pilot.store import Store

MAPPING, STORE, TEST = "mapping.yaml", "store", "test"
EXAMPLE = Path(__file__).resolve().parent / "example" / "demosat.csv"
EXAMPLE_PROBLEMS = "id,start,end\nradio,2026-01-25T14:00:00Z,2026-01-25T16:00:00Z\n"
HEAD, ROWS = 1 << 18, 200_000  # bytes for the separator and header; rows for everything else
TIME_NAMES = ("time", "timestamp", "datetime", "date_time", "time_utc", "utc", "utc_time", "ts", "zeit", "date", "datum")
CHANNEL_NAMES = ("channel", "parameter", "param", "sensor", "signal", "tag", "mnemonic", "variable", "metric", "measurement",
                 "channel_name", "parameter_name", "name", "field", "key")
VALUE_NAMES = ("value", "val", "eng_value", "engineering_value", "reading", "data", "raw_value")
NO_VALUE = {"n/a", "na", "#n/a", "-", "--", "---", "none", "null", "nan", "?", "no data", "invalid", "missing"}
_CLOCK = re.compile(r"time|clock|(?<![a-z])(obt|sclk|met)(?![a-z])", re.IGNORECASE)
BIG = 100  # MB: with this much to read, say that it takes time
BITS = 30  # digits: a longer whole number is a pattern of bits
_UNIT = re.compile(r"[\[(]\s*([^\[\]()]{1,12}?)\s*[\])]$")


@dataclass
class Found:
    """The ``source`` settings of a mapping file, and what to tell the person who has to check them."""
    source: dict
    said: list[str] = field(default_factory=list)
    units: dict[str, str] = field(default_factory=dict)
    exclude: list[str] = field(default_factory=list)
    status: list[str] = field(default_factory=list)


def _plain(name: str) -> str:
    return re.sub(r"[\s_\-]+", "_", _UNIT.sub("", str(name).strip(" #")).strip().lower())


def _files(data: Path) -> tuple[str, list[Path]]:
    if not data.exists():
        raise PilotError(f"there is no file or folder {data}")
    paths = in_folder(data, True) if data.is_dir() else [data]
    for kind, endings in ENDINGS.items():
        if got := [p for p in paths if p.suffix.lower() in endings or (
                kind == "csv" and not data.is_dir() and p.suffix.lower() in COMPRESSED)]:
            return kind, got
    raise PilotError(f"no CSV, Parquet or Excel file in {data}" if data.is_dir() else
                     f"{data.name} is not a CSV (.csv, .tsv, .txt), Parquet or Excel file. For a database, a ground system or raw "
                     "packets, see docs/PILOT_QUICKSTART.md, section 4")


@dataclass
class Kind:
    """The files of a folder that have the same column names, separator and lines above the names."""
    columns: list[str]
    shape: tuple[str, int] | None  # separator and lines above the names of a CSV file
    paths: list[Path] = field(default_factory=list)


def _kinds(kind: str, paths: list[Path]) -> list[Kind]:
    """The files by kind, the kind with the most data first. A file that cannot be read as a table is a kind of its own."""
    kinds: dict[tuple, Kind] = {}
    for p in paths:
        shape = None
        try:
            if kind == "parquet":
                import pyarrow.parquet as pq

                columns = pq.read_schema(p).names
            elif kind == "excel":
                columns = [str(c) for c in read_workbook(p)[0].columns]
            else:
                encoding, sep, skip = _shape(p)
                shape = sep, skip
                columns = _names(pd.read_csv(p, dtype=str, sep=sep, skiprows=skip, encoding=encoding, encoding_errors="replace", nrows=0))
        except (PilotError, pd.errors.ParserError, pd.errors.EmptyDataError):
            if len(paths) == 1:
                raise
            columns = []
        kinds.setdefault((tuple(columns), shape), Kind(columns, shape)).paths.append(p)
    return sorted(kinds.values(), key=lambda k: (not k.columns, -sum(p.stat().st_size for p in k.paths)))


def _names(df: pd.DataFrame) -> list[str]:
    return [str(c).strip().removeprefix("\ufeff") for c in df.columns]


def _shape(path: Path) -> tuple[str, str, int]:
    """(encoding, separator, lines before the header) of a CSV file."""
    with (open(path, "rb") if path.suffix.lower() not in COMPRESSED else _unpacked(path)) as f:
        raw = f.read(HEAD)
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise PilotError(f"{path.name} is saved as UTF-16 ('Unicode text'); save it as 'CSV UTF-8'")
    whole = len(raw) < HEAD
    raw = raw if whole else raw[:raw.rfind(b"\n") + 1]
    try:
        text, encoding = raw.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = raw.decode("cp1252", errors="replace"), "cp1252"
    lines = text.splitlines()
    if len(lines) < 3:
        raise PilotError(f"{path.name} has fewer than three lines")
    for sep in ("\t", ";", "|", ","):  # the comma last: in 7,6;12,9 it is the decimal sign
        rows = list(csv.reader(lines, delimiter=sep))
        counts = [len(r) for r in rows]
        if len(counts) != len(lines):  # a cell with a line break: count rows, not lines
            continue
        n, times = Counter(counts).most_common(1)[0]
        if n > 1 and times >= 0.9 * (len(counts) - 50 if len(counts) > 500 else max(3, len(counts) - 50)):
            full = [i for i, c in enumerate(counts) if c == n]
            plain = [i for i in full if not lines[i].startswith("#")]
            if plain and plain[0] != full[0] and not _is_data(rows[plain[0]]):
                return encoding, sep, plain[0]  # comments first, then the names
            return encoding, sep, max((i for i in full if plain and i < plain[0]), default=full[0])
    raise PilotError(f"cannot see the columns of {path.name}: no comma, semicolon, tab or | splits its lines evenly")


def _is_data(row: list[str]) -> bool:
    """Whether a line holds a time, so that it cannot be the one with the column names."""
    return any(dates.readings(pd.Series([c])) for c in row if not re.fullmatch(r"\s*\d+(\.\d+)?\s*", c))


def _unpacked(path: Path):
    import bz2
    import gzip
    import lzma

    opener = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}.get(path.suffix.lower())
    if opener is None:
        raise PilotError(f"unpack {path.name} first")
    return opener(path, "rb")


class Counts(PilotError):
    """No column has dates, but these ones count up: the likeliest clock first."""

    def __init__(self, columns: list[str]):
        c = columns[0]
        super().__init__(
            f"no column has dates, but {c!r} counts up, perhaps the machine's own clock. If it counts seconds, add\n"
            f'  --time-column "{c}" --time-format unix_s --epoch 2023-12-01T00:00:00Z\n'
            "with the moment when it was zero. If you don't know that moment, leave out --epoch: the dates then start in 1970, which does no harm. "
            "Your list of problems may use the same counts" + (f". Other columns that count up: {_some(columns[1:])}" if len(columns) > 1 else ""))
        self.columns = columns


def _long(seconds: float) -> str:
    for unit, n in (("years", 365.25 * 86400), ("days", 86400), ("hours", 3600), ("minutes", 60)):
        if seconds >= 2 * n:
            return f"{seconds / n:,.1f} {unit}"
    return f"{seconds:.3g} seconds"


def _ask_clock(df: pd.DataFrame, columns: list[str], ask) -> tuple[str, str, str | None]:
    """(column, unix format, moment it was zero) of a clock that only counts, from the person who knows the machine."""
    c = columns[0]
    if len(columns) > 1:
        c = _choice(ask, "No column has dates, but these count up. Which one is the machine's clock?", columns[:9])
    v = pd.to_numeric(df[c], errors="coerce").dropna()
    units = list(dates.UNIX)[:3]
    fits = [f"{what}: this file then covers {_long((v.max() - v.min()) / dates.UNIX[u])}"
            + (" or more" if len(df) == ROWS else "") for u, what in zip(units, ("seconds", "milliseconds", "microseconds"))]
    unit = units[fits.index(_choice(ask, f"{c!r} only counts, it is not a date. What does it count?", fits))]
    while True:
        text = ask("When was it zero? For example 2023-12-01T00:00:00Z. Press Enter if you don't know: the dates then start in 1970, "
                   "which does no harm: ").strip()
        try:
            return c, unit, f"{utc(text).isoformat()}Z" if text else None
        except PilotError as e:
            ask(f"{e}. Press Enter to try again: ")


def _choice(ask, question: str, options: list[str]) -> str:
    lines = "\n".join(f"  {i}  {o}" for i, o in enumerate(options, 1))
    for _ in range(3):
        if (text := ask(f"{question}\n{lines}\nType the number: ").strip()).isdigit() and 1 <= int(text) <= len(options):
            return options[int(text) - 1]
    raise PilotError("no answer to the question; run the same command again when you know it")


def _time_column(df: pd.DataFrame, name: str | None, fmt: str | None, timezone: str) -> tuple[str, str | None, pd.DatetimeIndex, list[str]]:
    """(column, format, times, other columns that also hold times)."""
    how = 'say how with --time-format, for example --time-format "%d/%m/%Y %H:%M:%S" (day first)'
    if name is not None and name not in df.columns:
        raise PilotError(f"there is no column {name!r}; the columns are: {', '.join(map(str, df.columns[:30]))}")
    if fmt is not None and name is None:
        good = [c for c in df.columns if parse_times(df[c].head(1000), fmt, timezone).notna().mean() >= dates.GOOD]
        if not good:
            raise PilotError(f"no column has times written as {fmt!r}")
        name = min(good, key=lambda c: _rank(c))
    if fmt is not None:
        return name, fmt, parse_times(df[name], fmt, timezone), []
    found = {}
    for c in [name] if name is not None else df.columns:
        few = dates.readings(df[c].head(2000), timezone)
        # a counter can look like Unix seconds: without a telling name it must also run forwards
        if few and (name is not None or _rank(c) < len(TIME_NAMES) or not (set(few) & set(dates.UNIX))
                    or dates.in_order(next(iter(few.values())))):
            found[c] = few
    if not found:
        clock = [c for c in df.columns if df[c].astype("string").str.strip().head(200).str.fullmatch(
            r"\d{1,2}:\d{2}(:\d{2}([.,]\d+)?)?").fillna(False).mean() > 0.9]
        if name is None and clock:
            raise PilotError(f"column {clock[0]!r} has only the time of day; put date and time together in one column")
        if counts := [c for c in ([name] if name is not None else df.columns) if not c.startswith("Unnamed: ") and _counts_up(df[c])]:
            raise Counts(sorted(counts, key=lambda c: (_rank(c), not _CLOCK.search(c))))
        what = f"the times in column {name!r}" if name is not None else "a column with dates and times"
        raise PilotError(f"cannot find {what}. Name the column with --time-column and {how}")
    order = sorted(found, key=_rank)
    c = order[0]
    if set(_days(found[c])) == {True} and any(
            df[x].astype("string").str.fullmatch(r"\s*\d{1,2}:\d{2}(:\d{2}([.,]\d+)?)?\s*").fillna(False).mean() > 0.9 for x in df.columns):
        raise PilotError(f"column {c!r} has only the date and another one the time of day; put both together in one column")
    full = dates.readings(df[c], timezone)
    pick = dates.choose(full, str(df[c].dropna().iloc[0]), how, ordered=True)
    return c, pick, parse_times(df[c], pick, timezone), order[1:]


def _counts_up(s: pd.Series) -> bool:
    """Whether a column holds numbers that never fall and mostly rise."""
    v = pd.to_numeric(s, errors="coerce").dropna().to_numpy(float)
    return len(v) > 2 and len(v) >= dates.GOOD * len(s) and bool((v[1:] >= v[:-1]).all() and (v[1:] > v[:-1]).mean() > 0.5)


def _rank(column) -> int:
    n = _plain(column)
    return TIME_NAMES.index(n) if n in TIME_NAMES else len(TIME_NAMES)


def _days(found: dict) -> list[bool]:
    """For each reading: are all times at midnight?"""
    return [bool((t[t.notna()] == t[t.notna()].normalize()).all()) for t in found.values()]


def look(data: Path, *, time_column=None, time_format=None, epoch=None, timezone="UTC", channel_column=None, value_column=None,
         ask=None) -> Found:
    """
    What the telemetry file, or the first file of a folder's largest kind, looks like. ``ask`` puts a question to the person
    at the keyboard and returns the answer; without it, what only they can know is an error.
    """
    kind, paths = _files(data)
    kinds = _kinds(kind, paths)
    p, src = kinds[0].paths[0], {"type": kind, "path": data.resolve().as_posix()}
    said = [f"file      {p.name}" + (f", the first of {len(paths)} files" if len(paths) > 1 else "")]
    if any(q.parent != data for q in paths) and data.is_dir():
        src["subfolders"] = True
        said[0] += f" in {len({q.parent for q in paths})} folders"
    if kind == "parquet":
        df = pd.read_parquet(p)
        if isinstance(df.index, pd.DatetimeIndex):
            df = df.reset_index(names=df.index.name or "time")
        df.columns = [str(c) for c in df.columns]
    elif kind == "excel":
        df, sheets, left = read_workbook(p)
        said[0] += f"; sheet {_some(sheets)}" + (f" (not read: {_some(left)})" if left else "")
        for c in df.columns:
            _half_dates(df[c], p.name)
    else:
        encoding, sep, skip = _shape(p)
        df = pd.read_csv(p, dtype=str, sep=sep, skiprows=skip, encoding="utf-8-sig" if encoding == "utf-8" else encoding,
                         keep_default_na=False, na_values=MISSING, skipinitialspace=True, nrows=ROWS)
        df.columns = [str(c).strip() for c in df.columns]
        df = df.loc[:, [not c.startswith("Unnamed: ") or df[c].notna().any() for c in df.columns]]
        if _is_data(list(df.columns)):
            raise PilotError(f"{p.name} has no line with column names; put one at the top, such as time,batt_v,batt_temp")
        if sep != ("\t" if p.suffix.lower() == ".tsv" else ","):
            src["delimiter"] = sep
        if skip:
            src["skip_rows"] = skip
            said.append(f"header    in line {skip + 1}; the lines above it are skipped")
        if encoding != "utf-8":
            src["encoding"] = encoding
    if len(df) < 2:
        raise PilotError(f"{p.name} has no data")
    if any(isinstance(d, pd.DatetimeTZDtype) or pd.api.types.is_datetime64_dtype(d) for d in df.dtypes) and time_format is None:
        t = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])] if time_column is None else [time_column]
        tcol, fmt, others = min(t, key=_rank), None, []
        times = parse_times(df[tcol], None, timezone)
    else:
        fmt = time_format or ("unix_s" if epoch and time_column else None)
        try:
            tcol, fmt, times, others = _time_column(df, time_column, fmt, timezone)
        except Counts as e:
            if ask is None:
                raise
            tcol, fmt, epoch = _ask_clock(df, e.columns, ask)
            tcol, fmt, times, others = _time_column(df, tcol, fmt, timezone)
    src["time_column"] = tcol
    if fmt:
        src["time_format"] = fmt
    if timezone.upper() != "UTC":
        src["timezone"] = timezone
    if epoch:
        if fmt not in dates.UNIX:
            raise PilotError("--epoch is for a clock that only counts; these times are dates")
        src["epoch"] = f"{utc(epoch).isoformat()}Z"
        times = after(epoch, times)
    at = times.notna().argmax()
    raw = str(df[tcol].iloc[at])
    zoned = fmt in dates.UNIX or (fmt and "%z" in fmt) or bool(re.search(r"(Z|[+-]\d{2}:?\d{2})$", raw)) and fmt is None
    said.append(f"time      column {tcol!r}: {raw!r} is read as {times[at]:%d %B %Y, %H:%M:%S} UTC"
                + ("" if zoned or timezone.upper() != "UTC" else ". It has no time zone, so UTC is assumed (else: --timezone Europe/Paris)"))
    if others:
        said.append(f"          also with times, and left out: {', '.join(map(repr, others[:3]))} (--time-column picks another)")

    numbered = [c for c in df.columns if c.startswith("Unnamed: ") and _counts_up(df[c]) and pd.to_numeric(df[c]).diff().iloc[1:].eq(1).all()]
    if numbered:
        others = [*others, *numbered]
        said.append("          a column without a name that only numbers the rows is left out")
    if len(paths) > 1:
        _alike(kinds, len(paths), src, said, time_format is not None)
    rest = [c for c in df.columns if c != tcol and c not in others]
    chan = channel_column or next((c for n in CHANNEL_NAMES for c in rest if _plain(c) == n), None)
    val = value_column or next((c for n in VALUE_NAMES for c in rest if _plain(c) == n), None)
    for c in (channel_column, value_column):
        if c is not None and c not in df.columns:
            raise PilotError(f"there is no column {c!r}; the columns are: {', '.join(map(str, df.columns[:30]))}")
    units, exclude = {}, others
    if chan and val:
        src |= {"layout": "long", "channel_column": chan, "value_column": val}
        exclude = []
        names, cells = df[chan].dropna().unique(), {val: df[val]}
        said.append(f"layout    one row per sample: names in {chan!r}, values in {val!r}. {len(names)} channels{' or more' if len(df) == ROWS else ''}: {_some(names)}")
    else:
        if times.duplicated().mean() > 0.5:
            raise PilotError("most times are there more than once, so this looks like one row per sample. Name the column with the "
                             f"channel names (--channel-column) and the one with the values (--value-column); columns: {', '.join(rest[:30])}")
        if not rest:
            raise PilotError(f"{p.name} has no column besides the time")
        cells = {c: df[c] for c in rest}
        units = {c: m[1] for c in rest if (m := _UNIT.search(c))}
        said.append(f"layout    one column per channel. {len(rest)} channels: {_some(rest)}")
    status = []
    if kind != "parquet":
        _words(src, said, cells)
        if "layout" not in src:
            status = [c for c in rest if df[c].astype("string").str.fullmatch(rf"\d{{{BITS},}}").any()]
            if status:
                said.append(f"states    long rows of digits are read as patterns of bits, not as numbers: {_some(status)}")
    return Found(src, said, units, exclude, status)


def _half_dates(s: pd.Series, name: str) -> None:
    """Refuse a column of a workbook in which Excel turned only some of the texts into dates: it may have swapped day and month in those."""
    if s.dtype != object:
        return
    text = s.dropna().astype("string")
    iso = text.str.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2}(\.\d+)?)?").fillna(False).astype(bool)
    if iso.any() and (rest := [x for x in text[~iso].head(200) if re.match(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", x)]):
        raise PilotError(f"{name}: in column {s.name!r} some times are dates and others are text, e.g. {rest[0]!r}. Excel does that when it reads the day "
                         "as the month, so the dates may be wrong. Export the data again as CSV and give that file, without opening it in Excel")


def _alike(kinds: list[Kind], n: int, src: dict, said: list[str], told: bool) -> None:
    """
    Whether every file of a folder can be read like the first one of its largest kind: said before the import, which can take
    minutes. Another way to write the times is added to ``src``, unless it could be mixed up with the first one. Files without
    the needed columns are left out, and named.
    """
    tcol, first = src["time_column"], src.get("time_format") or ISO
    need = [src[k] for k in ("time_column", "channel_column", "value_column") if k in src]
    formats, lacking, other = {first: kinds[0].paths[0].name}, [], []
    for k in kinds:
        if not set(need) <= set(k.columns) and not any(c.startswith("__index_level") for c in k.columns):
            lacking += k.paths
            continue
        if k.shape != kinds[0].shape:
            other += k.paths
            continue
        for p in k.paths if src["type"] == "csv" and not told and first not in dates.UNIX else []:
            text = _some_rows(p, k, src, lambda c: c == tcol)
            ways = {f or ISO: t for f, t in dates.readings(text[tcol], src.get("timezone", "UTC")).items()}
            if len(ways) > 1:
                ways = {f: t for f, t in ways.items() if dates.in_order(t)} or ways
            if ways and not set(ways) & set(formats):
                f = next(iter(ways))
                if len(ways) > 1 or f in dates.UNIX or any(_swapped(f, g) for g in formats):
                    raise PilotError(f"{formats[first]} and {p.name} write their times in ways that can be mixed up, e.g. {text[tcol].dropna().iloc[0]!r}. "
                                     "Put them in folders of their own")
                formats[f] = p.name
                t = ways[f]
                said.append(f"          {p.name} writes them another way: {text[tcol].dropna().iloc[0]!r} is read as {t[t.notna().argmax()]:%d %B %Y, %H:%M:%S} UTC")
    if other:
        raise PilotError(f"{len(other)} of the {n} files have another separator or other lines above the column names: {_some(p.name for p in other)}. "
                         f"The files of a folder must be written the same way: put those that belong together with {kinds[0].paths[0].name} in a folder of their own, "
                         "and start with that")
    if lacking:
        src["skip_other_files"] = True
        said.append(f"left out  {len(lacking)} of the {n} files, which have no column {' or '.join(map(repr, need))}: {_some(p.name for p in lacking)}. "
                    "To use them too, start with a folder that has only those")
    if len(formats) > 1:
        src["time_format"] = list(formats)
    if src["type"] == "csv":
        for k in kinds:
            if k.shape == kinds[0].shape and set(need) <= set(k.columns):
                _one_machine(k, src)


def _some_rows(p: Path, k: Kind, src: dict, columns=None) -> pd.DataFrame:
    """The first rows of a file of a folder."""
    df = pd.read_csv(p, dtype=str, sep=k.shape[0], skiprows=k.shape[1], encoding=src.get("encoding") or "utf-8-sig", encoding_errors="replace",
                     keep_default_na=False, na_values=MISSING, skipinitialspace=True, nrows=ROWS,
                     usecols=columns and (lambda c: columns(str(c).strip())))
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _one_machine(k: Kind, src: dict) -> None:
    """
    Refuse files with the same columns and times but other values: two machines, whose samples would replace each other
    without a word. Files that repeat each other's samples, such as daily exports of the last week, are fine.
    """
    seen: list[tuple[Path, set]] = []
    for p in k.paths:
        times = set(_some_rows(p, k, src, lambda c: c == src["time_column"]).iloc[:, 0].dropna().head(2000))
        for q, before in seen:
            if len(times & before) < max(10, 0.5 * min(len(times), len(before))):
                continue
            key = [src[c] for c in ("time_column", "channel_column") if c in src]
            a, b = (_some_rows(x, k, src).head(2000).drop_duplicates(key).set_index(key) for x in (p, q))
            a, b = a.align(b, join="inner")
            both = a.notna().to_numpy() & b.notna().to_numpy()
            if both.sum() >= 10 and (a.to_numpy()[both] != b.to_numpy()[both]).mean() > 0.1:
                raise PilotError(f"{q.relative_to(src['path'])} and {p.relative_to(src['path'])} have the same columns and times but other values, so they seem to be "
                                 "from two machines. Start with the folder or file of one of them")
        seen.append((p, times))


def _swapped(a: str, b: str) -> bool:
    """Whether two formats differ in which number is the day and which the month."""
    def parts(f):
        return [x for x in re.findall(r"%[a-zA-Z]", f.replace("%y", "%Y")) if x in ("%d", "%m", "%Y")]
    return parts(a) != parts(b) and sorted(parts(a)) == sorted(parts(b)) and "%Y" not in parts(a)[:1] + parts(b)[:1]


def _some(names) -> str:
    names = [str(n) for n in names]
    return ", ".join(names[:6]) + (", ..." if len(names) > 6 else "")


def _words(src: dict, said: list[str], cells: dict[str, pd.Series]) -> None:
    """Decimal commas, and the words that stand for 'no value' in columns of numbers."""
    commas = points = 0
    for s in cells.values():
        text = s.dropna().astype("string").head(5000)
        points += int(text.str.fullmatch(r"[+-]?\d*\.\d+(?:[eE][+-]?\d+)?").sum())
        commas += int((decimal_points(text) != text).sum())
    if commas and not points:
        src["decimal"] = ","
        said.append("numbers   written with a decimal comma (7,6)")
    elif commas:
        said.append("numbers   CHECK: some have a decimal comma and some a point; those with a comma are not read as numbers")
    words = set()
    for s in cells.values():
        text = s.dropna().astype("string").str.strip()
        text = decimal_points(text) if "decimal" in src else text
        bad = text[pd.to_numeric(text, errors="coerce").isna()]
        if len(bad) < 0.5 * len(text) or "layout" in src:
            words |= {w for w in bad.unique()[:1000] if w.lower() in NO_VALUE}
    if words:
        src["missing"] = [*MISSING, *sorted(words - set(MISSING))]
        said.append(f"no value  written as {', '.join(map(repr, sorted(words)))}")


def _yaml(name: str, found: Found) -> str:
    def q(x):
        return json.dumps(x, ensure_ascii=False)

    lines = ["# Written by 'chronoscope pilot start' from the look of the file. Change what is wrong, delete the store folder next to",
             "# it and run the same command again. Every setting: docs/PILOT_QUICKSTART.md, section 3.",
             f"name: {q(name)}", "source:", *(f"  {k}: {q(v)}" for k, v in found.source.items()), "channels:", '  include: ["*"]']
    if found.exclude:
        lines.append(f"  exclude: {q(found.exclude)}")
    if found.units:
        lines += ["  units:", *(f"    {q(c)}: {q(u)}" for c, u in found.units.items())]
    if found.status:
        lines.append(f"  status: {q(found.status)}")
    return "\n".join([*lines, "# A mode or an on/off state stored as 0, 1, 2 is better read as a state. Then add under channels:",
                      '#   status: ["MODE", "HEATER_ON"]', ""])


def example(folder: Path) -> tuple[Path, Path]:
    """The invented example satellite and its one problem, as files like a team's own."""
    folder.mkdir(parents=True, exist_ok=True)
    data, problems = folder / "telemetry.csv", folder / "problems.csv"
    if not data.exists():
        shutil.copyfile(EXAMPLE, data)
    if not problems.exists():
        problems.write_text(EXAMPLE_PROBLEMS, encoding="utf-8")
    return data, problems


def clock(out: Path, time_format: str | None = None, epoch: str | None = None) -> tuple[str, str | None] | None:
    """(unix format, epoch) when the times are plain counts, from the options or the mapping file that is there."""
    if (out / MAPPING).exists():
        src = load_config(out / MAPPING).source
        time_format, epoch = src.get("time_format"), src.get("epoch")
    time_format = time_format or ("unix_s" if epoch else None)
    return (time_format, epoch) if isinstance(time_format, str) and time_format in dates.UNIX else None


def start(data: Path | None, out: Path, *, name: str | None = None, timezone: str | None = None,
          log=print, ask=None, check=None, **told) -> tuple[Store, PilotConfig]:
    """
    Everything but the test itself; ``told`` are the options that settle what the file leaves open, and ``ask`` puts the
    remaining question to a person (see ``look``). ``check`` gets the clock of the telemetry before the long import.
    """
    from src.chronoscope.pilot.sources import ingest

    mapping, store_dir = out / MAPPING, out / STORE
    fresh = not mapping.exists() and not store_dir.exists()
    if mapping.exists():
        log(f"Using the mapping file that is there: {mapping}")
        cfg = load_config(mapping)
        have = {"timezone": "UTC"} | cfg.source
        if told.get("epoch"):
            told["epoch"] = str(utc(told["epoch"]))  # as the mapping file gives it
        if any(v is not None and v != have.get(k) for k, v in (told | {"timezone": timezone}).items()):
            raise PilotError(f"{mapping} says something else than these options. Change it by hand, or delete the folder {out} to start over")
        if data is not None and cfg.path(cfg.source["path"]).resolve() != data.resolve():
            raise PilotError(f"{mapping} reads {cfg.source['path']}, not {data}; use another folder with --out")
    else:
        found = look(data, timezone=timezone or "UTC", ask=ask, **told)
        log("What your telemetry looks like. Please check it, above all the time:")
        for line in found.said:
            log(f"  {line}")
        out.mkdir(parents=True, exist_ok=True)
        mapping.write_text(_yaml(name or data.stem, found), encoding="utf-8")
        cfg = load_config(mapping)
        log(f"saved {mapping}")
    if check:
        try:
            check(clock(out))
        except PilotError:
            if fresh:
                mapping.unlink()
                if not any(out.iterdir()):
                    out.rmdir()
            raise
    store = Store(store_dir, create=True)
    size = sum(p.stat().st_size for p in source_files(cfg)) / 1e6
    if size > BIG:
        log(f"  reading {size:,.0f} MB: about a minute for every 300 MB, and nothing is shown meanwhile")
    try:
        with store.writer():
            got = ingest(cfg, store, log=lambda m: log(f"  {m}"))
    except PilotError:
        if fresh:  # half an import would be in the way of the next try
            shutil.rmtree(store_dir, ignore_errors=True)
            mapping.unlink()
        raise
    if not store.channels:
        raise PilotError("nothing was imported: is the mapping file right?")
    if got.get("same_time"):
        log(f"Warning: {got['same_time']:,} samples had the same time as another one of the same channel; only the last was kept")
    return store, cfg


def quality(store: Store) -> tuple[list[str], bool, str]:
    """The few things about the data worth saying before a first test; whether there is enough history; the last time."""
    from src.chronoscope.pilot.ranking import check

    c = check(store)
    out = [f"{c['numeric']} channels with numbers and {c['status']} with states, {c['days']:g} days: {c['first'][:16]} to {c['last'][:16]} UTC"]
    for note in ("too many different texts, will not be ranked", "never changes", "sparse", "has times in the future", "has times before 1990"):
        if got := [r["channel"] for r in c["channels"] if note in r["notes"]]:
            out.append(f"{note}: {_some(got)}" + (f" ({len(got)} channels)" if len(got) > 6 else ""))
    if c["wrong_dates"]:
        out.append(f"{c['wrong_dates']:,} samples are dated years away from all others, perhaps from before the clock was set. They are not used")
    if not c["ready"]:
        out.append("NOT ENOUGH HISTORY: about 5 days before a problem are the minimum; months are better")
    return out, c["ready"], c["last"]
