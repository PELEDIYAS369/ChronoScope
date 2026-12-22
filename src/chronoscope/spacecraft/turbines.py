"""
EXP-037: slow-fault alerts on real wind turbines (CARE to Compare, zenodo 15846963, CC BY-SA 4.0).

``python -m src.chronoscope.spacecraft.turbines CARE_To_Compare.zip PUBLISHED_RESULTS A`` scores wind farm A (development);
``B C`` was the test, run once. PUBLISHED_RESULTS is the folder "notebooks/CARE to Compare/results" of the dataset authors'
repository (github.com/AEFDI/EnergyFaultDetector), which holds their detector's result for every recording.
"""

from __future__ import annotations

import json
import sys
import zipfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.drift_alert import CUT, drift_alerts
from src.chronoscope.spacecraft.range_alert import alerts

FIXED = 2.75  # threshold in SDs, and share of the past for the calibrated one: both the best on farm A
SHARE = 0.85
ALARM = 72  # alerts must outweigh quiet samples by this many
N_BOOT = 10_000
SEED = 37
PARTS = ("coverage", "early", "accuracy")


def table(z: zipfile.ZipFile, name: str, **kwargs) -> pd.DataFrame:
    with z.open(f"CARE_To_Compare/{name}") as f:
        return pd.read_csv(f, sep=";", encoding="latin-1", **kwargs)


def recording(path: str, farm: str, event: int) -> dict:
    """One recording: normal past, everything after it, which of that is normal operation, and the sample ids."""
    with zipfile.ZipFile(path) as z:
        about = table(z, f"Wind Farm {farm}/feature_description.csv")
        yes = {k: set(about.sensor_name[about[k].astype(str).str.strip().str.lower() == "true"]) for k in ("is_angle", "is_counter")}
        name = f"Wind Farm {farm}/datasets/{event}.csv"
        names = set(about.sensor_name)
        use = [c for c in table(z, name, nrows=0).columns
               if (c.endswith("_avg") or c in names) and c.removesuffix("_avg") not in yes["is_counter"]]
        x = table(z, name, usecols=["id", "train_test", "status_type_id", *use], dtype=dict.fromkeys(use, np.float32))
    columns = []
    for c in use:
        v = x[c].to_numpy(float)
        if c.removesuffix("_avg") in yes["is_angle"]:
            columns += [np.sin(np.deg2rad(v)), np.cos(np.deg2rad(v))]
        else:
            columns.append(v)
    values = pd.DataFrame(np.column_stack(columns)).ffill().fillna(0.0).to_numpy()
    train, normal = (x.train_test == "train").to_numpy(), (x.status_type_id == 0).to_numpy()
    # farm A's status in the stretch to judge was written afterwards from the failure log, so it is not used there
    later = np.ones(int((~train).sum()), bool) if farm == "A" else normal[~train]
    return {"past": values[train & normal], "new": values[~train], "normal": later, "id": x.id.to_numpy()[~train]}


