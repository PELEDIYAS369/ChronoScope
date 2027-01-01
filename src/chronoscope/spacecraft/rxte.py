"""RXTE, NASA's X-ray satellite of 1995 to 2012, as test data of EXP-077: what its team wrote down, and its housekeeping. Not used by the product.

Sources: "XTE Big Events" and "RXTE Data Anomalies" (heasarc.gsfc.nasa.gov/docs/xte/whatsnew/big.html and /docs/xte/anomalies.html), and the
housekeeping of every observation in the public archive (bucket nasa-heasarc, xte/data/archive).
"""

from __future__ import annotations

import gzip
import re
import threading
import time
import urllib.parse
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import space_alerts as whole

ZERO = pd.Timestamp("1994-01-01").timestamp()  # its clock starts here; it runs about a minute ahead of UT, which is left out
BUCKET, ARCHIVE = "https://nasa-heasarc.s3.amazonaws.com/", "xte/data/archive/"
DAY = 96

# Something on board stopped, went wrong or was upset, in UT. Without a time in the source, the whole day; without an end, a day.
TROUBLES = """
1996-06-28 02:26|1996-06-29 02:00|X-ray cluster A, commanding upset
1996-07-31 00:00|1996-08-01 00:00|X-ray cluster A stayed idle
1996-08-09 00:00|1996-08-10 00:00|X-ray cluster A stayed idle
1996-09-22 10:48|1996-09-23 03:55|safe hold, computer and attitude electronics out of touch
1996-10-01 00:00|1996-10-02 00:00|event analyser 1 turned off
1996-10-18 00:00|1996-10-19 00:00|X-ray cluster A, detector 1 went out
1996-11-04 00:00|1996-11-06 00:00|event analyser 1 going on and off
1996-11-16 00:00|1996-11-18 00:00|event analyser 3 did not come on
1996-11-28 03:06|1996-11-28 03:26|event analyser 3 stayed idle
1997-01-14 19:55|1997-01-15 14:28|safe hold
1997-01-24 09:49|1997-01-25 09:49|upset started event analyser 1
1997-03-01 00:00|1997-03-02 00:00|X-ray cluster A stayed off
1997-03-22 00:00|1997-03-23 00:00|X-ray cluster B stuck in diagnostic mode
1997-03-30 00:00|1997-03-31 00:00|both X-ray clusters stuck in diagnostic mode
1997-04-28 00:00|1997-04-29 00:00|X-ray cluster A stuck in diagnostic mode
1997-05-04 00:00|1997-05-05 00:00|X-ray clusters stuck in diagnostic mode
1997-05-15 00:00|1997-05-16 00:00|all five counters tripped off; X-ray cluster A stuck in diagnostic mode
1997-05-28 00:00|1997-05-29 00:00|both X-ray clusters left in diagnostic mode
1997-05-31 01:49|1997-06-02 22:48|solar array turned wrongly, no slews
1997-09-06 00:00|1997-09-07 00:00|safe hold
1997-09-22 07:58|1997-09-23 02:30|safe hold, attitude computer started anew
1998-10-16 00:00|1998-10-20 00:00|upset of the spacecraft computer, safe hold
1999-03-09 00:00|1999-03-11 00:00|counter 2, four breakdowns
1999-03-14 07:00|1999-03-18 18:00|recorder, faulty memory card
1999-09-01 01:55|1999-09-02 00:00|transmitter failed
2000-05-12 01:06|2000-05-13 01:06|counter 0 lost its propane
2000-09-06 16:00|2000-09-13 15:40|star trackers did not lock
2001-11-25 00:00|2001-11-26 00:00|attitude control anomaly, no slews
2003-03-31 17:21|2003-04-01 22:39|X-ray cluster A, upset of its telemetry
2004-12-13 00:00|2005-01-14 18:37|X-ray cluster A stopped rocking
2005-12-12 01:26|2006-01-04 22:40|X-ray cluster A stopped rocking
2006-01-25 10:00|2006-01-27 21:02|X-ray cluster A stopped rocking
2006-01-31 01:26|2006-01-31 15:50|X-ray cluster A stopped rocking
2006-02-14 08:15|2006-02-14 21:27|X-ray cluster A stopped rocking
2006-02-16 21:34|2006-02-17 00:23|X-ray cluster A stopped rocking
2006-02-22 22:16|2006-02-24 00:19|X-ray cluster A stopped rocking
2006-02-25 16:17|2006-02-27 19:01|X-ray cluster A stopped rocking
2006-03-06 13:21|2006-03-06 15:59|X-ray cluster A stopped rocking
2006-03-07 15:18|2006-03-07 16:14|X-ray cluster A stopped rocking
2006-03-09 17:34|2006-03-09 19:50|X-ray cluster A stopped rocking
2006-03-14 20:14|2006-03-15 20:14|X-ray cluster A stopped rocking
2006-05-22 11:01|2006-05-23 11:01|X-ray cluster A started by itself and froze
2006-12-25 12:56|2006-12-28 20:29|counter 1 lost its propane
2009-12-14 16:10|2009-12-15 16:10|X-ray cluster B stopped rocking
"""
# Neither right nor wrong: planned work, mistakes of people (commands, schedules, the ground), and data lost for a reason that is not given.
NEITHER = """
1996-03-25 00:00|1996-03-26 00:00
1996-04-15 00:00|1996-04-16 00:00
1996-05-03 00:00|1996-05-04 00:00
1996-07-28 00:00|1996-07-29 00:00
1996-11-01 00:00|1996-11-02 00:00
1996-11-26 00:00|1996-11-27 00:00
1997-01-05 00:00|1997-01-06 00:00
1997-01-31 00:00|1997-02-01 00:00
1997-02-17 00:00|1997-02-18 00:00
1997-02-27 00:00|1997-02-28 00:00
1997-05-22 00:00|1997-05-23 00:00
1997-06-19 00:00|1997-06-20 00:00
1997-08-07 00:00|1997-08-09 00:00
1997-10-03 00:00|1997-10-04 00:00
1998-02-13 20:45|1998-02-13 21:43
1998-04-22 15:35|1998-04-22 17:30
1998-09-21 00:00|1998-09-22 00:00
1998-10-20 00:00|1998-11-06 00:00
1999-01-06 00:00|1999-01-07 00:00
1999-03-22 16:30|1999-03-25 07:39
1999-03-31 00:00|1999-04-01 00:00
1999-07-30 00:00|1999-07-30 07:20
1999-09-08 00:00|1999-09-10 00:00
1999-09-13 13:44|1999-09-14 00:00
2000-01-24 00:00|2000-01-25 00:00
2000-03-05 00:00|2000-03-06 00:00
2001-05-17 00:00|2001-05-17 13:38
2004-07-25 00:00|2004-07-26 00:00
2006-07-13 16:48|2006-07-14 00:00
2010-01-01 00:00|2010-02-01 00:00
"""

