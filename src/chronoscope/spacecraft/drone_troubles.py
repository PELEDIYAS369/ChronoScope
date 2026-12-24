"""
EXP-059: real drone flights with troubles that nobody staged. Does the ranking name the system that failed, although the
controller makes everything else react?

UAV-SEAD (huggingface.co, aykutkabaoglu/uav-flight-anomaly-dataset, CC BY 4.0): flight logs of PX4 drones. Experts marked
the minutes of a trouble and sorted it by the system that failed. ``fetch`` turns every flight into a table with ten samples
a second (needs the package pyulog); ``run`` ranks the channels of every trouble.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from urllib.parse import quote

import numpy as np

from src.chronoscope.spacecraft import unexplained
from src.chronoscope.spacecraft.plant_troubles import baro
from src.chronoscope.spacecraft.short_faults import plant_score

REVISION = "774a336a1d1d06b248927a35c2ea1f6869e9e1a4"
URL = f"https://huggingface.co/datasets/aykutkabaoglu/uav-flight-anomaly-dataset/resolve/{REVISION}/"
STEP = 100_000  # microseconds between samples
FLIGHTS = 20  # earlier flights without trouble, at most
SHORTEST = 10  # samples
MIN_PAST = 5  # stretches as long as the trouble
SHARED = 0.9  # of the channels, for a flight to count as the same set-up
METHODS = ("new", "shipped", "past only", "z of the mean", "largest z", "BARO")
SYSTEMS = {"External Position": r"vehicle_visual_odometry|vehicle_vision_position|optical_flow",
           "Global Position": r"vehicle_gps_position",
           "Altitude": r"distance_sensor|vehicle_air_data|sensor_baro|sensor_combined\.baro",
           "Mechanical": r"sensor_combined\.(acc|gyro)|actuator_outputs|battery_status"}
SEED, TIES = 59, 100

SIGNALS = {
    "vehicle_visual_odometry": "x y z vx vy vz", "vehicle_vision_position": "x y z vx vy vz",
    "optical_flow": "pixel_flow_x_integral pixel_flow_y_integral quality",
    "vehicle_gps_position": "lat lon alt eph epv satellites_used vel_n_m_s vel_e_m_s vel_d_m_s fix_type s_variance_m_s noise_per_ms jamming_indicator",
    "distance_sensor": "current_distance", "vehicle_air_data": "baro_alt_meter", "sensor_baro": "pressure",
    "sensor_combined": "accelerometer_m_s2[0] accelerometer_m_s2[1] accelerometer_m_s2[2] gyro_rad[0] gyro_rad[1] gyro_rad[2] baro_alt_meter",
    "actuator_outputs": " ".join(f"output[{k}]" for k in range(8)), "battery_status": "voltage_v current_a",
    "vehicle_magnetometer": "magnetometer_ga[0] magnetometer_ga[1] magnetometer_ga[2]",
    "actuator_controls_0": "control[0] control[1] control[2] control[3]", "vehicle_attitude": "q[0] q[1] q[2] q[3]",
    "vehicle_local_position": "x y z vx vy vz", "vehicle_attitude_setpoint": "roll_body pitch_body yaw_body thrust thrust_body[2]",
    "vehicle_local_position_setpoint": "x y z vx vy vz", "manual_control_setpoint": "x y z r",
    "vehicle_status": "nav_state arming_state", "vehicle_land_detected": "landed"}


# --- the flights ----------------------------------------------------------------

def file_of(folder: Path, flight: str) -> Path:
    return folder / (flight.replace("/", "__") + ".npz")


def table(log: Path, out: Path) -> None:
    """One flight log as a table: the last value known of every signal, ten times a second."""
    from pyulog import ULog

    u = ULog(str(log), list(SIGNALS), disable_str_exceptions=True)
    data = [d for d in u.data_list if d.name in SIGNALS and len(d.data["timestamp"]) > 1]
    t = np.arange(min(d.data["timestamp"][0] for d in data), max(d.data["timestamp"][-1] for d in data), STEP, dtype=np.int64)
    names, columns = [], []
    for d in data:
        at = d.data["timestamp"].astype(np.int64)
        order = np.argsort(at, kind="stable")
        i = np.searchsorted(at[order], t, "right") - 1
        for f in SIGNALS[d.name].split():
            if f in d.data:
                names.append(f"{d.name}{d.multi_id or ''}.{f}")
                columns.append(np.where(i >= 0, d.data[f][order].astype(float)[np.maximum(i, 0)], np.nan))
    np.savez_compressed(out, t=t, v=np.array(columns).T, names=np.array(names), uuid=str(u.msg_info_dict.get("sys_uuid", "")))


def _fetch(job: tuple[Path, str]) -> str:
    folder, flight = job
    out, log = file_of(folder, flight), file_of(folder, flight).with_suffix(".ulg")
    if out.exists():
        return ""
    try:
        subprocess.run(["curl", "-sfL", "--retry", "4", "-m", "240", "-o", str(log), f"{URL}ulg_files/{quote(flight)}.ulg"], check=True)
        table(log, out)
        return ""
    except Exception as e:  # noqa: BLE001 - a flight that cannot be read is named and left out
        return f"{flight}: {type(e).__name__}"
    finally:
        log.unlink(missing_ok=True)


def fetch(folder: Path, labels: dict, workers: int = 4) -> list[str]:
    """Every flight with a label but "Uncategorized", as tables in ``folder``. Returns the flights that failed."""
    folder.mkdir(parents=True, exist_ok=True)
    wanted = [k for k, v in labels.items() if {a["class"] for a in v["annotations"]} - {"Uncategorized"}]
    with ProcessPoolExecutor(workers) as pool:
        return [x for x in pool.map(_fetch, [(folder, k) for k in wanted]) if x]


# --- the troubles ---------------------------------------------------------------

def day(flight: str) -> str:
    """The newest date in the name of the flight's folders ("2016" is a clock that was never set); "" without one."""
    return max((d for d in re.findall(r"20\d\d-\d\d(?:-\d\d)?", flight.rpartition("/")[0]) if d >= "2018"), default="")


