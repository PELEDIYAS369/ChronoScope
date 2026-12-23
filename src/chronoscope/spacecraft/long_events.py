"""
EXP-052: problems that came back over days on real wind turbines, seen as a whole.

Kelmarsh (zenodo 16807551, practice) and Penmanshiel (zenodo 8253010, the test), CC BY 4.0, Cubico Sustainable Investments.
A problem = at least two forced stops for the same part, at most GAP apart, a day or more from the first to the last. Its
part is named by the stop log; is one of that part's sensors among the first three channels?

    python -m src.chronoscope.spacecraft.long_events fetch --farm K --out FOLDER     # only the averages that are needed
    python -m src.chronoscope.spacecraft.long_events run --farm K --data FOLDER --json k.json
    python -m src.chronoscope.spacecraft.long_events run --farm P --data FOLDER --json p.json  # the test, run once
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.eirsat import luck
from src.chronoscope.spacecraft.operating import _terms
from src.chronoscope.spacecraft.turbine_parts import distance, shipped

SEED = 52
STEP = pd.Timedelta(minutes=10)
DAY = pd.Timedelta(days=1)
GAP, HISTORY, LEAST_PAST = 3 * DAY, 365 * DAY, 60 * 144  # running samples before the start that an event needs
LEAST = 36  # running samples (6 h) that an event needs
RUNNING = 20.0  # kW; only samples of a turning turbine are compared
QUIET, HEALTHY = 7 * DAY, 3  # a healthy stretch keeps this far from every stop for a part; tries per event
SHARE, LEAD, CHANCE = 0.5, 3, 0.01
RECORD = {"K": "https://zenodo.org/records/16807551", "P": "https://zenodo.org/records/8253010"}
CONDITION = ("Power", "Nacelle ambient temperature")
RANKED = ("Wind speed", "Wind speed Sensor 1", "Wind speed Sensor 2", "Reactive power", "Apparent power",
          "Front bearing temperature", "Rear bearing temperature", "Rotor bearing temp", "Stator temperature 1", "Nacelle temperature",
          "Transformer temperature", "Transformer cell temperature", "Gear oil inlet temperature", "Gear oil temperature",
          "Gear oil inlet pressure", "Gear oil pump pressure", "Metal particle count", "Generator bearing front temperature",
          "Generator bearing rear temperature", "Temp. top box", "Hub temperature", "Ambient temperature (converter)", "CPU temperature",
          *(f"Temperature motor axis {i}" for i in (1, 2, 3)), *(f"Motor current axis {i}" for i in (1, 2, 3)),
          *(f"Blade angle (pitch position) {i}" for i in "ABC"), "Voltage L1 / U", "Voltage L2 / V", "Voltage L3 / W", "Grid voltage",
          "Current L1 / U", "Current L2 / V", "Current L3 / W", "Grid current", "Grid frequency", "Rotor speed", "Generator RPM",
          "Gearbox speed", "Drive train acceleration", "Tower Acceleration X", "Tower Acceleration y")
AXIS = {str(i): frozenset({f"Temperature motor axis {i}", f"Motor current axis {i}", f"Blade angle (pitch position) {'ABC'[i - 1]}"})
        for i in (1, 2, 3)}
PARTS = {"gear": frozenset({"Gear oil inlet temperature", "Gear oil temperature", "Gear oil inlet pressure", "Gear oil pump pressure",
                            "Metal particle count"}),
         "generator bearing": frozenset({"Generator bearing front temperature", "Generator bearing rear temperature"}),
         "wind sensor": frozenset({"Wind speed", "Wind speed Sensor 1", "Wind speed Sensor 2"}),
         "pitch": AXIS["1"] | AXIS["2"] | AXIS["3"]}
RIDGE, TOP = 0.1, 20.0
SCORES = ("given the others", "whole event", "whole event, load allowed for", "pilot rank, first day", "pilot rank, last day", "largest z-score")


def part(message: str, category: str) -> str | None:
    """The part that a stop message names, or None if it names none that has its own sensors."""
    m = message.lower()
    if "pitch" in category.lower():
        return "pitch"
    return "gear" if "gear" in m else "generator bearing" if "gen. bearing" in m else "wind sensor" if "anemometer" in m else None


def axis(message: str) -> str | None:
    found = re.search(r"(?:axis|pitch converter|limit switch) (\d)", message)
    return found[1] if found else None


def stops(logs: list[Path]) -> pd.DataFrame:
    """Every forced stop for a part: turbine, time, part, axis."""
    out = []
    for f in logs:
        d = pd.read_csv(f, skiprows=9)
        d = d[(d.Status == "Stop") & (d["IEC category"] == "Forced outage")]
        name = re.search(r"Status_(\w+?)_(\d+)_", f.name)
        cat = d["Service contract category"].fillna("")
        out.append(pd.DataFrame({"turbine": f"{name[1][0]}{int(name[2]):02d}", "at": pd.to_datetime(d["Timestamp start"]),
                                 "part": [part(m, c) for m, c in zip(d.Message, cat, strict=True)], "axis": [axis(m) for m in d.Message]}))
    return pd.concat(out).dropna(subset=["part"]).drop_duplicates().sort_values(["turbine", "part", "at"]).reset_index(drop=True)


def problems(s: pd.DataFrame) -> list[dict]:
    """Stops for the same part of a turbine that came back: at most GAP apart, a day or more from the first to the last."""
    out = []
    for (wt, p), g in s.groupby(["turbine", "part"]):
        for _, q in g.groupby((g["at"].diff() > GAP).cumsum()):
            if q["at"].iloc[-1] - q["at"].iloc[0] >= DAY:
                axes = set(q.axis.dropna())
                out.append({"turbine": wt, "part": p, "start": q["at"].iloc[0], "end": q["at"].iloc[-1], "stops": len(q),
                            "sensors": sorted(AXIS[axes.pop()] if len(axes) == 1 else PARTS[p])})
    return out


def _plain(column: str) -> str:
    """The name without the unit."""
    return re.sub(r" \([^()]*\)$", "", column)


def read(folder: Path, turbine: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """10-minute averages from HISTORY before ``start`` to ``end``, on a complete time grid."""
    lo = (start - HISTORY).ceil(STEP)
    have = [f for y in range(lo.year, end.year + 1) for f in sorted(folder.glob(f"{turbine}_{y}*.pkl"))]
    d = pd.concat([pd.read_pickle(f).dropna(how="all").rename(columns=_plain) for f in have])  # units are written differently over the years
    d = d.loc[~d.index.duplicated(), [c for c in (*CONDITION, *RANKED) if c in d]]
    return d.reindex(pd.date_range(max(lo, d.index.min()), end.floor(STEP), freq=STEP)).astype(float)


def given_the_others(v: np.ndarray, ok: np.ndarray, a: int, b: int) -> np.ndarray:
    """Per column: how far it was, over the whole event, from what all the other columns say it should read.

    Each column is predicted from the others by a ridge regression on the marked samples before ``a``. The score is the root
    mean square of what is left over in the event, in standard deviations of the same in the past."""
    past = ok.copy()
    past[a:] = False
    mean, sd = v[past].mean(0), v[past].std(0)
    live = sd > 1e-9
    z = (v[:b] - mean) / np.where(live, sd, 1.0) * live
    inverse = np.linalg.inv(np.cov(z[past[:b]].T) + RIDGE * np.eye(z.shape[1]))
    left = np.clip(z @ inverse / np.diag(inverse), -TOP, TOP)  # every such regression at once, from one inverse
    usual = left[past[:b]].std(0)
    now = np.sqrt((left[a:b][ok[a:b]] ** 2).mean(0))
    return np.where(live & (usual > 1e-9), now / np.maximum(usual, 1e-9), 0.0)


def scores(x: pd.DataFrame, start: pd.Timestamp) -> tuple[list[str], np.ndarray] | None:
    """(channels, scores in the order of SCORES) for the problem from ``start`` to the end of ``x``; None with too few samples."""
    a, b = int(x.index.searchsorted(start.floor(STEP))), len(x)
    ok = (x["Power"] > RUNNING).to_numpy() & x[CONDITION[1]].notna().to_numpy()
    if ok[:a].sum() < LEAST_PAST or ok[a:].sum() < LEAST:
        return None
    names = [c for c in RANKED if c in x and x[c][:a][ok[:a]].notna().mean() > 0.5]
    v, cond = x[names].ffill().fillna(0.0).to_numpy(), x[list(CONDITION)].ffill().fillna(0.0).to_numpy()
    past = ok.copy()
    past[a:] = False
    mean, sd = cond[past].mean(0), cond[past].std(0)
    terms = _terms(cond, mean, np.where(sd > 0, sd, 1.0))
    centred = v - v[past].mean(0)
    left = centred - terms @ np.linalg.lstsq(terms[past], centred[past], rcond=None)[0]
    spread = v[past].std(0)
    live = spread > 1e-9
    z = np.where(live, np.abs(centred[a:][ok[a:]]).max(0) / np.maximum(spread, 1e-9), 0.0)
    day = max(a, b - int(DAY / STEP))
    return names, np.stack([given_the_others(v, ok, a, b), distance(centred, ok, a, b) * live, distance(left, ok, a, b) * live,
                            shipped(v, ok, a, b, True), shipped(v, ok, day, b, True), z])


def _run(job: tuple[str, dict, list]) -> list[dict]:
    """The problem, and up to HEALTHY equally long stretches of the same turbine before it, far from every stop for a part."""
    folder, e, busy = job
    x = read(Path(folder), e["turbine"], e["start"], e["end"])
    n, out = e["end"] - e["start"], []
    rng = np.random.default_rng([SEED, *e["turbine"].encode(), int(e["start"].value // 10**9)])

    def one(start: pd.Timestamp, end: pd.Timestamp, healthy: bool) -> bool:
        got = scores(x.loc[:end], start)
        if got is None:
            return False
        names, s = got
        tie = rng.permutation(len(names))
        out.append({**e, "start": str(start), "end": str(end), "healthy": healthy, "channels": names,
                    "order": {m: [names[i] for i in np.lexsort((tie, -s[k]))] for k, m in enumerate(SCORES)}})
        return True

    if not one(e["start"], e["end"], False):
        return out
    first, last = x.index[0] + LEAST_PAST * STEP, e["start"] - QUIET - n
    done = 0
    for u in rng.random(200) if last > first else ():
        t = first + u * (last - first)
        if done < HEALTHY and not any(t - QUIET < q < t + n + QUIET for q in busy):
            done += one(t, t + n, True)
    return out


def summary(rows: list[dict]) -> dict:
    events, healthy = [r for r in rows if not r["healthy"]], [r for r in rows if r["healthy"]]
    out: dict = {"problems": len(events), "healthy": len(healthy), "scores": {}}
    hit = []
    for r in events:
        n, k = len(r["channels"]), len(set(r["sensors"]) & set(r["channels"]))
        hit.append(1 - comb(n - k, 3) / comb(n, 3))
    for m in SCORES:
        place = [min([i + 1 for i, c in enumerate(r["order"][m]) if c in r["sensors"]], default=99) for r in events]
        usual = [float(np.mean([bool(set(r["sensors"]) & set(h["order"][m][:3])) for h in healthy])) for r in events]
        right = sum(p <= 3 for p in place)
        by = {p: f"{sum(q <= 3 for q, r in zip(place, events, strict=True) if r['part'] == p)} of {sum(r['part'] == p for r in events)}"
              for p in sorted({r["part"] for r in events})}
        out["scores"][m] = {"right": right, "first": sum(p == 1 for p in place), "by part": by, "by random order": luck(hit, right),
                            "on healthy stretches": round(sum(usual), 1), "as often on healthy ones": luck(usual, right), "place": place}
    return out


def verdict(out: dict, main: str) -> dict:
    new, old = out["scores"][main], out["scores"]["pilot rank, last day"]["right"]
    marks = {"half right": new["right"] >= SHARE * out["problems"], "lead": new["right"] >= old + LEAD,
             "chance": new["by random order"] < CHANCE, "healthy": new["as often on healthy ones"] < CHANCE}
    return {"judged": main, "marks": marks, "verdict": "PASS" if all(marks.values()) else "FAIL"}


def _get(url: str, first: int, last: int) -> tuple[bytes, int]:
    """(bytes first to last of a file on a web server, its size)."""
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={first}-{last}"}), timeout=120) as r:
                return r.read(), int(r.headers["Content-Range"].split("/")[1])
        except OSError:
            if attempt == 4:
                raise
            time.sleep(5 * 2**attempt)
    raise AssertionError


class _Remote(io.RawIOBase):
    """A file on a web server, read in pieces; its last ``tail`` bytes, with the list of an archive's members, are read once."""

    def __init__(self, url: str, tail: int = 1 << 16) -> None:
        self.url, self.pos = url, 0
        self.size = _get(url, 0, 0)[1]
        self.start = max(0, self.size - tail)
        self.end = _get(url, self.start, self.size - 1)[0]

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, o: int, w: int = 0) -> int:
        self.pos = o if w == 0 else self.pos + o if w == 1 else self.size + o
        return self.pos

    def readinto(self, b) -> int:
        n = min(len(b), self.size - self.pos)
        if n <= 0:
            return 0
        k = self.pos - self.start
        d = self.end[k:k + n] if k >= 0 else _get(self.url, self.pos, self.pos + n - 1)[0]
        b[:len(d)] = d
        self.pos += len(d)
        return len(d)