# --------------------------------------------------------------------------- #
# Its housekeeping
# --------------------------------------------------------------------------- #

# The five counters, both X-ray clusters (state, temperatures), event analysers, attitude electronics, modes of the attitude computer, instrument
# power, temperatures, spacecraft power and transmitters. Chosen by the names of the tables and columns alone.
FILES = "FH5a FH5b FH5c FH5d FH5e FH53 FH59 FHfd FHfe FH2e FH2f FHe4 FHde FH18 FHc6 FHc8 FH24 FH7b FHce FH26".split()
WANTED = re.compile("/(" + "|".join(FILES) + r")_[0-9a-f]+-[0-9a-f]+(\.gz)?$")
COUNTS = re.compile(r"^(IDF|Seq|ct[A-Z]|sum|ssqr|sgt|ev[A-Z2]|ID_|hrmval|c[12]count|sequence)")  # photons and packets, not states
VALUES = re.compile(r"^(hvXE|prsXE|hvPR|prsPR|tmpRIF|tmpHVPS|vdp5|vap12|tmpD\d|tmpStrct1|tmpCeu|tmpMse|v37Pme|vp5D0|ampsLvps[AB]|vp10Mse|vp5Mse|angleApMod|AEARW\d(TORQ|MOM)"
                    r"|AEAINTPOS[XYZ]|HAC\dPS[VI]|WAP\w+|XA\d\w+|EA\w+MON|GA\w+MON)$")
