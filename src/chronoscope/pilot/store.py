"""
Telemetry store: one Parquet file per channel (timestamp, value, text) and a meta.json.

``value`` is the sample as a number, ``text`` the original word when it is not one. A channel
is numeric if at least 99% of its samples are numbers, otherwise a status channel, unless the
mapping file says. New samples replace old ones with the same timestamp.

One process writes a store at a time (``Store.writer``); any number may read it meanwhile, because
every file is replaced in one step.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError

NUMERIC_SHARE = 0.99
LOCK_FILE = "writer.lock"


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
    df = pd.DataFrame({"timestamp": pd.DatetimeIndex(s.index).as_unit("ns"), "value": value,
                       "text": pd.array(text, dtype="string")})
    df = df[~np.isinf(df["value"]) & ~(df["value"].isna() & df["text"].fillna("").eq("")) & df["timestamp"].notna()]
    return df.sort_values("timestamp", kind="stable").drop_duplicates("timestamp", keep="last")


class Store:
    def __init__(self, root: str | Path, create: bool = False) -> None:
        self.root = Path(root)
        self.same_time = 0  # samples dropped by append() because their channel already had that timestamp
        self._meta_path = self.root / "meta.json"
        if self._meta_path.exists():
            self.meta = json.loads(self._meta_path.read_text(encoding="utf-8"))
        elif create:
            self.root.mkdir(parents=True, exist_ok=True)
            self.meta = {"name": self.root.name, "channels": {}, "files": {}, "units": {}, "status": [],
                         "numeric": [], "limits": {}, "known_events": []}
        else:
            raise PilotError(f"no telemetry store at {self.root}; run 'pilot ingest' first")

    # -- writing ------------------------------------------------------------- #

    @contextmanager
    def writer(self):
        """
        Hold the store for writing, for one ``pilot ingest`` or ``pilot watch``.

        Two writers would each rewrite a channel's file from what they had read, and the samples of one
        could be lost without a word, so a second writer is refused. Readers (rank, report, fleet,
        package) need no lock. The lock ends with the process, so a crash never leaves the store locked.
        """
        fh = open(self.root / LOCK_FILE, "a+b")
        if not _try_lock(fh):
            fh.close()
            raise PilotError(f"another 'pilot watch' or 'pilot ingest' is writing {self.root}; stop it first "
                             "(one writer per store; reports, ranks and the fleet view may run meanwhile)")
        try:
            yield self
        finally:
            fh.close()  # closing releases the lock

    def configure(self, cfg: PilotConfig) -> None:
        for k in ("name", "units", "status", "numeric", "limits", "groups", "known_events"):
            self.meta[k] = getattr(cfg, k)
        self.save()

    def save(self) -> None:
        tmp = self._meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.meta, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, self._meta_path)

    def append(self, batch: dict[str, pd.Series]) -> int:
        """Add samples; returns how many timestamps are new."""
        new = 0
        for name, s in batch.items():
            # samples of one channel that share a timestamp: only the last is kept, so count them
            self.same_time += int(pd.Index(s.index[~pd.isna(s.to_numpy())]).duplicated().sum())
            df = split_values(s)
            if df.empty:
                continue
            fname = self.meta["channels"].setdefault(name, f"c{len(self.meta['channels']) + 1:05d}.parquet")
            path = self.root / fname
            before = 0
            if path.exists():
                old = pd.read_parquet(path)
                before = len(old)
                df = (pd.concat([old, df]).sort_values("timestamp", kind="stable")
                      .drop_duplicates("timestamp", keep="last"))
            tmp = path.with_suffix(".tmp")
            df.to_parquet(tmp, index=False)
            os.replace(tmp, path)
            new += len(df) - before
        self.save()
        return new

    # -- reading ------------------------------------------------------------- #

    @property
    def channels(self) -> list[str]:
        return sorted(self.meta["channels"])

    def frame(self, name: str) -> pd.DataFrame:
        if name not in self.meta["channels"]:
            raise PilotError(f"no channel {name!r} in the store")
        return pd.read_parquet(self.root / self.meta["channels"][name])

    def load(self, name: str) -> tuple[str, pd.Series]:
        """('numeric', floats) or ('status', words), indexed by naive-UTC time."""
        df = self.frame(name)
        num = df["value"].notna()
        kind = ("status" if name in self.meta["status"] else
                "numeric" if name in self.meta["numeric"] or num.mean() >= NUMERIC_SHARE else "status")
        idx = pd.DatetimeIndex(df["timestamp"])
        if kind == "numeric":
            return kind, pd.Series(df["value"].to_numpy(dtype=float), index=idx, name=name)[num.to_numpy()]
        words = [t if isinstance(t, str) else f"{v:.15g}" for t, v in zip(df["text"], df["value"])]
        return kind, pd.Series(words, index=idx, name=name, dtype=object)

    def last_time(self) -> pd.Timestamp | None:
        t = [pd.read_parquet(self.root / f, columns=["timestamp"])["timestamp"].max()
             for f in self.meta["channels"].values()]
        return max(t) if t else None
