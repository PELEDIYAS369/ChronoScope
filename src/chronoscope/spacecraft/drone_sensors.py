"""
EXP-060: six kinds of sensor failure on a simulated drone. Is the repaired order at least as good as the one before, GPS included?

BASiC (zenodo 8195068, CC BY 4.0): 70 flights of ArduCopter in its simulator, in ten places. In 60 of them one sensor is made
to fail at a random time. ``tables`` turns the logs into tables with ten samples a second (needs the package pymavlink);
``run`` ranks the channels for the first HALF_MINUTE after every failure.
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from src.chronoscope.spacecraft import unexplained
from src.chronoscope.spacecraft.drone_troubles import filled
from src.chronoscope.spacecraft.plant_troubles import baro
from src.chronoscope.spacecraft.short_faults import plant_score

STEP = 100_000  # microseconds
HALF_MINUTE = 300  # samples
FLIGHTS = 20
SEED, TIES = 60, 100
METHODS = ("fixed", "new", "shipped", "z of the mean", "largest z", "BARO")
SENSORS = {"GPS": r"GPS\.", "RC": r"RCIN\.", "Accelerometer": r"IMU\.Acc", "Gyroscope": r"IMU\.",  # those flights break an accelerometer too, some seconds earlier
           "Compass": r"MAG\.", "Barometer": r"BARO\."}
SIGNALS = {
    "GPS": "Status NSats HDop Lat Lng Alt Spd GCrs VZ", "RCIN": "C1 C2 C3 C4 C5 C6 C7 C8", "IMU": "GyrX GyrY GyrZ AccX AccY AccZ",
    "MAG": "MagX MagY MagZ", "BARO": "Alt Press Temp CRt", "BAT": "Volt Curr", "ATT": "DesRoll Roll DesPitch Pitch DesYaw Yaw",
    "CTUN": "ThI ThO ThH DAlt Alt DCRt CRt", "RCOU": "C1 C2 C3 C4", "RATE": "RDes R ROut PDes P POut YDes Y YOut",
    "VIBE": "VibeX VibeY VibeZ", "XKF1": "Roll Pitch Yaw VN VE VD PN PE PD", "XKF4": "SV SP SH SM", "MODE": "Mode", "POWR": "Vcc"}


def kind_of(name: str) -> str:
    """The sensor in a log's name, "2023-01-05 10-11-12 (GPS Failure)"; "" for a flight without a failure."""
    text = name.rpartition("(")[2].lower()
    if "no " in text:
        return ""
    words = {"GPS": "gps", "RC": "rc|remote|radio", "Accelerometer": "acc", "Gyroscope": "gyr", "Compass": "comp|mag", "Barometer": "baro"}
    found = [k for k, w in words.items() if re.search(w, text)]
    if len(found) != 1:
        raise ValueError(f"no single sensor in {name!r}")
    return found[0]


def injected(changes: list[tuple[int, str, float]]) -> int | None:
    """When a setting of the simulator (SIM_...) first got another value than it had at the start, in microseconds."""
    first: dict[str, float] = {}
    for t, name, value in changes:
        if name.startswith("SIM_") and first.setdefault(name, value) != value:
            return t
    return None


def table(job: tuple[Path, Path]) -> str:
    """One log as a table; the time of the failure comes from the simulator's settings, which are no channels."""
    from pymavlink import mavutil

    log, out = job
    m = mavutil.mavlink_connection(str(log))
    got: dict[str, tuple[list[int], list[float]]] = {}
    changes = []
    while (x := m.recv_match(type=[*SIGNALS, "PARM"])) is not None:
        kind = x.get_type()
        if kind == "PARM":
            changes.append((int(x.TimeUS), str(x.Name), float(x.Value)))
            continue
        number = next((int(getattr(x, k)) for k in ("I", "C", "Inst", "Instance") if k in x.get_fieldnames()), 0) if kind not in ("RCIN", "RCOU") else 0
        for f in SIGNALS[kind].split():
            if f in x.get_fieldnames():
                t, v = got.setdefault(f"{kind}.{f}" + (f" {number}" if number else ""), ([], []))
                t.append(int(x.TimeUS))
                v.append(float(getattr(x, f)))
    if not got:
        return f"{log.name}: nothing in it"
    at = np.arange(min(t[0] for t, _ in got.values()), max(t[-1] for t, _ in got.values()), STEP)
    columns = []
    for t, v in got.values():
        i = np.searchsorted(t, at, "right") - 1
        columns.append(np.where(i >= 0, np.array(v)[np.maximum(i, 0)], np.nan))
    when = injected(changes)
    np.savez_compressed(out, t=at, v=np.array(columns).T, names=np.array(list(got)), when=-1 if when is None else when)
    return ""


def tables(logs: Path, folder: Path, workers: int = 4) -> list[str]:
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [(p, folder / f"{p.stem}.npz") for p in sorted(logs.rglob("*")) if p.suffix.lower() == ".bin"]
    with ProcessPoolExecutor(workers) as pool:
        return [x for x in pool.map(table, jobs) if x]