WARM = ("FHc8", "FH26")  # tables of temperatures: every measured value
FEW, STEP = 8, 97

SIZE = {"L": 1, "B": 1, "I": 2, "J": 4, "K": 8, "E": 4, "D": 8, "A": 1, "C": 8, "M": 16, "P": 8, "Q": 16}
KIND = {"B": "u1", "I": ">i2", "J": ">i4", "K": ">i8", "E": ">f4", "D": ">f8", "L": "u1"}
_own = threading.local()


def web(url: str) -> bytes:
    import requests  # only needed for the download

    for k in range(7):
        try:
            if not hasattr(_own, "session"):
                _own.session = requests.Session()
            r = _own.session.get(url, timeout=60)
            if r.status_code == 200:
                return r.content
            raise OSError(r.status_code)
        except (OSError, requests.RequestException):
            if k == 6:
                raise
            _own.__dict__.pop("session", None)
            time.sleep(2 ** k)
    raise AssertionError


def listing(prefix: str, deep: bool = False) -> list[str]:
    out, more = [], ""
    while True:
        x = web(f"{BUCKET}?list-type=2&prefix={prefix}{'' if deep else '&delimiter=/'}{more}").decode()
        out += re.findall("<Key>([^<]+)</Key>", x) if deep else re.findall("<CommonPrefixes><Prefix>([^<]+)", x)
        found = re.search("<NextContinuationToken>([^<]+)", x)
        if not found:
            return out
        more = "&continuation-token=" + urllib.parse.quote(found[1], safe="")


class Table:
    """One binary table of a FITS file. Reading only what is needed takes half the time of a general reader."""

    def __init__(self, head: dict[str, str], raw: bytes, at: int) -> None:
        self.name, self.n, width = head.get("EXTNAME", ""), int(head["NAXIS2"]), int(head["NAXIS1"])
        self.columns: dict[str, tuple[str, int, int, int]] = {}
        o = 0
        for i in range(1, int(head["TFIELDS"]) + 1):
            f = re.match(r"(\d*)([A-Z])", head[f"TFORM{i}"])
            assert f
            r = int(f[1] or 1)
            size = (r + 7) // 8 if f[2] == "X" else r * SIZE[f[2]]
            self.columns[head.get(f"TTYPE{i}", str(i))] = (f[2], r, o, size)
            o += size
        self.data = np.frombuffer(raw, np.uint8, self.n * width, at).reshape(self.n, width)

    def raw(self, c: str) -> np.ndarray:
        kind, r, o, size = self.columns[c]
        q = np.ascontiguousarray(self.data[:, o:o + size])
        return np.unpackbits(q, axis=1)[:, :r] if kind == "X" else q.view(KIND[kind]).reshape(self.n, r)


def tables(raw: bytes) -> Iterator[Table]:
    p = 0
    while p < len(raw):
        head: dict[str, str] = {}
        ended = False
        while not ended and p < len(raw):
            block = raw[p:p + 2880].decode("latin1")
            p += 2880
            for card in (block[i:i + 80] for i in range(0, 2880, 80)):
                if card.startswith("END") and not card[3:].strip():
                    ended = True
                    break
                if card[8:10] == "= ":
                    text = re.match(r"\s*'((?:[^']|'')*)'", card[10:])
                    head.setdefault(card[:8].strip(), text[1].strip() if text else card[10:].split("/")[0].strip())
        if "NAXIS" not in head:
            return
        n = abs(int(head["BITPIX"])) // 8 if int(head["NAXIS"]) else 0
        for i in range(1, int(head["NAXIS"]) + 1):
            n *= int(head[f"NAXIS{i}"])
        if head.get("XTENSION") == "BINTABLE" and int(head["NAXIS2"]):
            yield Table(head, raw, p)
        p += (n + int(head.get("PCOUNT", 0)) + 2879) // 2880 * 2880


