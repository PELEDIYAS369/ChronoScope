"""
EXP-054: which part failed, with one value a second and only minutes of history before the fault?

RCAEval (zenodo 14590730, CC BY 4.0): faults put on purpose into one service of a running computer system. The channels
are ordered by their score in the first WINDOW seconds after the fault, against the minutes before it; the services come
in the order of their first channel, as in the benchmark. ``new`` is EXP-041's score with EXP-054's repair, ``shipped``
the same without it. ``z`` and ``baro`` (the published method's rule, largest value above the median in interquartile
ranges) are simple comparisons over the same seconds; ``baro all`` looks at everything after the fault, as published.
``shift`` is how far the mean moved, in standard deviations of the means of equally long stretches before.
"""

from __future__ import annotations

import argparse
import io
import json
import struct
import zipfile
import zlib
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.short_faults import plant_score

RECORD = "https://zenodo.org/records/14590730/files"
SETS = {"practice": ["RE1-OB"], "test": ["RE1-SS", "RE1-TT", "RE2-SS", "RE2-TT", "RE2-OB"]}
SAME_SYSTEM = "RE2-OB"  # the system of the practice part: reported on its own, not judged
FILES = ("simple_data.csv", "simple_metrics.csv", "data.csv")  # the benchmark's own choice, best first
WINDOW = 60
METHODS = ("new", "shipped", "shift", "z", "baro", "baro all")
TOP = 3
SEED = 54
N_BOOT = 10_000
MIN_RIGHT = 0.70


def service(channel: str) -> str:
    """The service of a channel; a database counts with its service, as in the benchmark."""
    return channel.split("_")[0].replace("-db", "")


def table(raw: bytes, inject: float) -> tuple[list[str], np.ndarray, int]:
    """(channels, values, row of the first second after the fault)."""
    d = pd.read_csv(io.BytesIO(raw))
    d = d[d["time"].notna()].sort_values("time", kind="stable")
    a = int((d["time"] < inject).sum())
    d = d.drop(columns=[c for c in d if c.startswith("time") or c.endswith("_latency-50")])
    d = d.replace([np.inf, -np.inf], np.nan).ffill().fillna(0.0)
    return list(d), d.to_numpy(float), a


