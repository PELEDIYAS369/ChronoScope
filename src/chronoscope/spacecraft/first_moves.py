"""
EXP-056: a channel that moves for the first time ever. EXP-055 held its score at ten times beyond its past; here it gets
its rarity and nothing on top (``plant_score(..., still=0)``): it never happened before, but how big it is says nothing.

Computers (zenodo 22942816, CC BY 4.0): Online Boutique and Sock Shop, recorded for about a week each, one value a
second, 300 faults each with the faulty service named. The channels are ordered by the first WINDOW seconds after the
fault, once against the 15 minutes before it (``short``) and once against everything before it (``long``).
Lathe (causRCA, zenodo 15876410, Apache 2.0): the control of a real vertical lathe, 100 faults of 19 kinds made with a
simulated machine on the real control, the wrong signal named. The past is 170 recordings of normal production.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import struct
import zipfile
import zlib
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from src.chronoscope.spacecraft import short_history as sh
from src.chronoscope.spacecraft.early_answer import Channel
from src.chronoscope.spacecraft.short_faults import plant_score
from src.chronoscope.spacecraft.still_channels import NO_SERVICE

WINDOW = 120  # seconds: the age of the early answer in live mode
SHORT = 900
RECOVERY = 300  # seconds after a fault that are not used as normal past
LONG = 86_400  # seconds of past that the long question needs
THIN = 10  # the long quartiles use every tenth sample
METHODS = ("new", "shipped", "z", "baro")
HARM = -0.05
TIES = 200


# --- reading -----------------------------------------------------------------

def members(path: Path) -> Iterator[tuple[str, bytes]]:
    """Every file of a zip archive in its order, without the list at its end: the published Sock Shop archive is cut off."""
    with open(path, "rb") as f:
        while (head := f.read(30))[:4] == b"PK\x03\x04" and len(head) == 30:
            (flags, method), size = struct.unpack("<HH", head[6:10]), struct.unpack("<I", head[18:22])[0]
            n, extra = struct.unpack("<HH", head[26:30])
            name = f.read(n).decode()
            f.read(extra)
            if name.endswith("/") and not flags & 8:
                continue
            if method == 0 and not flags & 8:
                yield name, f.read(size)
                continue
            z, out = zlib.decompressobj(-15), []
            while not z.eof:
                piece = f.read(1 << 16)
                if not piece:
                    return  # cut off inside this file
                out.append(z.decompress(piece))
            f.seek(-len(z.unused_data), 1)
            if flags & 8:  # sizes come after the data, with or without a signature
                mark = f.read(4) == b"PK\x07\x08"
                f.seek(12 if mark else 8, 1)
                if (ahead := f.read(4)) and ahead[:2] != b"PK":  # sizes of 8 bytes
                    f.seek(4, 1)
                else:
                    f.seek(-len(ahead), 1)
            yield name, b"".join(out)


def pieces(folder: Path, tag: str) -> Iterator[tuple[str, bytes]]:
    """The files of Online Boutique, saved as one range of the archive next to their places in it."""
    with open(folder / f"{tag}.bin", "rb") as f:
        for name, at, size, crc, method in json.loads((folder / f"{tag}.json").read_text()):
            f.seek(at)
            raw = f.read(30 + 1024 + size)
            start = 30 + sum(struct.unpack("<HH", raw[26:30]))
            raw = raw[start:start + size]
            data = zlib.decompress(raw, -15) if method else raw
            if zlib.crc32(data) != crc:
                raise ValueError(f"{name} did not arrive whole")
            yield name, data


def fault(name: str, raw: bytes) -> dict:
    """start, end, service and kind of one injection log."""
    if name.endswith(".json"):
        d = json.loads(raw)
        return {"start": int(d["start_unix"]), "end": int(d["end_unix"]), "service": d["service"], "fault": d["fault_type"]}
    d = dict(re.findall(r"^(\w+): (.+?)\s*$", raw.decode(), re.MULTILINE))
    return {"start": int(d["Start_Unix"]), "end": int(d["End_Unix"]), "service": d["Service"], "fault": d["Type"]}


def table(files: Iterator[bytes]) -> tuple[list[str], np.ndarray, np.ndarray]:
    """(channels, seconds, values) from files of the form {channel: [[second, value], ...]}; gaps filled forward."""
    seen: dict[str, list[np.ndarray]] = {}
    for raw in files:
        for c, pairs in json.loads(raw).items():
            if pairs and not re.search(r"_latency[-_]50$", c):
                seen.setdefault(c, []).append(np.array(pairs, float))
    whole = {c: np.concatenate(p) for c, p in seen.items()}
    at = np.unique(np.concatenate([p[:, 0] for p in whole.values()]).astype(np.int64))
    v = np.full((len(at), len(whole)), np.nan)
    for k, p in enumerate(whole.values()):
        v[np.searchsorted(at, p[:, 0].astype(np.int64)), k] = np.where(np.isfinite(p[:, 1]), p[:, 1], np.nan)
    last = np.maximum.accumulate(np.where(np.isnan(v), 0, np.arange(len(v))[:, None]), axis=0)
    return list(whole), at, np.nan_to_num(np.take_along_axis(v, last, axis=0))


def prepare(folder: Path, name: str) -> None:
    """Online Boutique ("ob") or Sock Shop ("ss") as one table on disk, with its faults."""
    faults: list[dict] = []
    if name == "ob":
        faults = [fault(n, raw) for n, raw in pieces(folder, "inj")]
        channels, at, v = table(raw for _, raw in pieces(folder, "metrics"))
    else:
        def metrics() -> Iterator[bytes]:
            for n, raw in members(folder / "ss.zip"):
                if n.endswith("/metrics.json"):
                    yield raw
                elif re.search(r"(injection|failure)_\d+_.*\.json$", n):
                    faults.append(fault(n, raw))
        channels, at, v = table(metrics())
    np.save(folder / f"{name}.npy", v)
    np.save(folder / f"{name}_at.npy", at)
    (folder / f"{name}_info.json").write_text(json.dumps({"channels": channels, "faults": sorted(faults, key=lambda f: f["start"])}))


# --- the computers -------------------------------------------------------------

def events(faults: list[dict], at: np.ndarray) -> tuple[list[dict], np.ndarray]:
    """(the faults that can be used, the samples that are not a normal past). A fault needs its first WINDOW seconds
    recorded and no other fault running or just over; the campaign with full packet loss is not ranked."""
    known = np.zeros(len(at), bool)
    for f in faults:
        known[np.searchsorted(at, f["start"]):np.searchsorted(at, f["end"] + RECOVERY, "right")] = True
    out = []
    for f in faults:
        i, j = np.searchsorted(at, [f["start"], f["start"] + WINDOW])
        busy = any(g is not f and g["start"] <= f["start"] + WINDOW and f["start"] <= g["end"] + RECOVERY for g in faults)
        if f["fault"] == "failure" or busy or j - i < 0.95 * WINDOW:
            continue
        before = np.searchsorted(at, f["start"] - SHORT)
        out.append({**f, "i": int(i), "n": int(j - i), "short": bool(i - before >= 0.95 * SHORT and not known[before:i].any()),
                    "long": bool((~known[:i]).sum() >= LONG)})
    return out, known


def simple(v: np.ndarray, i: int, n: int, past: np.ndarray, name: str, thin: int) -> tuple[float, float]:
    """(largest z-score, the published method BARO with its own preparation) of one channel."""
    now, mean, sd = v[i:i + n], past.mean(), past.std()
    z = float(np.abs(now - mean).max() / sd) if sd > 1e-9 else 0.0
    if "frontend-external" in name or name.startswith(NO_SERVICE) or (past != past[0]).mean() <= 0.1 or (now != now[0]).mean() <= 0.1:
        return z, -np.inf
    unit = 1e6 if name.endswith("_mem") else 1.0
    q1, middle, q3 = np.percentile(past[::thin], [25, 50, 75]) / unit
    return z, float((now.max() / unit - middle) / (q3 - q1 if q3 > q1 else 1.0))


def channel(job: tuple[str, str, int]) -> np.ndarray:
    """(events, short/long, METHODS) for one channel; NaN where the event is not used."""
    folder, name, c = job
    info = json.loads((Path(folder) / f"{name}_info.json").read_text())
    v = np.array(np.load(Path(folder) / f"{name}.npy", mmap_mode="r")[:, c])
    used, known = events(info["faults"], np.load(Path(folder) / f"{name}_at.npy"))
    whole, title = Channel(v, known), info["channels"][c]
    out = np.full((len(used), 2, len(METHODS)), np.nan)
    for e, f in enumerate(used):
        i, n = f["i"], f["n"]
        if f["short"]:
            a = i - SHORT
            out[e, 0] = [plant_score(v[a:i + n], SHORT, SHORT + n, still=0), plant_score(v[a:i + n], SHORT, SHORT + n),
                         *simple(v, i, n, v[a:i], title, 1)]
        if f["long"]:
            shipped = whole.score(i, n)
            past = v[:i][~known[:i]]
            # only a channel that never moved can get another score
            new = plant_score(v, i, i + n, known, still=0) if past.min() == past.max() else shipped
            out[e, 1] = [new, shipped, *simple(v, i, n, past, title, THIN)]
    return out


def computers(folder: Path, names: list[str], workers: int = 3) -> list[dict]:
    rows = []
    for name in names:
        info = json.loads((folder / f"{name}_info.json").read_text())
        jobs = [(str(folder), name, c) for c in range(len(info["channels"]))]
        if workers:
            with ProcessPoolExecutor(workers) as ex:
                got = np.stack(list(ex.map(channel, jobs)), axis=1)  # events, channels, short/long, methods
        else:
            got = np.stack([channel(j) for j in jobs], axis=1)
        used, _ = events(info["faults"], np.load(folder / f"{name}_at.npy"))
        tie = np.random.default_rng(sh.SEED).permutation(len(jobs))
        for e, f in enumerate(used):
            for k, past in enumerate(("short", "long")):
                if f[past]:
                    rows.append({"set": name, "service": f["service"], "fault": f["fault"], "past": past, "start": f["start"],
                                 "services": len({sh.service(c) for c in info["channels"]}),
                                 **{m: sh.place(info["channels"], got[e, :, k, q], f["service"], tie) for q, m in enumerate(METHODS)}})
    return rows


# --- the lathe -----------------------------------------------------------------

def signals(raw: bytes) -> dict[str, tuple[np.ndarray, list[str]]]:
    """node -> (times, values as text) of a recording that notes every change."""
    out: dict[str, tuple[list[float], list[str]]] = {}
    for r in csv.DictReader(io.StringIO(raw.decode())):
        t, v = out.setdefault(r["node"], ([], []))
        t.append(float(r["time_s"]))
        v.append(r["value"])
    return {n: (np.array(t), v) for n, (t, v) in out.items()}


def numbers(values: list[str], codes: dict[str, float]) -> np.ndarray:
    """True/False as 1/0, numbers as they are, words by the order in which they first came up."""
    out = []
    for x in values:
        try:
            out.append({"True": 1.0, "False": 0.0}[x] if x in ("True", "False") else float(x))
        except ValueError:
            out.append(codes.setdefault(x, float(len(codes))))
    return np.array(out)


def each_second(rec: dict, nodes: list[str], codes: dict[str, dict], start: dict[str, float]) -> np.ndarray:
    """(seconds, nodes): the last value known at every full second; before the first one, or without any, ``start``."""
    n = int(max(t.max() for t, _ in rec.values())) + 1
    out = np.empty((n, len(nodes)))
    for k, name in enumerate(nodes):
        if name not in rec:
            out[:, k] = start.get(name, 0.0)
            continue
        t, v = rec[name][0], numbers(rec[name][1], codes.setdefault(name, {}))
        i = np.searchsorted(t, np.arange(n), "right") - 1
        out[:, k] = np.where(i < 0, start.get(name, 0.0), v[np.maximum(i, 0)])
    return out


def lathe(path: Path) -> list[dict]:
    """One row per fault: for each method, how often a wrong signal is first or in the first three, over TIES orders of ties."""
    with zipfile.ZipFile(path) as z:
        names = sorted(z.namelist())
        nodes = [r["label"] for r in csv.DictReader(io.StringIO(z.read("expert_graph/all_nodes.csv").decode()))]
        codes: dict[str, dict] = {}
        start: dict[str, float] = {}
        normal = []
        for n in names:
            if n.startswith("real_op/") and n.endswith(".csv"):
                rec = signals(z.read(n))
                normal.append(each_second(rec, nodes, codes, start))
                start.update({c: float(normal[-1][-1, k]) for k, c in enumerate(nodes)})
        past = np.concatenate(normal)
        rows = []
        for n in names:
            if not re.search(r"faultDataset_.*\.csv$", n):
                continue
            folder = n.rsplit("/", 1)[0]
            what = next(x for x in names if x.startswith(folder.rsplit("/", 1)[0]) and x.endswith("_description.json"))
            right = json.loads(z.read(what))["manipulatedVars"]
            when = json.loads(z.read(f"{folder}/causes.json"))
            own = each_second(signals(z.read(n)), nodes, dict(codes), start)
            a, b = int(np.ceil(when["cause_start_at"])), int(when["diagnosis_at"]) + 1
            v = np.concatenate([past, own[:b]])
            i, m = len(past) + a, len(own[:b]) - a
            mean, sd = v[:i].mean(0), v[:i].std(0)
            shipped = np.array([plant_score(v[:, c], i, i + m) for c in range(len(nodes))])
            s = {"new": np.array([plant_score(v[:, c], i, i + m, still=0) if np.ptp(v[:i, c]) == 0 else x for c, x in enumerate(shipped)]),
                 "shipped": shipped,
                 "z": np.where(sd > 1e-9, np.abs(v[i:i + m] - mean).max(0) / np.maximum(sd, 1e-9), 0.0)}
            good = np.isin(nodes, right)
            rng = np.random.default_rng(sh.SEED)
            ties = [rng.permutation(len(nodes)) for _ in range(TIES)]
            row = {"kind": folder.split("/")[-2], "run": folder.split("/")[-1], "right": right, "seconds": m}
            for k, x in s.items():
                top = np.array([good[np.lexsort((t, -x))[:3]] for t in ties])
                row[k] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean())}
            rows.append(row)
    return rows


# --- judging --------------------------------------------------------------------

def summary(rows: list[dict], machine: list[dict]) -> dict:
    out: dict = {}
    for past in ("short", "long"):
        part = [r for r in rows if r["past"] == past]
        out[past] = {"faults": len(part), "chance in3": float(np.mean([min(1, 3 / r["services"]) for r in part])),
                     "all": {m: sh.share(part, m) for m in METHODS},
                     **{f"by {key}": {k: {m: sh.share([r for r in part if r[key] == k], m) for m in METHODS}
                                      | {"faults": sum(r[key] == k for r in part)} for k in sorted({r[key] for r in part})}
                        for key in ("set", "fault")},
                     "lead in3": {m: sh.lead(part, m) for m in METHODS[1:]}, "lead first": {m: sh.lead(part, m, 1) for m in METHODS[1:]}}
    hits = {m: {k: sum(r[m][k] for r in machine) for k in ("first", "in3")} for m in ("new", "shipped", "z")}
    out["lathe"] = {"faults": len(machine), "hits": hits,
                    "by kind": {k: {m: [round(sum(r[m]["in3"] for r in machine if r["kind"] == k), 1),
                                        sum(r["kind"] == k for r in machine)] for m in hits} for k in sorted({r["kind"] for r in machine})}}
    short, long = out["short"], out["long"]
    out["question 1"] = {"beats shipped": short["lead in3"]["shipped"][1] > 0}
    out["question 2"] = {"right often enough": short["all"]["new"]["in3"] >= sh.MIN_RIGHT,
                         "not behind z": short["lead in3"]["z"][2] >= 0, "not behind baro": short["lead in3"]["baro"][2] >= 0}
    out["question 3"] = {"long past": long["lead in3"]["shipped"][1] >= HARM, "lathe": hits["new"]["in3"] >= hits["shipped"]["in3"]}
    for q in ("question 1", "question 2", "question 3"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-056: channels that move for the first time.")
    p.add_argument("part", choices=["prepare", "test"])
    p.add_argument("--data", required=True, type=Path, help="folder with ob and ss")
    p.add_argument("--set", choices=["ob", "ss"], help="only for prepare")
    p.add_argument("--lathe", type=Path, help="dataset_causRCA.zip")
    p.add_argument("--json", type=Path)
    args = p.parse_args(argv)
    if args.part == "prepare":
        return prepare(args.data, args.set)
    if not args.json or args.json.exists():
        p.error("--json names a new file: the test is run once")
    rows, machine = computers(args.data, ["ob", "ss"]), lathe(args.lathe)
    out = summary(rows, machine)
    args.json.write_text(json.dumps({**out, "rows": rows, "machine": machine}, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