def order(flight: str) -> tuple:
    return day(flight), flight


def first_range(annotation: dict) -> tuple[int, int] | None:
    """The first marked stretch, marks on several plots that overlap put together, in microseconds."""
    marks = sorted(tuple(sorted(r)) for _, rs in annotation["ranges"] for r in rs)
    if not marks:
        return None
    a, b = marks[0]
    for x, y in marks[1:]:
        if x <= b:
            b = max(b, y)
    return a, b


def troubles(labels: dict) -> list[dict]:
    """Flights with one kind of trouble and a marked stretch, in time order; ``practice``: on every third day with troubles."""
    out = []
    for k, v in labels.items():
        kinds = {a["class"] for a in v["annotations"]}
        if len(kinds) == 1 and (kind := kinds.pop()) in SYSTEMS and day(k):
            spans = [r for a in v["annotations"] if (r := first_range(a))]
            if spans:
                out.append({"flight": k, "day": day(k), "kind": kind, "span": min(spans)})
    out.sort(key=lambda x: order(x["flight"]))
    days = sorted({x["day"] for x in out})
    return [{**x, "practice": days.index(x["day"]) % 3 == 0} for x in out]


def read(folder: Path, flight: str) -> dict | None:
    p = file_of(folder, flight)
    if not p.exists():
        return None
    with np.load(p, allow_pickle=False) as d:
        return {"t": d["t"], "v": d["v"], "names": [str(n) for n in d["names"]], "uuid": str(d["uuid"])}


def filled(v: np.ndarray) -> np.ndarray:
    """Values from before a signal's first message are its first one; what never came stays missing."""
    good = np.isfinite(v)
    last = np.maximum.accumulate(np.where(good, np.arange(len(v))[:, None], 0), axis=0)
    v = np.take_along_axis(v, last, axis=0)
    first = np.where(good.any(0), good.argmax(0), 0)
    return np.where(np.arange(len(v))[:, None] < first, v[first, np.arange(v.shape[1])], v)


