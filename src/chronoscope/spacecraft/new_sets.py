"""
EXP-034: the range alert (range_alert.py) on three datasets never used before: QAPPD (helicopter testbed), RCF-Power
(electricity stations with induced faults) and PSM (company servers). Each is run once.

    python -m src.chronoscope.spacecraft.new_sets fetch --root <dir>
    python -m src.chronoscope.spacecraft.new_sets test --root <dir> --json out.json
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import pickle
import urllib.request
import zipfile
from dataclasses import dataclass
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.detect import corrected_f, intervals
from src.chronoscope.spacecraft.nasa_smap import _rarity, envelope_error, jump_error
from src.chronoscope.spacecraft.range_alert import alerts

ZENODO = "https://zenodo.org/api/records/{}/files/{}/content"
PSM = "https://raw.githubusercontent.com/eBay/RANSynCoders/main/data/{}.csv"
SETS = ("QAPPD", "RCF", "PSM")
STATIONS = ("station1_normal", "station2_medium", "station3_high")
POWER = ("voltage_V", "current_A", "power_W", "frequency_Hz", "power_factor")
DAY = 86_400
PSM_PARTS = 10
K = 10.5  # B: SDs from the mean; best on SMAP, MSL, SMD and CATS with M's goal
T_OLD = 6.0  # O: EXP-032's rarity
MERGE = 250
WARM = 250
SEED = 34
N_BOOT = 10_000
RULES = ("M", "B", "O")
KEYS = ("found", "faults", "false", "free", "quiet")


@dataclass
class System:
    past: np.ndarray  # samples x channels
    new: np.ndarray
    label: np.ndarray  # of the new samples
    unit: np.ndarray  # which resampling unit each new sample belongs to


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #


class _ArraysOnly(pickle.Unpickler):
    """Pickle files can run code; this reads numpy arrays and pandas frames of numbers and refuses anything else."""

    def find_class(self, module, name):
        if module.split(".")[0] in ("numpy", "pandas") and name in (
                "_reconstruct", "ndarray", "dtype", "_frombuffer", "scalar", "DataFrame", "BlockManager", "new_block",
                "_unpickle_block", "Index", "RangeIndex", "_new_Index", "Series", "SingleBlockManager"):
            return super().find_class(module, name)
        if (module, name) == ("builtins", "slice"):
            return slice
        raise pickle.UnpicklingError(f"{module}.{name} is not allowed")


def read_pickle(data: bytes) -> np.ndarray:
    return np.asarray(_ArraysOnly(io.BytesIO(data)).load(), float)


def fill(x: np.ndarray) -> np.ndarray:
    """Missing values repeat the last one (or, at the start, the first)."""
    return pd.DataFrame(x).ffill().bfill().fillna(0.0).to_numpy(float)


def load(root: str, name: str, i: int) -> System:
    d = Path(root)
    if name == "QAPPD":
        past, new, label = (read_pickle((d / f"{p}_{i + 1}.pkl").read_bytes()) for p in ("train", "test", "test_label"))
        label = label.reshape(len(new), -1).max(1) > 0
        return System(fill(past), fill(new), label, np.zeros(len(new), int))
    if name == "RCF":
        with zipfile.ZipFile(d / "rcf.zip") as z:
            path = next(n for n in z.namelist() if n.endswith(f"{STATIONS[i]}_features.csv"))
            t = pd.read_csv(z.open(path), usecols=[*POWER, "anomaly"])
        x, label = fill(t[list(POWER)].to_numpy(float)), t["anomaly"].to_numpy() > 0
        return System(x[:DAY][~label[:DAY]], x[DAY:], label[DAY:], np.arange(len(x) - DAY) // DAY)
    past, new, label = (pd.read_csv(d / f"{p}.csv").iloc[:, 1:].to_numpy(float) for p in ("train", "test", "test_label"))
    return System(fill(past), fill(new), label[:, 0] > 0, np.arange(len(new)) * PSM_PARTS // len(new))


def fetch(root: str) -> dict[str, str]:
    """Download what is missing; SHA-256 of every file."""
    d = Path(root)
    d.mkdir(parents=True, exist_ok=True)
    urls = {f"{p}_{i}.pkl": ZENODO.format(24590864, f"{p}_{i}.pkl") for i in range(1, 11)
            for p in ("train", "test", "test_label")}
    urls |= {"rcf.zip": ZENODO.format(20565892, "ZENODO_UPLOAD_v1.0.zip")}
    urls |= {f"{p}.csv": PSM.format(p) for p in ("train", "test", "test_label")}
    for f, u in urls.items():
        if not (d / f).exists():
            with urllib.request.urlopen(u, timeout=300) as r:
                (d / f).write_bytes(r.read())
    return {f: hashlib.sha256((d / f).read_bytes()).hexdigest() for f in sorted(urls)}


# --------------------------------------------------------------------------- #
# The three rules
# --------------------------------------------------------------------------- #


def channel_triggers(past: np.ndarray, new: np.ndarray) -> dict[str, np.ndarray]:
    """M, B and O on one channel."""
    sd = past.std() if past.max() > past.min() else max(0.01 * np.abs(past).max(), 1e-9)
    n, both = len(past), np.r_[past, new]
    old = [_rarity(e[n:], e[:n]) for e in (jump_error(both), envelope_error(both))]
    return {"M": alerts(past, new), "B": np.abs(new - past.mean()) > K * sd, "O": np.maximum(*old) >= T_OLD}


def counts(s: System, trigger: np.ndarray, warm: int = WARM) -> np.ndarray:
    """Units x KEYS. A fault and an incident belong to the unit they start in."""
    trigger = trigger.copy()
    trigger[:warm] = False
    out = np.zeros((s.unit.max() + 1, len(KEYS)))
    seen = np.r_[0, np.cumsum(s.label)]
    alarm = np.zeros(len(trigger), bool)
    for a, b in intervals(trigger, MERGE):
        alarm[a:b + 1] = True
        out[s.unit[a], 2] += seen[b + 1] == seen[a]
    for a, b in intervals(s.label, 0):
        out[s.unit[a], 0] += alarm[a:b + 1].any()
        out[s.unit[a], 1] += 1
    free = ~s.label
    free[:warm] = False
    out[:, 3] = np.bincount(s.unit, free, len(out))
    out[:, 4] = np.bincount(s.unit, free & ~alarm, len(out))
    return out


def run_system(root: str, job: tuple[str, int]) -> dict[str, np.ndarray]:
    s = load(root, *job)
    hit = {r: np.zeros(len(s.new), bool) for r in RULES}
    for c in range(s.new.shape[1]):
        for r, t in channel_triggers(s.past[:, c], s.new[:, c]).items():
            hit[r] |= t
    return {r: counts(s, t) for r, t in hit.items()}


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #


def f_half(total: np.ndarray) -> np.ndarray:
    """Corrected F0.5 from (..., KEYS) totals."""
    tnr = np.divide(total[..., 4], total[..., 3], out=np.ones(total.shape[:-1]), where=total[..., 3] > 0)
    return corrected_f(total[..., 0], total[..., 1], total[..., 2], tnr)


def mean_diff_ci(a: list[np.ndarray], b: list[np.ndarray], n: int = N_BOOT, seed: int = SEED) -> list[float]:
    """95% CI of the mean over sets of F(a) - F(b), resampling units within each set."""
    rng = np.random.default_rng(seed)
    d = np.zeros(n)
    for x, y in zip(a, b):
        i = rng.integers(0, len(x), (n, len(x)))
        d += (f_half(x[i].sum(1)) - f_half(y[i].sum(1))) / len(a)
    return [float(q) for q in np.percentile(d, [2.5, 97.5])]


def summary(units: dict[str, dict[str, np.ndarray]]) -> dict:
    """``units[set][rule]`` = units x KEYS."""
    out: dict = {"sets": {}, "mean": {}}
    for name, rules in units.items():
        out["sets"][name] = {}
        for r, u in rules.items():
            t = u.sum(0)
            out["sets"][name][r] = {k: int(v) for k, v in zip(KEYS, t)} | {
                "f": float(f_half(t)), "recall": t[0] / max(t[1], 1), "precision": t[0] / max(t[0] + t[2], 1),
                "units": len(u)}
    for r in RULES:
        out["mean"][r] = {k: float(np.mean([s[r][k] for s in out["sets"].values()])) for k in ("f", "recall", "precision")}
    for other in "BO":
        out[f"M_minus_{other}_ci95"] = mean_diff_ci(*([u[r] for u in units.values()] for r in ("M", other)))
    m = out["mean"]["M"]
    out["rules"] = [out["M_minus_B_ci95"][0] > 0, m["recall"] >= 0.5, m["precision"] >= 0.5]
    out["pass"] = all(out["rules"])
    return out


def test(root: str, processes: int = 4) -> dict:
    jobs = [("RCF", i) for i in range(3)] + [("PSM", 0)] + [("QAPPD", i) for i in range(10)]
    if processes > 1:
        with Pool(processes) as pool:
            got = pool.map(partial(run_system, root), jobs, chunksize=1)
    else:
        got = [run_system(root, j) for j in jobs]
    return summary({n: {r: np.concatenate([g[r] for j, g in zip(jobs, got) if j[0] == n]) for r in RULES} for n in SETS})


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=("fetch", "test"))
    p.add_argument("--root", required=True)
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.cmd == "fetch":
        sha = fetch(a.root)
        print(json.dumps(sha, indent=1))
        print("digest", hashlib.sha256("".join(f"{k} {v}\n" for k, v in sha.items()).encode()).hexdigest())
        return
    if a.json is None or a.json.exists():
        raise SystemExit("give a new --json file: the test is run once")
    res = test(a.root)
    a.json.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