def _lines(url: str, at: int, size: int) -> Iterator[bytes]:
    """The lines of one deflated member of an archive, got with a single request. From 2023 on most lines hold no value at all
    (gigabytes of them): those are left out while unpacking."""
    raw = _get(url, at, at + size + 4096)[0]
    skip = 30 + int.from_bytes(raw[26:28], "little") + int.from_bytes(raw[28:30], "little")
    unpack, rest = zlib.decompressobj(-15), b""
    for k in range(skip, skip + size, 1 << 18):
        *lines, rest = (rest + unpack.decompress(raw[k:min(k + (1 << 18), skip + size)])).split(b"\n")
        yield from (q + b"\n" for q in lines if q.count(b"NaN") < max(q.count(b",") - 12, 1))
    if rest:
        yield rest


def _table(job: tuple[tuple[str, int, int], Path]) -> str:
    where, to = job
    if not to.exists():
        lines = _lines(*where)
        first = next(q for q in lines if q.count(b",") > 50)
        head = next(csv.reader([first.decode()]))
        want = {_plain(c): c for c in head}
        d = pd.read_csv(io.BytesIO(first + b"".join(lines)), usecols=[head[0], *(want[c] for c in (*CONDITION, *RANKED) if c in want)])
        d.index = pd.to_datetime(d.pop(head[0]))
        part = to.with_suffix(".part")
        d.astype("float32").dropna(how="all").to_pickle(part)
        part.rename(to)
    return to.name


