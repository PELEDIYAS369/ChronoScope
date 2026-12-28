"""
Telemetry store: every channel's samples (timestamp, value, text) in time-ordered Parquet chunks, and a meta.json.

``value`` is the sample as a number, ``text`` the original word when it is not one. A channel
is numeric if at least 99% of its samples are numbers, otherwise a status channel, unless the
mapping file says. New samples replace old ones with the same timestamp.

**Chunks** (store format 2, DEC-038). A channel's samples are kept in files of at most ``CHUNK_ROWS`` rows
(``c00001/000001.parquet``, ...) whose time spans do not overlap. meta.json lists them in time order, each with
its first and last time (nanoseconds since 1970) and a few figures: how many samples, how many are numbers,
the smallest and largest number, and its distinct words if there are at most ``STATE_CAP``. New samples are
merged only into the chunks whose span they touch, or into a neighbouring chunk that has room, so a live
round rewrites one small file per channel instead of the channel's whole history, and the figures answer
"what was the range over the last year?" without reading the year.

Stores written before chunks (format 1: one file per channel) are read as they are: each file becomes its
channel's first chunk, in memory, and in meta.json the next time the store is written.

One process writes a store at a time (``Store.writer``); any number may read it meanwhile. New chunks get
new file names, meta.json is replaced in one step, and the files a write replaced are deleted only by the
next write, so a reader that loaded meta.json just before a write still finds its files (and a reader that
does not reloads meta.json and tries again).

A power cut leaves the store as it was before or after a write (DEC-072): new chunks are on the disk before the meta.json that
lists them, and that one is before anything it replaced is deleted.
"""

from __future__ import annotations

import bisect
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError
from src.chronoscope.pilot.state import replace, to_disk, when_free, write_text

NUMERIC_SHARE = 0.99
LOCK_FILE = "writer.lock"
FORMAT = 2
CHUNK_ROWS = 100_000  # most rows in one chunk file
TAIL_ROWS = 5_000  # new samples join the chunk next to them only while it holds fewer rows than this (Store._merge)
MAX_RUN = 40  # more small chunks than this side by side are merged even if they hold few rows (Store._compact)
ARRIVED_CAP = 2_000_000  # rows that one live round keeps of what it stores, all channels together (Arrivals)
APART = pd.Timedelta(days=365)  # samples this far from their neighbours get a chunk of their own (Store._write_pieces)
AHEAD = pd.Timedelta(days=1)  # samples dated further than this after the clock have a wrong date (Store.latest)
SKEW = pd.Timedelta(minutes=10)  # two clocks may differ by this much
STATE_CAP = 50  # distinct words kept per chunk, as many as the ranking takes for a status channel (MAX_STATES)
TEXT = pd.StringDtype("pyarrow")  # words stay in Arrow: copying, sorting and saving them is then fast
RESTORE = "Restore the newest backup with 'pilot restore' (docs/OPERATIONS.md)"
_CHUNK_NAME = re.compile(r"^\d{6}\.(parquet|tmp)$")


def _try_lock(fh) -> bool:
    """An exclusive lock on the open file, without waiting. The system drops it when the process ends."""
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def split_values(s: pd.Series) -> pd.DataFrame:
    """Raw samples -> value/text columns, sorted, one per timestamp (last wins)."""
    s = s[~pd.isna(s.to_numpy())]
    if s.dtype == bool:
        value, text = np.full(len(s), np.nan), s.map({True: "true", False: "false"}).to_numpy(dtype=object)
    elif pd.api.types.is_numeric_dtype(s.dtype):
        value, text = s.to_numpy(dtype=float), np.full(len(s), None, dtype=object)
    else:
        is_bool = np.array([isinstance(v, (bool, np.bool_)) for v in s], dtype=bool)
        words = s.astype(str).str.strip()
        value = pd.to_numeric(words.mask(is_bool), errors="coerce").to_numpy(dtype=float)
        text = np.where(np.isnan(value), words.where(~is_bool, words.str.lower()).to_numpy(dtype=object), None)
    # the rest in NumPy: pandas' own filters, sort and de-duplication cost about 1.5 ms per call, which a live
    # round with a few samples for each of 1,000 channels pays 1,000 times
    idx = pd.DatetimeIndex(s.index).as_unit("ns")
    ns = idx.asi8
    keep = ~np.isinf(value) & (ns != pd.NaT.value)
    nan = np.isnan(value)
    if nan.any():  # words: drop the empty ones
        keep &= ~(nan & (np.equal(text, None) | np.equal(text, "")))
    pos = np.flatnonzero(keep)
    t = ns[pos]
    if len(t) > 1 and not (t[1:] > t[:-1]).all():  # sort by time; of samples with the same time, the last wins
        order = np.argsort(t, kind="stable")
        pos, t = pos[order], t[order]
        pos = pos[np.r_[t[1:] != t[:-1], True]]
    return pd.DataFrame({"timestamp": idx[pos], "value": value[pos], "text": pd.array(text[pos], dtype=TEXT)})


