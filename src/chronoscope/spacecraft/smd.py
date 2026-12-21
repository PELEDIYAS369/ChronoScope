"""
EXP-033: ranking channels in short faults, and live alerts, on the Server Machine Dataset (28 real servers, MIT).

CLI:
    python -m src.chronoscope.spacecraft.smd fetch --data <dir>
    python -m src.chronoscope.spacecraft.smd rank --data <dir> --json a.json
    python -m src.chronoscope.spacecraft.smd alerts --data <dir> --json b.json
``rank`` and ``alerts`` refuse to run if their output file exists (run once).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import nasa_smap as ns
from src.chronoscope.spacecraft import short_faults

URL = "https://raw.githubusercontent.com/NetManAIOps/OmniAnomaly/master/ServerMachineDataset/{part}/{name}.txt"
MACHINES = [f"machine-{g}-{i}" for g, n in ((1, 8), (2, 9), (3, 11)) for i in range(1, n + 1)]
PARTS = ("train", "test", "interpretation_label")
SHORT = 120  # minutes: the verdict uses faults of at most 2 hours
T, K = 6.0, 7.0  # EXP-032's settings
SD_MIN = 1e-6
SEED = 33
N_BOOT = 10_000
T0 = pd.Timestamp("2020-01-01")  # the files hold no times; one sample a minute
METHODS = ("R", "B", "S")


@dataclass
class Machine:
    name: str
    values: np.ndarray  # train then test, (samples, channels)
    n_train: int
    faults: list[tuple[int, int, set[int]]]  # test rows from a to b (included), labelled channels from 0


def read_faults(text: str, n_test: int) -> list[tuple[int, int, set[int]]]:
    """Lines like '15849-16368:1,9,10' (channels from 1); an end past the file is cut to its last row."""
    out = []
    for line in text.split():
        span, channels = line.split(":")
        a, b = map(int, span.split("-"))
        out.append((a, min(b, n_test - 1), {int(c) - 1 for c in channels.split(",")}))
    return out


def load(root: str, name: str) -> Machine:
    train, test = (np.loadtxt(Path(root) / p / f"{name}.txt", delimiter=",") for p in ("train", "test"))
    faults = read_faults((Path(root) / "interpretation_label" / f"{name}.txt").read_text(), len(test))
    return Machine(name, np.vstack([train, test]), len(train), faults)


def fetch(root: str) -> str:
    """Download what is missing; returns one SHA-256 over all files."""
    def get(job):
        part, name = job
        path = Path(root) / part / f"{name}.txt"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(URL.format(part=part, name=name), timeout=120) as r:
                path.write_bytes(r.read())
        return f"{part}/{name} {hashlib.sha256(path.read_bytes()).hexdigest()}\n"

    with ThreadPoolExecutor(8) as ex:
        lines = list(ex.map(get, [(p, m) for p in PARTS for m in MACHINES]))
    return hashlib.sha256("".join(lines).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# Test A: ranking
# --------------------------------------------------------------------------- #


def baseline_score(v: np.ndarray, a: int, b: int) -> float:
    past = v[max(0, a - short_faults.MAX_PAST):a]
    return float(np.abs(v[a:b] - past.mean()).max() / max(past.std(), SD_MIN))


def shipped_scores(m: Machine) -> list[np.ndarray]:
    """The pilot's ``rank`` on a store of the machine; a channel it does not rank comes last."""
    from src.chronoscope.pilot.ranking import rank
    from src.chronoscope.pilot.store import Store

    t = pd.date_range(T0, periods=len(m.values), freq="min")
    names = [f"c{i:02d}" for i in range(m.values.shape[1])]
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder, create=True)
        store.append({c: pd.Series(m.values[:, i], index=t) for i, c in enumerate(names)})
        out = []
        for a, b, _ in m.faults:
            got = {r.channel: r.score for r in rank(store, t[m.n_train + a], t[m.n_train + b]).ranked}
            out.append(np.array([got.get(c, -np.inf) for c in names]))
    return out


def top_share(score: np.ndarray, labelled: set[int], tie: np.ndarray) -> tuple[float, bool]:
    """(share of the top n places holding a labelled channel, n = how many are labelled; is the first one labelled)."""
    order = np.lexsort((tie, -score))
    n = len(labelled)
    return len(labelled & set(order[:n].tolist())) / n, int(order[0]) in labelled


