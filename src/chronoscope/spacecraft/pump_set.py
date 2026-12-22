"""
EXP-035: the relation alert (relation_alert.py) on SKAB, 34 runs of a real water circuit with a pump. Run once.

    git clone https://github.com/waico/SKAB <dir>
    python -m src.chronoscope.spacecraft.pump_set digest --root <dir>/data
    python -m src.chronoscope.spacecraft.pump_set test --root <dir>/data --json out.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.new_sets import KEYS, System, counts, f_half, fill, mean_diff_ci
from src.chronoscope.spacecraft.range_alert import alerts
from src.chronoscope.spacecraft.relation_alert import system_alerts

RUNS = [f"{d}/{i}.csv" for d, a, b in (("valve1", 0, 16), ("valve2", 0, 4), ("other", 1, 15)) for i in range(a, b)]
NOT_CHANNELS = ["datetime", "anomaly", "changepoint"]
N_CHANNELS = 8
PAST = 400
K = 9.0  # B: SDs from the mean; best on the seven sets used before
SEED = 35
RULES = ("R", "M", "B")


def load(path: Path) -> tuple[System, int]:
    """One run, and how many samples of its past are labelled."""
    t = pd.read_csv(path, sep=";")
    channels = t.drop(columns=NOT_CHANNELS)
    if channels.shape[1] != N_CHANNELS:
        raise ValueError(f"{path}: expected {N_CHANNELS} channels, found {list(channels)}")
    x, label = fill(channels.to_numpy(float)), t["anomaly"].to_numpy() > 0
    s = System(x[:PAST], x[PAST:], label[PAST:], np.zeros(len(x) - PAST, int))
    return s, int(label[:PAST].sum())


def triggers(s: System) -> dict[str, np.ndarray]:
    past, new = s.past, s.new
    sd = np.where(np.ptp(past, axis=0) > 0, past.std(0), np.maximum(0.01 * np.abs(past).max(0), 1e-9))
    return {"R": system_alerts(past, new),
            "M": np.any([alerts(past[:, c], new[:, c]) for c in range(new.shape[1])], axis=0),
            "B": (np.abs(new - past.mean(0)) > K * sd).any(1)}


def digest(root: Path) -> str:
    return hashlib.sha256("".join(
        f"{f} {hashlib.sha256((root / f).read_bytes()).hexdigest()}\n" for f in RUNS).encode()).hexdigest()


def test(root: Path) -> dict:
    units: dict[str, list[np.ndarray]] = {r: [] for r in RULES}
    labelled = 0
    for f in RUNS:
        s, n = load(root / f)
        labelled += n
        for r, t in triggers(s).items():
            units[r].append(counts(s, t, warm=0))
    u = {r: np.concatenate(v) for r, v in units.items()}
    out: dict = {"labelled_past_samples": labelled}
    for r in RULES:
        t = u[r].sum(0)
        out[r] = {k: int(v) for k, v in zip(KEYS, t)} | {
            "f": float(f_half(t)), "recall": t[0] / max(t[1], 1), "precision": t[0] / max(t[0] + t[2], 1),
            "runs": {f: [int(v) for v in row[:3]] for f, row in zip(RUNS, u[r])}}
    for other in "MB":
        out[f"R_minus_{other}_ci95"] = mean_diff_ci([u["R"]], [u[other]], seed=SEED)
    out["rules"] = [bool(ok) for ok in (
        out["R_minus_B_ci95"][0] > 0, out["R"]["recall"] >= 0.5, out["R"]["precision"] >= 0.5)]
    out["pass"] = all(out["rules"])
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=("digest", "test"))
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.cmd == "digest":
        print(digest(a.root))
        return
    if a.json is None or a.json.exists():
        raise SystemExit("give a new --json file: the test is run once")
    res = test(a.root)
    a.json.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