def _empty() -> pd.DataFrame:
    return pd.DataFrame({"timestamp": pd.Series(dtype="datetime64[ns]"), "value": pd.Series(dtype=float),
                         "text": pd.Series(dtype=TEXT)})


def _ns(t) -> int:
    return int(pd.Timestamp(t).value)


def _span(chunks: list[dict], start=None, end=None) -> list[dict]:
    """The chunks that hold samples between start and end (both included; either may be None)."""
    lo = _ns(start) if start is not None else None
    hi = _ns(end) if end is not None else None
    return [c for c in chunks if (lo is None or c["last"] >= lo) and (hi is None or c["first"] <= hi)]


def _between(df: pd.DataFrame, start, end) -> pd.DataFrame:
    """Rows of a time-sorted frame with start <= timestamp <= end (either may be None)."""
    t = df["timestamp"]
    a = t.searchsorted(pd.Timestamp(start), "left") if start is not None else 0
    b = t.searchsorted(pd.Timestamp(end), "right") if end is not None else len(df)
    return df.iloc[a:b]


def figures(df: pd.DataFrame) -> dict:
    """
    What meta.json keeps about a run of samples (``df`` sorted, one row per time): first and last time,
    rows, how many are numbers, smallest and largest number, and the distinct words as the status view
    shows them (numbers written as ``Store.load`` writes them), or None if there are more than STATE_CAP.
    """
    v = df["value"].to_numpy(dtype=float)
    has = ~np.isnan(v)
    nums = v[has]
    words = set(df["text"].dropna().unique().tolist()) if "text" in df else set()  # no column: numbers only
    states = None
    if len(words) <= STATE_CAP:
        u = np.unique(nums)
        if len(words) + len(u) <= STATE_CAP:
            words |= {f"{x:.15g}" for x in u if x != 0}
            if (u == 0).any():  # 0.0 and -0.0 are equal numbers but different words
                words |= {"-0" if neg else "0" for neg in np.unique(np.signbit(nums[nums == 0]))}
            states = sorted(words) if len(words) <= STATE_CAP else None
    t = df["timestamp"]
    return {"first": _ns(t.iloc[0]) if len(df) else None, "last": _ns(t.iloc[-1]) if len(df) else None,
            "rows": int(len(df)), "numbers": int(has.sum()),
            "min": float(nums.min()) if len(nums) else None, "max": float(nums.max()) if len(nums) else None,
            "states": states}


def as_series(df: pd.DataFrame, kind: str, name: str) -> pd.Series:
    """Samples (timestamp, value, text) as floats ('numeric', numbers only) or words ('status')."""
    idx = pd.DatetimeIndex(df["timestamp"])
    if kind == "numeric":
        num = df["value"].notna().to_numpy()
        return pd.Series(df["value"].to_numpy(dtype=float), index=idx, name=name)[num]
    words = [t if isinstance(t, str) else f"{v:.15g}" for t, v in zip(df["text"], df["value"])]
    return pd.Series(words, index=idx, name=name, dtype=object)