def runs(b: np.ndarray, x: np.ndarray, few: int = FEW) -> list[list[tuple[int, int, int]] | None]:
    """States of whole-number columns as (value, first, last quarter of an hour); None for a column with more than ``few`` values. ``b`` is sorted."""
    u, at = np.unique(b, return_inverse=True)
    i = np.r_[0, np.flatnonzero(np.diff(b)) + 1]
    lo, hi = np.minimum.reduceat(x, i), np.maximum.reduceat(x, i)
    flat = (lo == hi).all(0) & (lo == lo[0]).all(0)
    out: list[list[tuple[int, int, int]] | None] = []
    for c in range(x.shape[1]):
        if flat[c]:
            out.append([(int(lo[0, c]), int(u[0]), int(u[-1]))])
            continue
        values = np.unique(x[::STEP, c] if len(x) > 4000 else x[:, c])
        if len(values) <= few and len(x) > 4000:
            values = np.unique(x[:, c])
        if len(values) > few:
            out.append(None)
            continue
        r: list[tuple[int, int, int]] = []
        for q in values.tolist():
            k = np.unique(at[x[:, c] == q])
            cut = np.flatnonzero(np.diff(k) > 1)
            r += [(int(q), int(u[f]), int(u[e])) for f, e in zip(np.r_[k[0], k[cut + 1]], np.r_[k[cut], k[-1]])]
        out.append(r)
    return out


def _states(e: Table, tag: str, t: np.ndarray) -> tuple[np.ndarray, list[str], list[list[tuple[int, int, int]] | None]] | None:
    ok = np.isfinite(t) & (t > 0)
    o = np.flatnonzero(ok)[np.argsort(t[ok], kind="stable")]
    if not len(o):
        return None
    b, cols, names = np.floor(t[o] / 900).astype(np.int64), [], []
    for c, (kind, r, _, _) in e.columns.items():
        if kind not in "LXBIJKED" or not 0 < r <= 64 or c == "Time" or re.search("TIME|HEADER|QUALITY|CAL$", c) or COUNTS.search(c):
            continue
        x = e.raw(c)[o]
        if kind in "ED":
            x = np.where(np.isfinite(x), x, -999.0)
            if np.abs(x).max() > 2 ** 31 or (x != np.round(x)).any():
                continue
        cols.append(x.astype(np.int64))
        names += [f"{tag}/{c}" + (f"#{k}" if r > 1 else "") for k in range(r)]
    return (np.unique(b), names, runs(b, np.concatenate(cols, 1))) if cols else None


def _measured(e: Table, tag: str, t: np.ndarray) -> tuple[np.ndarray, list[str], np.ndarray] | None:
    """Mean, lowest and highest value of every quarter of an hour."""
    ok = np.isfinite(t) & (t > 0)
    b = np.floor(np.where(ok, t, 0) / 900).astype(np.int64)
    o = np.argsort(b, kind="stable")
    o = o[ok[o]]
    names = [k for k, q in e.columns.items() if q[:2] == ("E", 1) and (tag in WARM or VALUES.match(k))]
    if not names or not len(o):
        return None
    u, i = np.unique(b[o], return_index=True)
    x = np.concatenate([e.raw(k) for k in names], 1).astype(np.float32)[o]
    good = np.isfinite(x) & (np.abs(x) < 1e30)
    n = np.add.reduceat(good.astype(np.float32), i)
    with np.errstate(all="ignore"):
        m = np.stack([np.add.reduceat(np.where(good, x, 0), i) / n, np.minimum.reduceat(np.where(good, x, np.inf), i), np.maximum.reduceat(np.where(good, x, -np.inf), i)])
    m[:, n == 0] = np.nan
    return u, names, m