def rank_machine(job: tuple[str, str]) -> list[dict]:
    m = load(*job)
    shipped = shipped_scores(m)
    rng = np.random.default_rng([SEED, MACHINES.index(m.name)])
    rows, c = [], m.values.shape[1]
    for (a, b, labelled), s in zip(m.faults, shipped):
        lo, hi, tie = m.n_train + a, m.n_train + b + 1, rng.permutation(c)
        scores = {"R": np.array([short_faults.score(m.values[:, i], lo, hi) for i in range(c)]),
                  "B": np.array([baseline_score(m.values[:, i], lo, hi) for i in range(c)]), "S": s}
        row = {"machine": m.name, "start": a, "length": b - a + 1, "labelled": len(labelled), "chance": len(labelled) / c}
        for k in METHODS:
            row[k], row[k + "_first"] = top_share(scores[k], labelled, tie)
        rows.append(row)
    return rows


def machine_ci(rows: list[dict], x: str, y: str, n: int = N_BOOT, seed: int = SEED) -> list[float]:
    """95% CI of the mean over faults of x - y, resampling machines."""
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(r["machine"], []).append(r[x] - r[y])
    total, count = np.array([sum(v) for v in by.values()]), np.array([len(v) for v in by.values()])
    i = np.random.default_rng(seed).integers(0, len(by), size=(n, len(by)))
    d = total[i].sum(1) / count[i].sum(1)
    return [float(q) for q in np.percentile(d, [2.5, 97.5])]


def summary(rows: list[dict]) -> dict:
    keys = [k + s for k in METHODS for s in ("", "_first")] + ["chance"]
    return {"faults": len(rows), "machines": len({r["machine"] for r in rows}),
            **{k: float(np.mean([r[k] for r in rows])) for k in keys},
            "R_minus_B": machine_ci(rows, "R", "B"), "R_minus_S": machine_ci(rows, "R", "S")}


def test_rank(root: str) -> dict:
    with ProcessPoolExecutor(4) as ex:
        rows = [r for rs in ex.map(rank_machine, [(root, m) for m in MACHINES]) for r in rs]
    out = {"short": summary([r for r in rows if r["length"] <= SHORT]), "all": summary(rows)}
    out["pass"] = {"rule1_R_above_B": out["short"]["R_minus_B"][0] > 0, "rule2_R_above_S": out["short"]["R_minus_S"][0] > 0}
    out["pass"]["all"] = all(out["pass"].values())
    out["per_fault"] = rows
    return out


# --------------------------------------------------------------------------- #
# Test B: live alerts
# --------------------------------------------------------------------------- #


def triggers(values: np.ndarray, n_ref: int, t: float = T, k: float = K) -> tuple[np.ndarray, np.ndarray]:
    """EXP-032's rule and the threshold, any channel, on the rows after the first ``n_ref`` (the reference)."""
    m, b = np.zeros((2, len(values) - n_ref), bool)
    for x in values.T:
        for err in (ns.jump_error(x), ns.envelope_error(x)):
            ref = np.sort(err[:n_ref][err[:n_ref] >= 0])
            m |= ns.rarities(err[n_ref:], ref) >= t
        b |= np.abs(x[n_ref:] - x[:n_ref].mean()) / max(x[:n_ref].std(), SD_MIN) > k
    return m, b


def alert_machine(job: tuple[str, str]) -> tuple[dict, dict]:
    m = load(*job)
    ch = ns.Channel(m.name, "SMD", np.zeros(0), np.zeros(len(m.values) - m.n_train), [f[:2] for f in m.faults], [])
    return tuple(ns.score_channel(ch, x, warm=0) for x in triggers(m.values, m.n_train))


def test_alerts(root: str) -> dict:
    with ProcessPoolExecutor(4) as ex:
        rule, threshold = zip(*ex.map(alert_machine, [(root, m) for m in MACHINES]))
    out = {"settings": {"T": T, "k": K}, "rule": ns.pooled(list(rule)), "threshold": ns.pooled(list(threshold)),
           "f_diff_ci": ns.boot_diff(list(rule), list(threshold), n=N_BOOT, seed=SEED)}
    out["pass"] = {"rule1_f_ci_above_0": out["f_diff_ci"][0] > 0,
                   "rule2_half_found": out["rule"]["found"] * 2 >= out["rule"]["anomalies"]}
    out["pass"]["all"] = all(out["pass"].values())
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("fetch", "rank", "alerts"):
        p = sub.add_parser(name)
        p.add_argument("--data", required=True)
        if name != "fetch":
            p.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        print(f"{len(MACHINES) * len(PARTS)} files, digest {fetch(a.data)}")
        return
    out = Path(a.json)
    if out.exists():
        raise SystemExit(f"{out} exists: the test is run once")
    res = test_rank(a.data) if a.cmd == "rank" else test_alerts(a.data)
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "per_fault"}, indent=1))


if __name__ == "__main__":
    main()