def changed(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """The rows of ``new`` that add a time to ``old`` or change the sample at one of its times (both sorted,
    one row per time)."""
    if old.empty or new.empty:
        return new
    ot, nt = old["timestamp"].to_numpy(), new["timestamp"].to_numpy()
    k = np.searchsorted(ot, nt).clip(max=len(ot) - 1)
    hit = ot[k] == nt
    if not hit.any():
        return new
    ov, nv = old["value"].to_numpy(dtype=float)[k], new["value"].to_numpy(dtype=float)
    same = hit & ((ov == nv) | (np.isnan(ov) & np.isnan(nv)))
    if "text" in old and "text" in new:
        a, b = old["text"].iloc[k].reset_index(drop=True), new["text"].reset_index(drop=True)
        same &= ((a == b).fillna(False) | (a.isna() & b.isna())).to_numpy(dtype=bool)
    return new[~same]


class Arrivals:
    """
    What ``Store.append`` adds or changes during one live round, for the alerts: per channel the rows
    (``rows``), until ARRIVED_CAP rows are kept in all. A channel that would pass that is only noted, with the
    earliest time it brought (``over``), and its rows are let go, so that a large backfill cannot fill the memory.
    ``prior`` keeps each channel's chunks as they were before the round changed them: their figures still describe
    the samples before the first one that changed, so the alerts need not read the files written since.
    """

    def __init__(self):
        self.rows: dict[str, list[pd.DataFrame]] = {}
        self.over: dict[str, pd.Timestamp] = {}
        self.prior: dict[str, list[dict]] = {}
        self.kept, self.cap = 0, ARRIVED_CAP

    def __bool__(self) -> bool:
        return bool(self.rows or self.over)

    def add(self, name: str, rows: pd.DataFrame) -> None:
        if not len(rows):
            return
        if name not in self.over and self.kept + len(rows) <= self.cap:
            self.rows.setdefault(name, []).append(rows)
            self.kept += len(rows)
            return
        first = rows["timestamp"].min()
        for r in self.rows.pop(name, []):
            self.kept -= len(r)
            first = min(first, r["timestamp"].min())
        self.over[name] = min(self.over.get(name, first), first)


def combine(parts: list[dict]) -> dict:
    """The figures of several runs of samples taken together."""
    out = {"rows": 0, "numbers": 0, "min": None, "max": None, "states": set()}
    for f in parts:
        out["rows"] += f["rows"]
        out["numbers"] += f["numbers"]
        for k, pick in (("min", min), ("max", max)):
            if f[k] is not None:
                out[k] = f[k] if out[k] is None else pick(out[k], f[k])
        if out["states"] is not None:
            out["states"] = None if f["states"] is None else out["states"] | set(f["states"])
            if out["states"] is not None and len(out["states"]) > STATE_CAP:
                out["states"] = None
    return out


class Store:
    def __init__(self, root: str | Path, create: bool = False) -> None:
        self.root = Path(root)
        self.same_time = 0  # samples dropped by append() because their channel already had that timestamp
        self.earliest: pd.Timestamp | None = None  # earliest sample given to append() since this was reset
        self.arrived: Arrivals | None = None  # set to Arrivals() to collect what append() adds or changes
        self._meta_path = self.root / "meta.json"
        self._fresh: list[str] = []  # chunk files written since the last save(), perhaps not on the disk yet
        if self._meta_path.exists():
            self.meta = self._read_meta()
        elif create:
            self.root.mkdir(parents=True, exist_ok=True)
            self.meta = {"format": FORMAT, "name": self.root.name, "channels": {}, "chunks": {}, "next_file": 1,
                         "trash": [], "files": {}, "units": {}, "status": [], "numeric": [], "limits": {},
                         "known_events": []}
        else:
            raise PilotError(f"no telemetry store at {self.root}; run 'pilot ingest' first")

    def _read_meta(self) -> dict:
        try:
            meta = json.loads(when_free(lambda: self._meta_path.read_text(encoding="utf-8")))
        except ValueError as e:  # includes a bad encoding
            raise PilotError(f"{self._meta_path} is damaged, so the store cannot be read: {str(e)[:80]}. {RESTORE}") from e
        fmt = meta.get("format", 1)
        if fmt > FORMAT:
            raise PilotError(f"{self.root} was written by a newer ChronoScope (store format {fmt}); update "
                             "ChronoScope to read it")
        if fmt == 1:  # one file per channel: each file becomes the channel's first chunk
            chunks = {}
            for name, file in meta["channels"].items():
                df = pd.read_parquet(self.root / file)
                chunks[name] = [{"file": file, **figures(df)}] if len(df) else []
                meta["channels"][name] = Path(file).stem
            meta.update(format=FORMAT, chunks=chunks, next_file=1, trash=[])
        return meta

    def _retry(self, read):
        """Run ``read``; if a writer replaced the files meanwhile, load meta.json again and repeat."""
        for attempt in range(3):
            try:
                return read()
            except FileNotFoundError:
                if attempt == 2 or not self._meta_path.exists():
                    raise
                self.meta = self._read_meta()

    # -- writing ------------------------------------------------------------- #

    @contextmanager
    def writer(self):
        """
        Hold the store for writing, for one ``pilot ingest`` or ``pilot watch``.

        Two writers would each rewrite a channel's chunks from what they had read, and the samples of one
        could be lost without a word, so a second writer is refused. Readers (rank, report, fleet,
        package) need no lock. The lock ends with the process, so a crash never leaves the store locked.
        """
        fh = open(self.root / LOCK_FILE, "a+b")
        if not _try_lock(fh):
            fh.close()
            raise PilotError(f"another 'pilot watch' or 'pilot ingest' is writing {self.root}; stop it first "
                             "(one writer per store; reports, ranks and the fleet view may run meanwhile)")
        try:
            if self._meta_path.exists():
                self.meta = self._read_meta()  # what another writer left, not what this object saw earlier
            self._tidy()
            yield self
        finally:
            fh.close()  # closing releases the lock

    def _tidy(self) -> None:
        """Delete chunk files that meta.json does not list (left by a write that was cut off)."""
        keep = {c["file"] for cs in self.meta.get("chunks", {}).values() for c in cs} | set(self.meta.get("trash", []))
        for cid in set(self.meta["channels"].values()):
            folder = self.root / cid
            if folder.is_dir():
                for f in folder.iterdir():
                    if _CHUNK_NAME.match(f.name) and f"{cid}/{f.name}" not in keep:
                        f.unlink(missing_ok=True)

    def configure(self, cfg: PilotConfig) -> None:
        for k in ("name", "units", "status", "numeric", "limits", "groups", "known_events", "event_notes", "unusual", "unchanged",
                  "operating", "keep_data"):
            self.meta[k] = getattr(cfg, k)
        self.save()

    def save(self) -> None:
        if self._fresh:  # side by side: the disk then takes many of them at once
            with ThreadPoolExecutor(min(16, len(self._fresh))) as pool:
                list(pool.map(self._to_disk, self._fresh))
            self._fresh = []
        write_text(self._meta_path, json.dumps(self.meta, indent=1, default=str))

    def _to_disk(self, file: str) -> None:
        def sync():
            with open(self.root / file, "rb+") as fh:  # Windows wants a file that is open for writing
                to_disk(fh)

        try:
            when_free(sync)
        except FileNotFoundError:
            pass  # merged into another chunk in the same write

    def append(self, batch: dict[str, pd.Series]) -> int:
        """Add samples; returns how many timestamps are new."""
        new, replaced, cut = 0, [], self.cut()
        for name, s in batch.items():
            if cut is not None:  # an old file read again must not bring back what prune() deleted
                s = s[pd.DatetimeIndex(s.index) >= cut]
            # samples of one channel that share a timestamp: only the last is kept, so count them
            self.same_time += int(pd.Index(s.index[~pd.isna(s.to_numpy())]).duplicated().sum())
            df = split_values(s)
            if df.empty:
                continue
            first = df["timestamp"].iloc[0]
            self.earliest = first if self.earliest is None else min(self.earliest, first)
            cid = self.meta["channels"].setdefault(name, f"c{len(self.meta['channels']) + 1:05d}")
            added, gone = self._merge(name, cid, df)
            new += added
            replaced += gone
        doomed = self.meta.get("trash", [])
        self.meta["trash"] = replaced  # deleted by the next write, so that readers of the last meta.json finish
        self.save()
        left = [f for f in doomed if not self._delete(f)]
        if left:  # Windows refuses to delete a file that a reader has open: try again next time
            self.meta["trash"] = replaced + left
            self.save()
        return new

    def cut(self) -> pd.Timestamp | None:
        """
        With ``keep_data`` in the mapping file, the time before which samples are no longer kept; else None.

        Counted back from the newest sample, so that an archive that ended years ago is not deleted for its age, but
        from this computer's clock if that is earlier: one sample dated 2099 must not delete everything.
        """
        keep, last = self.meta.get("keep_data"), self.last_time()
        if not keep or last is None:
            return None
        return min(last, pd.Timestamp.now(tz="UTC").tz_localize(None)) - pd.Timedelta(keep)

    def prune(self) -> int:
        """
        Delete the chunks that lie wholly before ``cut()``; how many samples that were.

        Whole files only, so up to a chunk more than asked for stays, and nothing is rewritten. Each channel keeps its
        last chunk. As in ``append``, the files go at the next write, so that a reader of the last meta.json can finish.
        """
        cut = self.cut()
        if cut is None:
            return 0
        gone = []
        for name, chunks in self.meta["chunks"].items():
            n = min(bisect.bisect_left([c["last"] for c in chunks], _ns(cut)), max(len(chunks) - 1, 0))
            if n:
                gone += chunks[:n]
                self.meta["chunks"][name] = chunks[n:]
        if gone:
            self.meta["trash"] = self.meta.get("trash", []) + [c["file"] for c in gone]
            self.save()
        return sum(c["rows"] for c in gone)

    def _merge(self, name: str, cid: str, df: pd.DataFrame) -> tuple[int, list[str]]:
        """Merge sorted, de-duplicated samples into the channel's chunks; (new timestamps, files replaced)."""
        chunks = self.meta["chunks"].setdefault(name, [])
        if self.arrived is not None:
            self.arrived.prior.setdefault(name, list(chunks))  # chunk entries are replaced, never changed in place
        lo, hi = _ns(df["timestamp"].iloc[0]), _ns(df["timestamp"].iloc[-1])
        i = bisect.bisect_left([c["last"] for c in chunks], lo)  # first chunk that ends at or after lo
        j = i
        while j < len(chunks) and chunks[j]["first"] <= hi:
            j += 1
        if i == j:  # the samples fall between chunks (or after the last): join a small neighbour with room
            # (a big one would make every live round rewrite up to CHUNK_ROWS rows per channel; _compact merges
            # the small chunks later)
            if i > 0 and chunks[i - 1]["rows"] < TAIL_ROWS and chunks[i - 1]["rows"] + len(df) <= CHUNK_ROWS:
                i -= 1
            elif i < len(chunks) and chunks[i]["rows"] < TAIL_ROWS and chunks[i]["rows"] + len(df) <= CHUNK_ROWS:
                j += 1
        run = chunks[i:j]
        if run:
            old = self._read([c["file"] for c in run])
            if self.arrived is not None:
                self.arrived.add(name, changed(old, df))
            if old.empty or old["timestamp"].iloc[-1] < df["timestamp"].iloc[0]:  # after them, as in a live round
                df = pd.concat([old, df], ignore_index=True)
            else:
                df = (pd.concat([old, df], ignore_index=True).sort_values("timestamp", kind="stable")
                      .drop_duplicates("timestamp", keep="last"))
        elif self.arrived is not None:
            self.arrived.add(name, df)
        added = len(df) - sum(c["rows"] for c in run)
        chunks[i:j] = self._write_pieces(cid, df)
        return added, [c["file"] for c in run] + self._compact(cid, chunks)

    def _write_pieces(self, cid: str, df: pd.DataFrame) -> list[dict]:
        """
        Write sorted samples as chunks of at most CHUNK_ROWS rows (each over half of that if there are more).

        A sample with a wrong date, 1970 or 2099, goes to a chunk of its own. In one with the live samples, that chunk would
        stay the one that every round has to rewrite, however large it grows.
        """
        t, runs = df["timestamp"].to_numpy(), [np.arange(len(df))]
        if len(t) and t[-1] - t[0] > APART.to_timedelta64():
            runs = np.split(runs[0], np.flatnonzero(np.diff(t) > APART.to_timedelta64()) + 1)
        pieces = [p for run in runs for p in np.array_split(run, -(-len(run) // CHUNK_ROWS))]
        return [self._write_chunk(cid, df.iloc[p[0]:p[-1] + 1]) for p in pieces]

    def _compact(self, cid: str, chunks: list[dict]) -> list[str]:
        """
        Merge each run of two or more neighbouring chunks under half of CHUNK_ROWS that together hold CHUNK_ROWS
        rows (or are more than MAX_RUN) into fewer, larger ones; the files replaced. New samples go to a small
        last chunk, so without this a channel would gather a small file for every TAIL_ROWS rows.
        """
        gone, k = [], 0
        while k < len(chunks):
            e = k
            while e < len(chunks) and chunks[e]["rows"] < CHUNK_ROWS // 2:
                e += 1
            run = chunks[k:e]
            if len(run) >= 2 and (sum(c["rows"] for c in run) >= CHUNK_ROWS or len(run) > MAX_RUN):
                new = self._write_pieces(cid, self._read([c["file"] for c in run]))
                chunks[k:e] = new
                gone += [c["file"] for c in run]
                k += len(new)
            else:
                k = max(e, k + 1)
        return gone

    def _write_chunk(self, cid: str, df: pd.DataFrame) -> dict:
        n = self.meta["next_file"]
        self.meta["next_file"] = n + 1
        file = f"{cid}/{n:06d}.parquet"
        path = self.root / file
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        replace(tmp, path)
        self._fresh.append(file)
        return {"file": file, **figures(df)}

    def _delete(self, file: str) -> bool:
        try:
            (self.root / file).unlink(missing_ok=True)
        except OSError:
            return False
        return True

    # -- reading ------------------------------------------------------------- #

    @property
    def channels(self) -> list[str]:
        return sorted(self.meta["channels"])

    def chunks(self, name: str, start=None, end=None) -> list[dict]:
        """The channel's chunks (in time order) that hold samples between start and end (both included)."""
        if name not in self.meta["channels"]:
            raise PilotError(f"no channel {name!r} in the store")
        return _span(self.meta["chunks"].get(name, []), start, end)

    def _read(self, files: list[str], columns: list[str] | None = None) -> pd.DataFrame:
        if not files:
            return _empty() if columns is None else _empty()[columns]
        import pyarrow as pa
        import pyarrow.parquet as pq

        def one(f):
            try:
                return pq.read_table(self.root / f, columns=columns)
            except pa.ArrowInvalid as e:
                raise PilotError(f"{self.root / f} is damaged and cannot be read. {RESTORE}") from e

        if len(files) == 1:
            tables = [one(files[0])]
        else:  # Arrow reads without holding Python's lock, so files are read side by side, in order
            with ThreadPoolExecutor(min(8, len(files))) as pool:
                tables = list(pool.map(one, files))
        table = tables[0] if len(tables) == 1 else pa.concat_tables(tables, promote_options="permissive")
        return table.to_pandas(types_mapper=lambda t: TEXT if pa.types.is_string(t) or pa.types.is_large_string(t)
                               else None)

    def frame(self, name: str, start=None, end=None, columns: list[str] | None = None) -> pd.DataFrame:
        """The channel's samples (timestamp, value, text), all of them or those between start and end."""
        def read():
            df = self._read([c["file"] for c in self.chunks(name, start, end)], columns)
            return df if start is None and end is None else _between(df, start, end)

        return self._retry(read)

    def kind(self, name: str) -> str:
        """'numeric' or 'status', decided on all of the channel's samples (and the mapping file)."""
        if name in self.meta["status"]:
            return "status"
        if name in self.meta["numeric"]:
            return "numeric"
        cs = self.meta["chunks"].get(name, [])
        rows = sum(c["rows"] for c in cs)
        return "numeric" if rows and sum(c["numbers"] for c in cs) / rows >= NUMERIC_SHARE else "status"

    def load(self, name: str, start=None, end=None) -> tuple[str, pd.Series]:
        """('numeric', floats) or ('status', words), indexed by naive-UTC time; all, or between start and end."""
        kind = self.kind(name)
        # numbers: the words are not needed, and turning them into Python objects is the slow part
        df = self.frame(name, start, end, ["timestamp", "value"] if kind == "numeric" else None)
        return kind, as_series(df, kind, name)

    def summary(self, name: str, start=None, end=None, chunks: list[dict] | None = None) -> dict:
        """
        rows, numbers, min, max and states (None if more than STATE_CAP) of the samples between start and end.

        Chunks that lie inside the span answer from meta.json; only the chunks that an end cuts are read.
        ``chunks``: answer from these (``Arrivals.prior``) instead of the channel's chunks now.
        """
        return combine(self.parts(name, start, end, chunks))

    def parts(self, name: str, start=None, end=None, chunks: list[dict] | None = None) -> list[dict]:
        """What ``summary`` adds up: the figures of each chunk with samples between start and end, with its ``file``; ``cut``: only a
        part of the file lies between them."""
        lo = _ns(start) if start is not None else None
        hi = _ns(end) if end is not None else None

        def read():
            inside, cut = [], []
            for c in self.chunks(name, start, end) if chunks is None else _span(chunks, start, end):
                full = (lo is None or c["first"] >= lo) and (hi is None or c["last"] <= hi)
                (inside if full else cut).append(c)
            parts = list(inside)
            for c in cut:
                cols = ["timestamp", "value"] if c["numbers"] == c["rows"] else None  # no words in it
                parts.append({"file": c["file"], "cut": True, **figures(_between(self._read([c["file"]], cols), start, end))})
            return parts

        return self._retry(read)

    def latest(self, t: pd.Timestamp) -> dict[str, pd.Timestamp]:
        """
        Each channel's newest sample at the time ``t``, without those dated more than AHEAD after it: one sample from
        2099 must not make a store look up to date for the next 70 years. A store whose samples mostly lie ahead, such as one
        of a simulated mission, is taken at its word. So is a channel that has no others.
        """
        limit, rows, ahead, out = _ns(t + AHEAD), 0, 0, {}
        for name, cs in self.meta["chunks"].items():
            for k in range(len(cs) - 1, -1, -1):
                if cs[k]["last"] <= limit:
                    out[name] = pd.Timestamp(cs[k]["last"])
                    rows += sum(c["rows"] for c in cs[:k + 1])
                    break
                n, last = (0, None) if cs[k]["first"] > limit else self._until(cs[k], limit)
                ahead += cs[k]["rows"] - n
                if last is not None:
                    out[name] = last
                    rows += n + sum(c["rows"] for c in cs[:k])
                    break
        every = {name: pd.Timestamp(cs[-1]["last"]) for name, cs in self.meta["chunks"].items() if cs}
        return every if ahead > rows else {**every, **out}

    def _until(self, chunk: dict, limit: int) -> tuple[int, pd.Timestamp | None]:
        """(how many samples of the chunk are not after ``limit``, the last of them)."""
        t = self._retry(lambda: self._read([chunk["file"]], ["timestamp"]))["timestamp"]
        n = int(t.searchsorted(pd.Timestamp(limit), "right"))
        return n, pd.Timestamp(t.iloc[n - 1]) if n else None

    def newest(self, t: pd.Timestamp) -> pd.Timestamp | None:
        """The newest sample at the time ``t`` (``latest``). Channels ahead of the clock do not count while most are not."""
        last = list(self.latest(t).values())
        right = [x for x in last if x <= t + SKEW]
        return max(right if 2 * len(right) >= len(last) else last, default=None)

    def last_time(self) -> pd.Timestamp | None:
        t = [cs[-1]["last"] for cs in self.meta["chunks"].values() if cs]
        return pd.Timestamp(max(t)) if t else None
