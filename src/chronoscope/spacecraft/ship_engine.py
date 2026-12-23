"""
EXP-047: slowly growing faults on a real ship engine (zenodo 19857425), as shipped (A) and with the load allowed for (B).

    python -m src.chronoscope.spacecraft.ship_engine --data Marine_Engine_Fault_Data_v1.zip --json t.json   # run once
"""

from __future__ import annotations

import argparse
import json
import zipfile
from concurrent.futures import ProcessPoolExecutor
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.nasa_smap import ENVELOPE
from src.chronoscope.spacecraft.operating import adjusted_score, late_shift
from src.chronoscope.spacecraft.short_faults import plant_score

SEED = 47
STEP = 2  # seconds
WINDOWS = {"10 min": 300, "30 min": 900, "60 min": 1_800}
MAIN = "30 min"
BEFORE = 900
LEAST, LEAD, CHANCE = 9, 3, 0.01
CONDITION = ["Engine Speed", "Water Brake Weight"]
NOT_CHANNELS = ["Time", "Time_abs", "Time_rel", "Anomaly State"]
LABEL = "Anomaly State"
PARTS = {
    "AF_Clogging": ["Compressor Filter Loss", "Charge Air Press.", "Charge Air IC Air Temp. In"],
    "AC_Fouling": ["Charge Air IC Air Temp. Out", "Charge Air IC Cooling Water Temp. In", "Charge Air IC Cooling Water Temp. Out",
                   "Charge Air IC Cooling water flow", "Loss in Charge Air IC"],
    "Pump_Cavitation": ["Fresh Cooling Water Press.", "Sea Cooling Water Press.", "Engine Cooling water flow", "LO Cooling water flow",
                        "Charge Air IC Cooling water flow", "TCH LO Cooling water flow"],
    "Turbine_Degradation": ["Turbine Back Pressure", "Exh.Gas Temp. Turbine In", "Exh.Gas Temp. Turbine Out", "TCH Power"],
}
SCORES = ("A", "B", "Z", "late shift, load allowed for", "A with late shift, no load fit")


def read(data: str) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """(the reference recording, the runs with a normal and a faulty part by name)."""
    z, ref, runs = zipfile.ZipFile(data), None, {}
    for n in sorted(z.namelist()):
        kind, name = n.split("/")[-2:] if n.count("/") >= 2 else ("", n.split("/")[-1])
        if name == "Reference_Data.csv" or (kind in PARTS and name.endswith(".csv")):
            with z.open(n) as fh:
                df = pd.read_csv(fh, skiprows=[1, 2]).rename(columns=str.strip)
            if kind:
                runs[f"{kind}/{name[:-4]}"] = df
            else:
                ref = df
    return ref, runs


def history(ref: pd.DataFrame, runs: dict[str, pd.DataFrame], name: str, channel: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, int] | None:
    """(values, operating condition, samples to avoid, first faulty sample) of one channel for one run, or None without data.
    The past: the reference, the normal parts of the other runs, the run's own normal part."""
    own = runs[name]
    fault = int(np.argmax(own[LABEL].to_numpy() > 0))
    pieces = [ref] + [r.iloc[:int(np.argmax(r[LABEL].to_numpy() > 0))] for k, r in runs.items() if k != name] + [own]
    pieces = [p for p in pieces if channel in p and p[channel].notna().all()]
    if not any(p is own for p in pieces):
        return None
    v = np.concatenate([p[channel].to_numpy(float) for p in pieces])
    cond = np.concatenate([p[CONDITION].to_numpy(float) for p in pieces])
    avoid = np.zeros(len(v), bool)
    at = np.cumsum([0] + [len(p) for p in pieces[:-1]])
    for s in at[1:]:
        avoid[s:s + ENVELOPE] = True  # the first samples after a join still look back across it
    return v, cond, avoid, int(at[-1]) + fault


def z_score(v: np.ndarray, a: int, b: int) -> float:
    return float(np.abs(v[a:b] - v[:a].mean()).max() / max(v[:a].std(), 1e-9))


def scores(v: np.ndarray, cond: np.ndarray, avoid: np.ndarray, a: int, n: int) -> list[float]:
    b = a + n
    plain = plant_score(v, a, b, avoid)
    best, shift = adjusted_score(v, cond, a, b, BEFORE, avoid)
    return [plain, best, z_score(v, a, b), shift, max(plain, late_shift(v[:b], a, b, BEFORE, avoid))]


def _run(job: tuple[str, str]) -> dict:
    data, name = job
    ref, runs = read(data)
    part = PARTS[name.split("/")[0]]
    channels = [c for c in runs[name] if c not in NOT_CHANNELS + CONDITION]
    got = {c: h for c in channels if (h := history(ref, runs, name, c)) is not None}
    if missing := [c for c in part if c not in channels]:
        raise ValueError(f"{name}: no such channel: {missing}")
    names, tie = list(got), np.random.default_rng([SEED, sorted(runs).index(name)]).permutation(len(got))
    row = {"run": name, "channels": len(names), "of the part": sum(c in part for c in names)}
    for label, n in WINDOWS.items():
        s = np.array([scores(*got[c], n) for c in names])
        row[label] = {}
        for k, m in enumerate(SCORES):
            order = [names[i] for i in np.lexsort((tie, -s[:, k]))]
            row[label][m] = {"first": order[0] in part, "in3": any(c in part for c in order[:3]), "top3": order[:3],
                             "best place": min(i + 1 for i, c in enumerate(order) if c in part)}
    return row


def chance(rows: list[dict], right: int) -> float:
    """Probability that random orders are right for at least ``right`` runs."""
    p = np.array([1.0])
    for r in rows:
        hit = 1 - comb(r["channels"] - r["of the part"], 3) / comb(r["channels"], 3)
        p = np.convolve(p, [1 - hit, hit])
    return float(p[right:].sum())


def summary(rows: list[dict]) -> dict:
    right = {w: {m: sum(r[w][m]["in3"] for r in rows) for m in SCORES} for w in WINDOWS}
    a, b = right[MAIN]["A"], right[MAIN]["B"]
    out = {"runs": len(rows), "right": right, "first channel right": {m: sum(r[MAIN][m]["first"] for r in rows) for m in SCORES},
           "chance": {"A": chance(rows, a), "B": chance(rows, b)}}
    out["question 1"] = "PASS" if a >= LEAST and out["chance"]["A"] < CHANCE else "FAIL"
    out["question 2"] = "PASS" if b >= LEAST and out["chance"]["B"] < CHANCE and b >= a + LEAD else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-047: slow faults on a ship engine.")
    p.add_argument("--data", required=True)
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    with zipfile.ZipFile(a.data) as z:
        names = sorted(f"{n.split('/')[-2]}/{n.split('/')[-1][:-4]}" for n in z.namelist() if n.endswith(".csv") and n.split("/")[-2] in PARTS)
    with ProcessPoolExecutor(4) as ex:
        rows = list(ex.map(_run, [(a.data, n) for n in names]))
    out = summary(rows)
    a.json.write_text(json.dumps({**out, "rows": rows}, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