def together(folder: Path, x: dict, before: list[str], uuids: dict[str, str]) -> dict | str:
    """The earlier flights and this one end to end, up to the end of the trouble; or why it is left out."""
    own = read(folder, x["flight"])
    if own is None:
        return "the flight cannot be read"
    a = int(np.searchsorted(own["t"], x["span"][0]))
    b = max(int(np.searchsorted(own["t"], x["span"][1], "right")), a + SHORTEST)
    if a >= len(own["t"]) or b - a > len(own["t"]):
        return "the marks are not in the flight"
    b, parts, names = min(b, len(own["t"])), [], own["names"]
    for k in reversed([k for k in before if uuids.get(k) == own["uuid"]]):
        p = read(folder, k)
        if p and len(set(p["names"]) & set(own["names"])) >= SHARED * len(own["names"]):
            parts.insert(0, p)
            names = [n for n in names if n in p["names"]]
        if len(parts) == FLIGHTS:
            break
    parts.append({**own, "v": own["v"][:b]})
    v = [filled(p["v"][:, [p["names"].index(n) for n in names]]) for p in parts]
    keep = np.all([np.isfinite(q).all(0) for q in v], axis=0)
    starts = np.r_[0, np.cumsum([len(q) for q in v])[:-1]]
    v, names = np.concatenate(v)[:, keep], [n for n, k in zip(names, keep, strict=True) if k]
    good = np.array([bool(re.match(SYSTEMS[x["kind"]], n)) for n in names])
    if not good.any():
        return "the system that failed has no channel"
    if starts[-1] + a < MIN_PAST * (b - a):
        return "too little before it"
    return {"v": v, "names": names, "a": int(starts[-1]) + a, "b": len(v), "starts": starts, "good": good, "flights": len(parts) - 1}


def judge(d: dict) -> dict:
    """Is a channel of the system that failed first, among the first three? For every method."""
    v, a, b = d["v"], d["a"], d["b"]
    avoid, past, now = np.zeros(b, dtype=bool), v[:a], v[a:b]
    for s in d["starts"][1:]:  # the step from one flight to the next is not a change
        avoid[s:s + max(unexplained.LAGS)] = True
    avoid[a:] = False
    mean, sd = past.mean(0), np.maximum(past.std(0), 1e-9)
    s = {"new": unexplained.scores(v, a, b, avoid, d["starts"]), "past only": unexplained.scores(v, a, b, avoid, d["starts"], others_now=False),
         "shipped": np.array([plant_score(v[:, c], a, b, avoid) for c in range(v.shape[1])]),
         "z of the mean": np.abs(now.mean(0) - mean) / sd, "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(past, now)}
    rng, good, out = np.random.default_rng(SEED), d["good"], {}
    for m, x in s.items():
        top = np.array([good[np.lexsort((rng.permutation(len(x)), -x))[:3]] for _ in range(TIES)])
        out[m] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean()), "names": [d["names"][i] for i in np.argsort(-x, kind="stable")[:3]]}
    n, k = len(good), int(good.sum())
    out["chance"] = {"first": k / n, "in3": 1 - float(np.prod([(n - k - i) / (n - i) for i in range(3)]))}
    return out


def _one(job: tuple) -> dict:
    folder, x, before, uuids = job
    d = together(folder, x, before, uuids)
    return {**x, "why not": d} if isinstance(d, str) else {**x, "channels": len(d["names"]), "flights": d["flights"], "samples": d["b"] - d["a"],
                                                           "past": d["a"], **judge(d)}


def ordinary(labels: dict, folder: Path, count: int) -> list[dict]:
    """Moments of flights without trouble, each counted for all four systems: how often does a method name a system by luck?"""
    rng, out = np.random.default_rng(SEED), []
    lengths = [x["span"][1] - x["span"][0] for x in troubles(labels) if x["practice"]]
    flights = [k for k in without_trouble(labels) if file_of(folder, k).exists()]
    for k in rng.choice(flights, count, replace=False):
        with np.load(file_of(folder, k), allow_pickle=False) as d:
            t = d["t"]
        a = int(t[int(len(t) * rng.uniform(0.3, 0.9))])
        long = int(rng.choice(lengths))
        out += [{"flight": str(k), "day": day(k), "kind": kind, "span": (a, a + long), "practice": True} for kind in SYSTEMS]
    return out