def read(path: Path) -> dict:
    with np.load(path, allow_pickle=False) as d:
        t, when = d["t"], int(d["when"])
        a = int(np.searchsorted(t, when)) if when >= 0 else len(t)
        return {"v": d["v"], "names": [str(n) for n in d["names"]], "a": a, "kind": kind_of(path.stem)}


def one(job: tuple[Path, list[Path]]) -> dict:
    """One failure. The past: the last FLIGHTS earlier flights, each up to its own failure, then this flight up to the failure."""
    path, before = job
    own = read(path)
    row: dict = {"flight": path.stem, "kind": own["kind"]}
    if own["a"] >= len(own["v"]):
        return {**row, "why not": "no failure in the simulator's settings"}
    parts, names = [], own["names"]
    for p in before[-FLIGHTS:]:
        q = read(p)
        if q["kind"] and q["a"] >= len(q["v"]):
            continue  # it failed at a time that is not known
        parts.append({**q, "v": q["v"][:q["a"]]})
        names = [n for n in names if n in q["names"]]
    parts.append({**own, "v": own["v"][:own["a"] + HALF_MINUTE]})
    v = [filled(p["v"][:, [p["names"].index(n) for n in names]]) for p in parts]
    keep = np.all([np.isfinite(q).all(0) for q in v], axis=0)
    starts = np.r_[0, np.cumsum([len(q) for q in v])[:-1]]
    v, names = np.concatenate(v)[:, keep], [n for n, k in zip(names, keep, strict=True) if k]
    good = np.array([bool(re.match(SENSORS[own["kind"]], n)) for n in names])
    if not good.any():
        return {**row, "why not": "the sensor has no channel"}
    a, b = int(starts[-1]) + own["a"], len(v)
    return {**row, "flights": len(parts) - 1, "channels": len(names), "samples": b - a, "past": a, **judge(v, a, b, starts, good, names)}


def judge(v: np.ndarray, a: int, b: int, starts: np.ndarray, good: np.ndarray, names: list[str]) -> dict:
    avoid, past, now = np.zeros(b, dtype=bool), v[:a], v[a:b]
    for s in starts[1:]:  # the step from one flight to the next is not a change
        avoid[s:s + max(unexplained.LAGS)] = True
    avoid[a:] = False
    mean, sd = past.mean(0), np.maximum(past.std(0), 1e-9)
    alone = np.array([plant_score(v[:, c], a, b, avoid) for c in range(v.shape[1])])
    rest = unexplained.scores(v, a, b, avoid, starts)
    s = {"fixed": unexplained.order(rest, alone), "new": rest, "shipped": alone, "z of the mean": np.abs(now.mean(0) - mean) / sd,
         "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(past, now)}
    rng, out = np.random.default_rng(SEED), {"stands out": float(alone.max())}
    for m, x in s.items():
        top = np.array([good[np.lexsort((rng.permutation(len(x)), -x))[:3]] for _ in range(TIES)])
        out[m] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "names": [names[i] for i in np.argsort(-x, kind="stable")[:3]]}
    n, k = len(good), int(good.sum())
    out["chance"] = {"first": k / n, "in3": 1 - float(np.prod([(n - k - i) / (n - i) for i in range(3)]))}
    return out


def run(folder: Path, workers: int = 4) -> dict:
    flights = sorted(folder.glob("*.npz"))
    jobs = [(p, flights[:i]) for i, p in enumerate(flights) if i and kind_of(p.stem)]
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(one, jobs))
    used = [r for r in rows if "why not" not in r]
    return {**summary(used), "cases": used, "left out": [r for r in rows if "why not" in r]}


def summary(rows: list[dict]) -> dict:
    """The six sensors count the same. The marks ask for "not worse", so they are about the counts themselves."""
    cols, kinds = (*METHODS, "chance"), sorted({r["kind"] for r in rows})
    by = {k: {"failures": sum(r["kind"] == k for r in rows)} | {m: float(np.mean([r[m]["in3"] for r in rows if r["kind"] == k])) for m in cols} for k in kinds}
    out: dict = {"failures": len(rows), "by sensor": by}
    for key in ("in3", "first"):
        out[key] = {m: float(np.mean([np.mean([r[m][key] for r in rows if r["kind"] == k]) for k in kinds])) for m in cols}
    eps = 1e-9
    out["question 1"] = {"GPS not worse than shipped": by.get("GPS", {}).get("fixed", 0.0) >= by.get("GPS", {}).get("shipped", 1.0) - eps}
    out["question 2"] = {"all sensors not worse than shipped": out["in3"]["fixed"] >= out["in3"]["shipped"] - eps}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-060: sensor failures of a simulated drone.")
    p.add_argument("--logs", type=Path, help="unpacked DataFlash logs, to turn into tables")
    p.add_argument("--tables", required=True, type=Path)
    p.add_argument("--json", type=Path)
    args = p.parse_args(argv)
    if args.logs:
        print("\n".join(tables(args.logs, args.tables)) or "all read")
        return
    if not args.json or args.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(args.tables)
    args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("cases", "left out")}, indent=1))


if __name__ == "__main__":
    main()