def held(alert: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Alerts found on normal samples only; in between the last state stays."""
    last = np.maximum.accumulate(np.where(normal, np.arange(len(normal)), -1))
    full = np.zeros(len(normal), bool)
    full[normal] = alert
    return np.where(last >= 0, full[np.maximum(last, 0)], False)


def f_half(hit: float, false: float, missed: float) -> float:
    return 0.0 if hit == 0 else 1.25 * hit / (1.25 * hit + 0.25 * missed + false)


def early_weights(n: int) -> np.ndarray:
    """1 for the first quarter of the event, then falling to 0, as in the authors' code."""
    x = np.linspace(0, 4, 4 * n)
    return np.where(np.arange(4 * n) < n, 1.0, (4 - x) / 3)[::4]


def score(alert: np.ndarray, normal: np.ndarray, start: int, end: int, failure: bool) -> dict:
    """The authors' measures for one recording; the event is ``start`` to ``end``, both included."""
    truth = np.zeros(len(alert), bool)
    truth[start:end + 1] = failure
    hit, false, missed = (int((a & b & normal).sum()) for a, b in ((alert, truth), (alert, ~truth), (~alert, truth)))
    level = top = 0
    for a in alert[:end + 1][normal[:end + 1]]:
        level = min(level + 1, 1000) if a else max(level - 1, 0)
        top = max(top, level)
    w = early_weights(end - start + 1)
    return {"coverage": f_half(hit, false, missed), "early": float((alert[start:end + 1] * w).sum() / w.sum()),
            "accuracy": 1 - (false + missed) / max(int(normal.sum()), 1), "alarm": top >= ALARM}


def care(failure: np.ndarray, rows: np.ndarray) -> float:
    """CARE score; ``rows`` holds coverage, early, accuracy, alarm per recording."""
    if not rows[:, 3].any():
        return 0.0
    coverage, early = rows[failure, 0].mean(), rows[failure, 1].mean()
    accuracy, alarm = rows[~failure, 2].mean(), rows[:, 3] > 0
    if accuracy <= 0.5:
        return float(accuracy)
    reliable = f_half((alarm & failure).sum(), (alarm & ~failure).sum(), (~alarm & failure).sum())
    return float((coverage + early + reliable + 2 * accuracy) / 5)


def judge(job: tuple) -> dict:
    path, farm, event, first, last, failure = job
    r = recording(path, farm, event)
    past, new, normal = r["past"], r["new"], r["normal"]
    seen = new[normal]
    mean, sd = past.mean(0), past.std(0)
    moves = np.ptp(past, axis=0) > 0
    a, b = (np.abs((x[:, moves] - mean[moves]) / sd[moves]).max(1) for x in (past, seen))
    shipped = np.zeros(len(seen), bool)
    for c in range(past.shape[1]):
        shipped |= alerts(past[:, c], seen[:, c])
    rules = {"D": drift_alerts(past, seen), "T fixed": b > FIXED, "T share": np.minimum(b, CUT) > np.quantile(np.minimum(a, CUT), SHARE),
             "M": shipped}
    start, end = (int(np.searchsorted(r["id"], v)) for v in (first, last))
    return {"farm": farm, "event": event, "failure": failure, "channels": int(moves.sum()), "past": len(past), "normal": int(normal.sum()),
            **{k: score(held(v, normal), normal, start, end, failure) for k, v in rules.items()}}


def published(folder: Path, events: list[int]) -> list[np.ndarray]:
    """The authors' ten runs, in the order of ``events``."""
    runs = []
    for i in range(1, 11):
        d = pd.read_csv(folder / f"run_{i}" / "results_all.csv").set_index("event_id").loc[events]
        runs.append(np.column_stack([d.f_beta_score.fillna(0), d.weighted_score.fillna(0), d.accuracy, d.max_criticality >= ALARM]).astype(float))
    return runs


def run(path: str, folder: str, farms: list[str], processes: int = 4) -> dict:
    jobs, turbine = [], []
    with zipfile.ZipFile(path) as z:
        for farm in farms:
            for e in table(z, f"Wind Farm {farm}/event_info.csv").rename(columns={"asset_id": "asset"}).itertuples():
                jobs.append((path, farm, int(e.event_id), int(e.event_start_id), int(e.event_end_id), e.event_label == "anomaly"))
                turbine.append((farm, int(e.asset)))
    with Pool(processes) as pool:
        rows = pool.map(judge, jobs, chunksize=1)
    failure = np.array([r["failure"] for r in rows])
    rules = {k: [np.array([[r[k][p] for p in (*PARTS, "alarm")] for r in rows], float)] for k in ("D", "T fixed", "T share", "M")}
    rules["AE"] = published(Path(folder), [r["event"] for r in rows])
    out: dict = {"recordings": len(rows), "failures": int(failure.sum()), "rules": {}, "rows": rows}
    farm_of = np.array([t[0] for t in turbine])
    for k, runs in rules.items():
        out["rules"][k] = {"care": np.mean([care(failure, m) for m in runs]),
                           "found": np.mean([m[failure, 3].sum() for m in runs]), "false": np.mean([m[~failure, 3].sum() for m in runs]),
                           "coverage": np.mean([m[failure, 0].mean() for m in runs]), "early": np.mean([m[failure, 1].mean() for m in runs]),
                           "accuracy": np.mean([m[~failure, 2].mean() for m in runs]),
                           "by farm": {f: [np.mean([care(failure[farm_of == f], m[farm_of == f]) for m in runs]),
                                           np.mean([m[failure & (farm_of == f), 3].sum() for m in runs]),
                                           np.mean([m[~failure & (farm_of == f), 3].sum() for m in runs])] for f in farms}}
    groups = {f: [np.array([i for i, t in enumerate(turbine) if t == u]) for u in sorted({t for t in turbine if t[0] == f})] for f in farms}
    rng = np.random.default_rng(SEED)
    better = max(("T fixed", "T share"), key=lambda k: out["rules"][k]["care"])
    diffs = {"AE": [], better: []}
    while len(diffs["AE"]) < N_BOOT:
        pick = np.concatenate([g[i] for g in groups.values() for i in rng.integers(len(g), size=len(g))])
        f = failure[pick]
        if f.all() or not f.any():
            continue
        d = care(f, rules["D"][0][pick])
        for k in diffs:
            diffs[k].append(d - np.mean([care(f, m[pick]) for m in rules[k]]))
    out["difference"] = {k: [out["rules"]["D"]["care"] - out["rules"][k]["care"], *np.percentile(v, [2.5, 97.5])] for k, v in diffs.items()}
    return out


def main(argv: list[str] | None = None) -> None:
    path, folder, *farms = argv if argv is not None else sys.argv[1:]
    out = run(path, folder, farms)
    Path("turbines.json").write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1, default=lambda v: round(float(v), 4)))


if __name__ == "__main__":
    main()