def without_trouble(labels: dict) -> list[str]:
    return sorted((k for k, v in labels.items() if day(k) and {a["class"] for a in v["annotations"]} == {"Normal"}), key=order)


def run(folder: Path, labels: dict, practice: bool, quiet: int = 0, workers: int = 3) -> dict:
    normal = without_trouble(labels)
    cases = ordinary(labels, folder, quiet) if quiet else [x for x in troubles(labels) if x["practice"] == practice]
    uuids = {}
    for k in [*normal, *(x["flight"] for x in cases)]:
        if file_of(folder, k).exists():
            with np.load(file_of(folder, k), allow_pickle=False) as d:
                uuids[k] = str(d["uuid"])
    jobs = [(folder, x, [k for k in normal if order(k) < order(x["flight"])], uuids) for x in cases]
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(_one, jobs, chunksize=2))
    used = [r for r in rows if "why not" not in r]
    return {**summary(used), "cases": used, "left out": [r for r in rows if "why not" in r]}


def summary(rows: list[dict], rounds: int = 10_000) -> dict:
    """Every kind of trouble counts the same, however often it came: motors and gyroscopes always react, so a method that always
    names them would look good on mechanical troubles alone. Intervals draw whole flight days."""
    kinds, days = sorted({r["kind"] for r in rows}), sorted({r["day"] for r in rows})
    rng = np.random.default_rng(SEED)
    pick = np.array([np.bincount(rng.integers(0, len(days), len(days)), minlength=len(days)) for _ in range(rounds)])
    cols = (*METHODS, "chance")

    def shares(key: str) -> tuple[dict, dict]:
        point, drawn = {}, {}
        for m in cols:
            total, per = np.zeros(rounds), []
            seen = np.zeros(rounds)
            for k in kinds:
                x = np.array([[sum(r[m][key] for r in rows if r["kind"] == k and r["day"] == d), sum(r["kind"] == k and r["day"] == d for r in rows)]
                              for d in days], float)
                per.append(x[:, 0].sum() / x[:, 1].sum())
                n = pick @ x[:, 1]
                total += np.where(n > 0, pick @ x[:, 0] / np.maximum(n, 1), 0)
                seen += n > 0
            point[m], drawn[m] = float(np.mean(per)), total / np.maximum(seen, 1)
        return point, drawn

    out: dict = {"troubles": len(rows), "days": len(days), "by kind": {
        k: {"troubles": sum(r["kind"] == k for r in rows)} | {m: float(np.mean([r[m]["in3"] for r in rows if r["kind"] == k])) for m in cols} for k in kinds}}
    for key in ("in3", "first"):
        point, drawn = shares(key)
        out[key] = point
        out[f"lead {key}"] = {m: [point["new"] - point[m], *map(float, np.percentile(drawn["new"] - drawn[m], [2.5, 97.5]))] for m in cols[1:]}
        out[f"range {key}"] = list(map(float, np.percentile(drawn["new"], [2.5, 97.5])))
    out["question 1"] = {"beats shipped": out["lead in3"]["shipped"][1] > 0}
    out["question 2"] = {f"beats {m}": out["lead in3"][m][1] > 0 for m in METHODS[3:]}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-059: natural troubles of real drones.")
    p.add_argument("--labels", required=True, type=Path, help="mapping.json of the data set")
    p.add_argument("--tables", required=True, type=Path)
    p.add_argument("--fetch", action="store_true", help="download the flights and turn them into tables")
    p.add_argument("--practice", action="store_true", help="the days for practice instead of the test")
    p.add_argument("--ordinary", type=int, default=0, help="this many moments of flights without trouble instead of the test")
    p.add_argument("--json", type=Path)
    args = p.parse_args(argv)
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    if args.fetch:
        print("\n".join(fetch(args.tables, labels)) or "all read")
        return
    if not args.json or args.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(args.tables, labels, args.practice, args.ordinary)
    args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("cases", "left out")}, indent=1))


if __name__ == "__main__":
    main()