def fetch(record: str, farm: str, out: Path, find=problems) -> None:
    """The stop logs first; then the averages of the turbines and years that the problems in them (``find``) need."""
    out.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(record.replace("/records/", "/api/records/")) as r:
        urls = [f"{record}/files/{urllib.parse.quote(f['key'])}" for f in json.load(r)["files"] if "_SCADA_" in f["key"]]
    where: dict[tuple[str, int], list] = {}
    with ThreadPoolExecutor(6) as ex:
        lists = list(ex.map(lambda u: zipfile.ZipFile(_Remote(u)).infolist(), urls))
    for u, members in zip(urls, lists, strict=True):
        for i in members:
            m = re.fullmatch(r"(Status|Turbine_Data)_\w+?_(\d+)_((\d{4})-\d\d-\d\d)_[\w-]+\.csv", i.filename)
            if m and m[1] == "Status":
                if not (out / i.filename).exists():
                    (out / i.filename).write_bytes(b"".join(_lines(u, i.header_offset, i.compress_size)))
            elif m:
                where.setdefault((f"{farm}{int(m[2]):02d}", int(m[4])), []).append((m[3], (u, i.header_offset, i.compress_size)))
    need = {(e["turbine"], y) for e in find(stops(sorted(out.glob(f"Status_{'Kel' if farm == 'K' else 'Pen'}*.csv"))))
            for y in range(((e["start"] if "start" in e else e["at"][0]) - HISTORY).year, (e["end"] if "end" in e else e["at"][-1]).year + 1)}
    jobs = [(member, out / f"{wt}_{y}{'' if len(where[wt, y]) == 1 else '_' + day}.pkl")  # some years come in parts
            for wt, y in sorted(need) if (wt, y) in where for day, member in where[wt, y]]
    with ProcessPoolExecutor(4) as ex:
        for done in ex.map(_table, jobs):
            print(done, flush=True)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-052: which part kept failing?")
    p.add_argument("do", choices=("fetch", "run"))
    p.add_argument("--farm", required=True, choices=sorted(RECORD))
    p.add_argument("--out", "--data", dest="data", required=True, type=Path)
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.do == "fetch":
        return fetch(RECORD[a.farm], a.farm, a.data)
    if a.json is None or a.json.exists():
        p.error("--json must name a new file: the test is run once")
    s = stops(sorted(a.data.glob(f"Status_{'Kel' if a.farm == 'K' else 'Pen'}*.csv")))
    jobs = [(str(a.data), e, list(s["at"][s.turbine == e["turbine"]])) for e in problems(s)]
    with ProcessPoolExecutor(4) as ex:
        rows = [r for got in ex.map(_run, jobs) for r in got]
    out = {"in the log": len(jobs), **summary(rows)}
    out |= verdict(out, SCORES[0])
    a.json.write_text(json.dumps({**out, "rows": rows}, indent=1, default=str), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
