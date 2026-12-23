"""
EXP-043: the frozen-channel alert (``frozen.py``) on ESA Mission 1 (practice), ESA Mission 2 and MetroPT2 (test, once each).

    python -m src.chronoscope.spacecraft.frozen_test esa <mission folder> --out result.json
    python -m src.chronoscope.spacecraft.frozen_test metro <MetroPT2.csv> --out result.json

The mission folder holds pickles: use only the official files (see the note in ``esa_adb.py``).
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.esa_adb import PICKLE_EXT, _read_series
from src.chronoscope.spacecraft.frozen import DAY, LEAST, runs

SEED = 43
JOIN = 3_600  # alerts at most this many seconds apart are one incident
FREEZES = 20
FIXED = (6 * 3_600, DAY)


def seconds(times) -> np.ndarray:
    return pd.DatetimeIndex(pd.to_datetime(times, utc=True, format="mixed")).as_unit("s").asi8


def score(t: np.ndarray, v: np.ndarray, hold: int, seed: int) -> dict | None:
    """Alert times of one channel, those of the fixed limits, and how many invented freezes of ``hold`` seconds are announced."""
    keep = ~np.isnan(v)
    t, v = t[keep], v[keep]
    if len(v) < 2:
        return None
    start, limit, ready, alerted = runs(t, v)
    out = {"first": int(t[0]), "last": int(t[-1]), "alerts": t[start[alerted] + limit[alerted]].tolist(),
           "ready": bool(ready.any()), "freezes": 0, "announced": 0, "fixed": {}}
    end = np.r_[t[start[1:]], t[-1]]
    length = np.diff(np.r_[start, len(v)])
    for f in FIXED:
        out["fixed"][f] = (t[start] + f)[ready & (end - t[start] > f) & (length > LEAST)].tolist()
    if not ready.any():
        return out
    a, b = start[int(np.argmax(ready))], int(np.searchsorted(t, t[-1] - hold))
    if b <= a:
        return out
    at = np.random.default_rng([SEED, seed]).integers(a, b, FREEZES)
    r = np.searchsorted(start, at, "right") - 1
    before = at - start[r] + 1
    during = np.searchsorted(t, t[at] + hold, "right") - 1 - at
    out["freezes"] = FREEZES
    out["announced"] = int(((before <= limit[r]) & (before + during > limit[r]) & ready[r]).sum())
    return out


def incidents(alerts: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    out: list[list[tuple[int, str]]] = []
    for t, c in sorted(alerts):
        if out and t - out[-1][-1][0] <= JOIN:
            out[-1].append((t, c))
        else:
            out.append([(t, c)])
    return out


def _esa(root: Path, job: tuple[int, str]) -> tuple[str, dict | None]:
    i, c = job
    s = _read_series(root / "channels" / f"{c}{PICKLE_EXT}", c, None, None)
    return c, score(s.index.as_unit("s").asi8, s.to_numpy(float), DAY, i)


def _count(got: dict[str, dict], alerts: list[tuple[int, str]], spans: dict[str, np.ndarray] | None) -> dict:
    groups = incidents(alerts)
    first, last = min(d["first"] for d in got.values()), max(d["last"] for d in got.values())
    out = {"alerts": len(alerts), "incidents": len(groups), "years": (last - first) / (365.25 * DAY)}
    if spans is None:
        return out

    def right(g, move=0) -> bool:
        return any(((spans[c][:, 0] <= first + (t - first + move) % (last - first))
                    & (spans[c][:, 1] >= first + (t - first + move) % (last - first))).any() for t, c in g if c in spans)

    out["right"] = sum(map(right, groups))
    if 0 < len(groups) <= 500:
        rng = np.random.default_rng(SEED)
        share = [np.mean([right(g, int(rng.integers(last - first))) for g in groups]) for _ in range(1_000)]
        out["chance"], out["chance_95"] = float(np.mean(share)), float(np.quantile(share, 0.95))
    return out


def summary(got: dict[str, dict], spans: dict[str, np.ndarray] | None = None) -> dict:
    ready = {c: d for c, d in got.items() if d["ready"]}
    alerts = [(t, c) for c, d in got.items() for t in d["alerts"]]
    listed = [{"time": str(pd.Timestamp(g[0][0], unit="s")), "channels": [c for _, c in g],
               **({} if spans is None else {"right": any(((spans[c][:, 0] <= t) & (spans[c][:, 1] >= t)).any()
                                                         for t, c in g if c in spans)})} for g in incidents(alerts)]
    return {"channels": len(got), "ready": len(ready), "rule": _count(got, alerts, spans),
            "freezes": sum(d["freezes"] for d in got.values()), "announced": sum(d["announced"] for d in got.values()),
            "per_channel": {c: d["announced"] for c, d in ready.items()},
            "fixed": {f"{f // 3600} h": _count(got, [(t, c) for c, d in got.items() for t in d["fixed"][f]], spans) for f in FIXED},
            "listed": listed}


def esa(root: Path, workers: int = 2) -> dict:
    names = sorted(p.name[: -len(PICKLE_EXT)] for p in (root / "channels").glob(f"*{PICKLE_EXT}"))
    with ProcessPoolExecutor(workers, max_tasks_per_child=4) as ex:
        got = {c: d for c, d in ex.map(partial(_esa, root), enumerate(names)) if d}
    labels = pd.read_csv(root / "labels.csv")
    at = np.c_[seconds(labels["StartTime"]), seconds(labels["EndTime"])]
    return summary(got, {c: at[(labels["Channel"] == c).to_numpy()] for c in labels["Channel"].unique()})


def metro(path: Path) -> dict:
    head = pd.read_csv(path, nrows=5)
    when = next(c for c in head if pd.api.types.is_string_dtype(head[c]) or head[c].dtype == object)
    t = seconds(pd.read_csv(path, usecols=[when])[when])
    order = np.argsort(t, kind="stable")
    got = {}
    for i, c in enumerate(c for c in head if c != when and not str(c).startswith("Unnamed")):
        got[c] = score(t[order], pd.to_numeric(pd.read_csv(path, usecols=[c])[c], errors="coerce").to_numpy(float)[order], JOIN, i)
    return summary({c: d for c, d in got.items() if d})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("data", choices=["esa", "metro"])
    p.add_argument("path", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    res = esa(a.path) if a.data == "esa" else metro(a.path)
    if a.out:
        a.out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k not in ("listed", "per_channel")}, indent=1))


if __name__ == "__main__":
    main()