def _observation(job: tuple[str, Path]) -> str:
    prefix, root = job
    o = prefix.strip("/").split("/")[-1]
    out = root / o[:5] / (o + ".npz")
    if out.exists():
        return ""
    names: list[str] = []
    rows, many, small = [], [], {}
    for key in listing(prefix, True):
        m = WANTED.search(key)
        if not m or key.count("/") != prefix.count("/") + 1:
            continue
        raw = web(BUCKET + key)
        for e in tables(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw):
            if e.name != "XTE_HK":
                continue
            t = e.raw("Time")[:, 0].astype(float)
            q, v = _states(e, m[1], t), _measured(e, m[1], t)
            if q:
                small["b:" + m[1]] = q[0]
                for name, r in zip(q[1], q[2]):
                    if r is None:
                        many.append(len(names))
                    else:
                        rows += [(len(names), *z) for z in r]
                    names.append(name)
            if v:
                small |= {"u:" + m[1]: v[0], "c:" + m[1]: np.array(v[1], "U"), "v:" + m[1]: v[2]}
    if not names:
        return f"no housekeeping {o}"
    out.parent.mkdir(exist_ok=True)
    part = out.with_suffix(".part")
    with part.open("wb") as h:
        np.savez_compressed(h, lab=np.array(names, "U"), rows=np.array(rows, np.int64).reshape(-1, 4), many=np.array(many, np.int32), **small)
    part.rename(out)
    return ""


def _several(jobs: list[tuple[str, Path]]) -> list[str]:
    with ThreadPoolExecutor(12) as threads:
        return list(threads.map(_observation, jobs))


def get(root: Path, workers: int = 5) -> None:
    """Pointed observations only, not the slews between them, which have folders of their own."""
    (root / "rxte/obs").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(16) as threads:
        proposals = [p for q in threads.map(listing, [a for a in listing(ARCHIVE) if "/AO" in a]) for p in q]
        found = [o for q in threads.map(listing, proposals) for o in q]
    jobs = [(o, root / "rxte/obs") for o in found if o.rstrip("/")[-1].isdigit()]
    with ProcessPoolExecutor(workers) as pool:
        for n, _ in enumerate(pool.map(_several, [jobs[a:a + 240] for a in range(0, len(jobs), 240)]), 1):
            print(min(240 * n, len(jobs)), "of", len(jobs), flush=True)


def files(root: Path) -> list[Path]:
    return sorted((root / "rxte/obs").glob("*/*.npz"))


def _values(path: Path) -> list[tuple[list[str], np.ndarray, np.ndarray]]:
    with np.load(path) as z:
        return [([f"{k[2:]}/{c}" for c in z["c:" + k[2:]].tolist()], z["u:" + k[2:]], z[k]) for k in z.files if k.startswith("v:")]


def _columns(path: Path) -> list[str]:
    with np.load(path) as z:
        return [f"{k[2:]}/{c}" for k in z.files if k.startswith("c:") for c in z[k].tolist()]


def read(root: Path) -> tuple[pd.DataFrame, int]:
    return joined(files(root), ZERO, "1996-01-01", "2012-02-01")


def joined(paths: list[Path], zero: float, *span: str, workers: int = 3) -> tuple[pd.DataFrame, int]:
    """The measured values of all observations as one table, as in EXP-074 to EXP-076."""
    begin, end = (int((pd.Timestamp(q).timestamp() - zero) // 900) for q in span)
    with ProcessPoolExecutor(workers) as pool:
        chunk = min(64, 1 + len(paths) // 100)
        at = {k: i for i, k in enumerate(dict.fromkeys(k for names in pool.map(_columns, paths, chunksize=chunk) for k in names))}
        v = np.full((3, end - begin, len(at)), np.nan, np.float32)
        for p in pool.map(_values, paths, chunksize=chunk):
            for names, u, m in p:
                c = np.array([at[k] for k in names])
                ok, there = (u >= begin) & (u < end), np.isfinite(m[0])
                for i, q in enumerate(u.tolist()):
                    if ok[i]:  # two observations can share a quarter of an hour: the later one stays
                        v[:, q - begin, c[there[i]]] = m[:, i][:, there[i]]
    index = pd.DatetimeIndex(pd.to_datetime(zero + 900.0 * np.arange(begin, end), unit="s"))
    some = np.flatnonzero(np.isfinite(v[0]).any(1))
    v, index = v[:, some[0]:some[-1] + 1], index[some[0]:some[-1] + 1]
    return whole.prepare(v, list(at), index)
