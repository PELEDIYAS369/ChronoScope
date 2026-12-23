"""
EXP-055: a channel that never moved before the fault has no size to compare its move with. Does holding its score at ten
times beyond its past (``short_faults.STILL``) order the channels better?

The data, the 60 seconds after the fault and the counting are those of EXP-054 (``short_history``). ``new`` is the score
with this change (tested once, failed narrowly, not in use), ``shipped`` the one of EXP-054, ``z`` the largest z-score, ``baro`` the published method with its own
preparation: memory in megabytes, and channels left out that hardly ever change or do not belong to a service.
"""

from __future__ import annotations

import argparse
import json
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from src.chronoscope.spacecraft import short_history as sh
from src.chronoscope.spacecraft.short_faults import STILL, plant_score

SETS = {"practice": ["RE1-OB", "RE1-SS", "RE1-TT", "RE2-OB", "RE2-SS", "RE2-TT"], "test": ["RE3-OB", "RE3-SS", "RE3-TT"]}
METHODS = ("new", "shipped", "z", "baro")
NO_SERVICE = ("main_", "PassthroughCluster_", "redis_", "rabbitmq", "queue", "session", "istio-proxy")


def baro(channels: list[str], v: np.ndarray, a: int, b: int) -> np.ndarray:
    v = v / np.array([1e6 if c.endswith("_mem") else 1.0 for c in channels])
    past, now = v[:a], v[a:b]
    q1, middle, q3 = np.percentile(past, [25, 50, 75], axis=0)
    kept = np.array(["frontend-external" not in c and not c.startswith(NO_SERVICE) for c in channels])
    kept &= ((past != past[0]).mean(0) > 0.1) & ((now != now[0]).mean(0) > 0.1)
    return np.where(kept, ((now - middle) / np.where(q3 > q1, q3 - q1, 1.0)).max(0), -np.inf)


def one(job: tuple[str, str, str]) -> dict:
    path, name, inject = job
    with zipfile.ZipFile(path) as z:
        channels, v, a = sh.table(z.read(name), float(z.read(inject).split()[0]))
    right, fault = name.split("/")[-3].split("_")[:2]
    out = {"set": Path(path).stem, "service": right, "fault": fault, "history": a}
    if a < 2 * sh.WINDOW or len(v) - a < sh.WINDOW:
        return {**out, "left out": True}
    b = a + sh.WINDOW
    mean, sd = v[:a].mean(0), v[:a].std(0)
    s = {
        "new": np.array([plant_score(v[:, c], a, b, still=STILL) for c in range(v.shape[1])]),
        "shipped": np.array([plant_score(v[:, c], a, b) for c in range(v.shape[1])]),
        "z": np.where(sd > 1e-9, np.abs(v[a:b] - mean).max(0) / np.maximum(sd, 1e-9), 0.0),
        "baro": baro(channels, v, a, b),
    }
    tie = np.random.default_rng(sh.SEED).permutation(len(channels))
    return {**out, "services": len({sh.service(c) for c in channels}), "still": float(np.mean(np.ptp(v[:a], axis=0) == 0)),
            **{m: sh.place(channels, x, right, tie) for m, x in s.items()}}


def summary(rows: list[dict]) -> dict:
    left, rows = [r for r in rows if "left out" in r], [r for r in rows if "left out" not in r]
    out: dict = {"cases": len(rows), "left out": len(left), "still": float(np.mean([r["still"] for r in rows])),
                 "history": np.percentile([r["history"] for r in rows], [0, 50, 100]).tolist(),
                 "chance": {"first": float(np.mean([1 / r["services"] for r in rows])),
                            "in3": float(np.mean([min(1, 3 / r["services"]) for r in rows]))},
                 "all": {m: sh.share(rows, m) for m in METHODS}}
    for key in ("set", "fault"):
        out[f"by {key}"] = {k: {m: sh.share([r for r in rows if r[key] == k], m) for m in METHODS}
                            | {"cases": sum(r[key] == k for r in rows)} for k in sorted({r[key] for r in rows})}
    out["lead first"], out["lead in3"] = ({m: sh.lead(rows, m, k) for m in METHODS[1:]} for k in (1, 3))
    out["question 1"] = {"first more often than shipped": out["lead first"]["shipped"][1] > 0,
                         "first three not less often": out["all"]["new"]["in3"] >= out["all"]["shipped"]["in3"]}
    out["question 2"] = {"not behind z in the first three": out["lead in3"]["z"][2] >= 0,
                         "not behind baro in the first three": out["lead in3"]["baro"][2] >= 0,
                         "three times chance": out["all"]["new"]["in3"] >= 3 * out["chance"]["in3"]}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def run(folder: Path, part: str, workers: int = 3) -> dict:
    jobs = [(str(folder / f"{s}.zip"), *c) for s in SETS[part] for c in sh.cases(folder / f"{s}.zip")]
    if workers:
        with ProcessPoolExecutor(workers) as ex:
            rows = list(ex.map(one, jobs, chunksize=4))
    else:
        rows = [one(j) for j in jobs]
    return {**summary(rows), "rows": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-055: channels that never moved before the fault.")
    p.add_argument("part", choices=["fetch", "practice", "test"])
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--json", type=Path)
    p.add_argument("--set", choices=SETS["test"], help="only for fetch")
    args = p.parse_args(argv)
    if args.part == "fetch":
        return sh.fetch(args.set, args.data)
    if not args.json or args.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(args.data, args.part)
    args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