def scores(v: np.ndarray, a: int, w: int = WINDOW) -> dict[str, np.ndarray]:
    """Every method's score per channel for the ``w`` rows from ``a`` on."""
    b, past = min(a + w, len(v)), v[:a]
    now, n = v[a:b], b - a
    mean, sd = past.mean(0), past.std(0)
    live = sd > 1e-9
    q1, middle, q3 = np.percentile(past, [25, 50, 75], axis=0)
    width = np.where(q3 > q1, q3 - q1, 1.0)
    total = np.r_[np.zeros((1, v.shape[1])), np.cumsum(past, axis=0)]
    at = np.arange(0, max(a - n, 0) + 1, max(1, n // 4))
    spread = ((total[np.minimum(at + n, a)] - total[at]) / n).std(0)
    return {
        "new": np.array([plant_score(v[:, c], a, b, still=False) for c in range(v.shape[1])]),
        "shipped": np.array([plant_score(v[:, c], a, b, by_range=False, still=False) for c in range(v.shape[1])]),
        "shift": np.where(live, np.abs(now.mean(0) - mean) / np.maximum(spread, 1e-9), 0.0),
        "z": np.where(live, np.abs(now - mean).max(0) / np.maximum(sd, 1e-9), 0.0),
        "baro": ((now - middle) / width).max(0),
        "baro all": ((v[a:] - middle) / width).max(0),
    }


def place(channels: list[str], s: np.ndarray, right: str, tie: np.ndarray) -> int:
    """The place of the service ``right`` (1 = first); ties in the random order ``tie``; last if it has no channel."""
    order = list(dict.fromkeys(service(channels[i]) for i in np.lexsort((tie, -s))))
    return order.index(right) + 1 if right in order else len(order) + 1


def cases(path: Path) -> list[tuple[str, str]]:
    """(file, inject_time file) of every case in the archive ``path``."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
    out = []
    for t in sorted(n for n in names if n.endswith("/inject_time.txt")):
        folder = t.rsplit("/", 1)[0]
        found = [f"{folder}/{f}" for f in FILES if f"{folder}/{f}" in names]
        if found:
            out.append((found[0], t))
    return out


def one(job: tuple[str, str, str]) -> dict | None:
    """One case; None if fewer than two windows of history or no whole window after the fault are there."""
    path, name, inject = job
    with zipfile.ZipFile(path) as z:
        channels, v, a = table(z.read(name), float(z.read(inject).split()[0]))
    label, number = name.split("/")[-3:-1]
    right, fault = label.split("_")[:2]
    out = {"set": Path(path).stem, "service": right, "fault": fault, "case": number, "history": a}
    if a < 2 * WINDOW or len(v) - a < WINDOW:
        return {**out, "left out": True}
    tie = np.random.default_rng(SEED).permutation(len(channels))
    n = len({service(c) for c in channels})
    return {**out, "services": n, "channels": len(channels), "has channel": right in {service(c) for c in channels},
            **{m: place(channels, s, right, tie) for m, s in scores(v, a).items()},
            **{f"{m} 30 s": place(channels, s, right, tie) for m, s in scores(v, a, 30).items()}}


def lead(rows: list[dict], m: str, top: int = TOP) -> tuple[float, float, float]:
    """Share right of ``new`` minus that of ``m``, with its 95% CI over the kinds of case (system, service and fault):
    the same fault in the same service was repeated three or five times, and those repeats are not independent."""
    groups: dict[tuple, list[float]] = {}
    for r in rows:
        groups.setdefault((r["set"], r["service"], r["fault"]), []).append(float(r["new"] <= top) - float(r[m] <= top))
    total, size = (np.array([f(g) for g in groups.values()], float) for f in (sum, len))
    i = np.random.default_rng(SEED).integers(0, len(total), (N_BOOT, len(total)))
    lo, hi = np.percentile(total[i].sum(1) / size[i].sum(1), [2.5, 97.5])
    return float(total.sum() / size.sum()), float(lo), float(hi)


def share(rows: list[dict], m: str) -> dict[str, float]:
    p = np.array([r[m] for r in rows])
    return {"first": float((p <= 1).mean()), "in3": float((p <= 3).mean()),
            "avg5": float(np.mean([(p <= k).mean() for k in range(1, 6)]))}


def summary(rows: list[dict]) -> dict:
    left, rows = [r for r in rows if "left out" in r], [r for r in rows if "left out" not in r]
    judged = [r for r in rows if r["set"] != SAME_SYSTEM] or rows
    names = [*METHODS, *(f"{m} 30 s" for m in METHODS)]
    out: dict = {"cases": len(rows), "left out": len(left), "judged": len(judged),
                 "without a channel of the service": sum(not r["has channel"] for r in judged),
                 "history": np.percentile([r["history"] for r in judged], [0, 50, 100]).tolist(),
                 "chance": {"first": float(np.mean([1 / r["services"] for r in judged])),
                            "in3": float(np.mean([min(1, 3 / r["services"]) for r in judged]))},
                 "judged cases": {m: share(judged, m) for m in names}}
    for key in ("set", "fault"):
        out[f"by {key}"] = {k: {m: share([r for r in rows if r[key] == k], m) for m in METHODS}
                            | {"cases": sum(r[key] == k for r in rows)} for k in sorted({r[key] for r in rows})}
    out["lead in3"] = {m: lead(judged, m) for m in METHODS[1:]}
    out["lead first"] = {m: lead(judged, m, 1) for m in METHODS[1:]}
    right, of = out["judged cases"]["new"]["in3"], out["by set"]
    out["question 1"] = {"beats shipped": out["lead in3"]["shipped"][1] > 0,
                         "not worse in any set": all(of[k]["new"]["in3"] >= of[k]["shipped"]["in3"] for k in {r["set"] for r in judged})}
    out["question 2"] = {"right often enough": right >= MIN_RIGHT, "three times chance": right >= 3 * out["chance"]["in3"],
                         "not behind z": out["lead in3"]["z"][2] >= 0, "not behind baro": out["lead in3"]["baro"][2] >= 0}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def member(url: str, z: zipfile.ZipInfo) -> bytes:
    """One file of an archive on a web server, with a single request."""
    from src.chronoscope.spacecraft.long_events import _get

    raw = _get(url, z.header_offset, z.header_offset + 30 + 1024 + z.compress_size - 1)[0]
    at = 30 + sum(struct.unpack("<HH", raw[26:30]))  # the name and the extra field come before the data
    raw = raw[at:at + z.compress_size]
    data = zlib.decompress(raw, -15) if z.compress_type == zipfile.ZIP_DEFLATED else raw
    if zlib.crc32(data) != z.CRC:
        raise ValueError(f"{z.filename} did not arrive whole")
    return data


def fetch(name: str, folder: Path) -> None:
    """The metrics and the fault times of one set; its logs and traces (several GB in RE2) stay on the server."""
    from src.chronoscope.spacecraft.long_events import _Remote

    url = f"{RECORD}/{name}.zip"
    with zipfile.ZipFile(_Remote(url, 1 << 20)) as z:
        known = {i.filename: i for i in z.infolist()}
    want = []
    for t in sorted(n for n in known if n.endswith("/inject_time.txt")):
        base = t.rsplit("/", 1)[0]
        want += [t, *[f"{base}/{f}" for f in FILES if f"{base}/{f}" in known][:1]]
    part = folder / f"{name}.part"
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as here, ThreadPoolExecutor(4) as ex:
        for n, data in zip(want, ex.map(lambda n: member(url, known[n]), want)):
            here.writestr(n, data)
    part.rename(folder / f"{name}.zip")


def run(folder: Path, part: str, workers: int = 3) -> dict:
    jobs = [(str(folder / f"{s}.zip"), *c) for s in SETS[part] for c in cases(folder / f"{s}.zip")]
    if workers:
        with ProcessPoolExecutor(workers) as ex:
            rows = list(ex.map(one, jobs, chunksize=4))
    else:
        rows = [one(j) for j in jobs]
    return {**summary(rows), "rows": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-054: which part failed, with minutes of history.")
    p.add_argument("part", choices=["fetch", "practice", "test"])
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--json", type=Path)
    p.add_argument("--set", choices=[*SETS["practice"], *SETS["test"]], help="only for fetch")
    args = p.parse_args(argv)
    if args.part == "fetch":
        return fetch(args.set, args.data)
    if not args.json or args.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(args.data, args.part)
    args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
