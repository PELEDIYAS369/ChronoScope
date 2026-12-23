"""
EXP-051: real failures that built up over days or weeks on wind turbines (CARE to Compare, zenodo 15846963, CC BY-SA 4.0).
Which channel is ranked first, and does it belong to the part that failed?

    python -m src.chronoscope.spacecraft.turbine_parts --data CARE_To_Compare.zip --farms A --json a.json     # practice
    python -m src.chronoscope.spacecraft.turbine_parts --data CARE_To_Compare.zip --farms B C --json bc.json  # the test, run once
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

from src.chronoscope.pilot.ranking import _null
from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft.eirsat import luck
from src.chronoscope.spacecraft.operating import _terms
from src.chronoscope.spacecraft.turbines import table

SEED = 51
STEP = pd.Timedelta(minutes=10)
LEAST = 144  # normal samples (a day) an event needs, or all its samples count
CONDITION = {"A": ("wind_speed_3", "power_30", "sensor_0"), "B": ("wind_speed_61", "power_62", "sensor_8"),
             "C": ("wind_speed_236", "power_6", "sensor_7")}  # wind speed, power, outside temperature
SHARE, LEAD, CHANCE = 0.5, 3, 0.01


def _s(*spans: int | tuple[int, int]) -> frozenset[str]:
    return frozenset(f"sensor_{i}" for s in spans for i in (range(s[0], s[1] + 1) if isinstance(s, tuple) else (s,)))


GEARBOX_A, HYDRAULIC_A, TRANSFORMER_B, ROTOR_BEARING_B = _s(11, 12), _s(41), _s((40, 47)), _s(51, 52)
HYDRAULIC = _s(22, (48, 55), 74, 81, 82, 178, 179)
GEAR_OIL = _s((87, 89), 94, (97, 99), 106, 117, 118, 186, 187, 189, 190, 211)
BATTERY = _s((9, 14), (214, 216), (219, 224))
AXIS = {1: _s(9, 12, 36, 62, 133, 148, 180, 183, 194, 208, 214, 219, 222), 2: _s(10, 13, 37, 63, 134, 149, 181, 184, 195, 209, 215, 220, 223),
        3: _s(11, 14, 38, 64, 135, 150, 175, 182, 185, 216, 221, 224)}
PITCH = AXIS[1] | AXIS[2] | AXIS[3] | _s(26)
PARTS = {  # farm -> event -> the sensors that measure the part named in the failure description
    "A": {68: _s((38, 40)), 72: GEARBOX_A, 10: GEARBOX_A, 51: GEARBOX_A, 0: _s(13, 14), 40: _s(13, 14),
          **dict.fromkeys((22, 73, 26, 42, 45, 84), HYDRAULIC_A)},
    "B": {**dict.fromkeys((34, 7, 19), TRANSFORMER_B), **dict.fromkeys((53, 27, 77), ROTOR_BEARING_B)},
    "C": {81: _s(35, 171, 172) | {"power_5", "power_17", "reactive_power_120", "reactive_power_121"}, 47: HYDRAULIC, 28: HYDRAULIC,
          12: GEAR_OIL | _s(54, 55), 39: GEAR_OIL, 49: GEAR_OIL, 4: AXIS[3], 91: AXIS[3], 66: AXIS[2], 70: AXIS[1], 15: PITCH, 30: PITCH,
          31: PITCH, 44: _s(23, 24, 43, 46, (83, 86), (225, 234)), 67: _s(167, 191, 192), 5: _s((66, 73), 107, 108), 16: BATTERY, 76: BATTERY},
}
SCORES = ("load allowed for", "plain", "as shipped", "largest z-score")


def read(data: str, farm: str, event: int) -> tuple[pd.DataFrame, np.ndarray, int, int]:
    """(averages of every channel, which samples count, first and one after the last sample of the event)."""
    with zipfile.ZipFile(data) as z:
        about = table(z, f"Wind Farm {farm}/feature_description.csv")
        no = {n for k in ("is_angle", "is_counter") for n in about.sensor_name[about[k].astype(str).str.strip().str.lower() == "true"]}
        name = f"Wind Farm {farm}/datasets/{event}.csv"
        use = [c for c in table(z, name, nrows=0).columns
               if (c.endswith("_avg") or c in set(about.sensor_name)) and c.removesuffix("_avg") not in no]
        x = table(z, name, usecols=["id", "status_type_id", *use])
        info = table(z, f"Wind Farm {farm}/event_info.csv").set_index("event_id").loc[event]
    a, b = (int(np.argmax(x.id.to_numpy() >= info[k])) for k in ("event_start_id", "event_end_id"))
    b += 1
    ok = (x.status_type_id == 0).to_numpy()
    if farm == "A" or ok[a:b].sum() < LEAST:  # farm A's status after the start was written from the failure log
        ok[a:b] = True
    return x[use].rename(columns=lambda c: c.removesuffix("_avg")).ffill().fillna(0.0).astype(float), ok, a, b


def distance(r: np.ndarray, ok: np.ndarray, a: int, b: int) -> np.ndarray:
    """Per column: the mean of the event, in SDs of the means of equally long stretches of the past (one every quarter of the length)."""
    n = b - a
    total = np.r_[np.zeros((1, r.shape[1])), np.cumsum(np.where(ok[:, None], r, 0.0), axis=0)]
    count = np.r_[0, np.cumsum(ok)]
    s = np.arange(0, a - n + 1, max(n // 4, 36))
    k = count[s + n] - count[s]
    s, k = s[k >= n // 4], k[k >= n // 4]
    if len(s) < 4:
        return np.zeros(r.shape[1])
    past = (total[s + n] - total[s]) / k[:, None]
    now = (total[b] - total[a]) / max(count[b] - count[a], 1)
    sd = past.std(axis=0)
    return np.where(sd > 1e-9, np.abs(now - past.mean(axis=0)) / np.maximum(sd, 1e-9), 0.0)


def shipped(v: np.ndarray, ok: np.ndarray, a: int, b: int, only_ok: bool = False) -> np.ndarray:
    """What ``pilot rank`` does with an event longer than two hours: EXP-012's score on 5-minute bins, first day of the event only.
    The event's own samples all count, or with ``only_ok`` just the marked ones."""
    t0 = pd.Timestamp("2000-01-01")
    lo, hi = a - int(rc.BEFORE / STEP), min(b, a + int(rc.CAP / STEP))
    scale = int(STEP / rc.BIN)
    n_dev, ib = lo * scale, hi * scale
    w = next(q for q in rc.LENGTHS if q >= ib - n_dev + 1)
    starts = rc.null_starts(np.ones(n_dev, bool), w, rc.WARMUP_BINS)
    keep = ok[:hi].copy()
    keep[lo:] |= not only_ok
    at = t0 + STEP * np.flatnonzero(keep)
    out = []
    for c in range(v.shape[1]):
        q = pd.Series(v[:hi][keep, c], at)
        err = rc.ChannelErrors(rc.bin_series(q, t0, ib + 1))
        null = _null(err, n_dev, w, starts)
        e = rc.window_error(err, n_dev, ib, q.iloc[:0])
        out.append(sum(rc.rarity(e[k], null[k]) for k in range(2) if null[k, -1] >= 0))
    return np.array(out, float)


def scores(v: np.ndarray, cond: np.ndarray, ok: np.ndarray, a: int, b: int) -> np.ndarray:
    """(scores, channels), in the order of SCORES. Nothing after b is looked at."""
    v, cond, ok = v[:b], cond[:b], ok[:b]
    past = ok.copy()
    past[a:] = False
    mean, sd = cond[past].mean(0), cond[past].std(0)
    terms = _terms(cond, mean, np.where(sd > 0, sd, 1.0))
    centred = v - v[past].mean(0)
    left = centred - terms @ np.linalg.lstsq(terms[past], centred[past], rcond=None)[0]
    spread, moves = v[past].std(0), np.ptp(v, axis=0) > 0
    z = np.where(spread > 1e-9, np.abs(centred[a:b]).max(0) / np.maximum(spread, 1e-9), 0.0)
    return np.stack([distance(left, ok, a, b) * moves * (spread > 1e-9), distance(centred, ok, a, b), shipped(v, ok, a, b), z])


def _run(job: tuple[str, str, int]) -> dict:
    data, farm, event = job
    x, ok, a, b = read(data, farm, event)
    names = [c for c in x if c not in CONDITION[farm]]
    s = scores(x[names].to_numpy(), x[list(CONDITION[farm])].to_numpy(), ok, a, b)
    tie = np.random.default_rng([SEED, event]).permutation(len(names))
    return {"farm": farm, "event": event, "days": round((b - a) / 144, 1), "channels": len(names),
            "order": {m: [names[i] for i in np.lexsort((tie, -s[k]))] for k, m in enumerate(SCORES)}}


def summary(rows: list[dict], healthy: list[dict]) -> dict:
    """``healthy``: the same for stretches without a failure, to see how often the same parts come first by themselves."""
    out: dict = {"failures": len(rows), "scores": {}}
    hit = []
    for r in rows:
        k = len(PARTS[r["farm"]][r["event"]] & set(r["order"][SCORES[0]]))
        hit.append(1 - comb(r["channels"] - k, 3) / comb(r["channels"], 3))
    for m in SCORES:
        place = {f"{r['farm']}{r['event']}": min(i + 1 for i, c in enumerate(r["order"][m]) if c in PARTS[r["farm"]][r["event"]]) for r in rows}
        usual = [float(np.mean([bool(PARTS[r["farm"]][r["event"]] & set(h["order"][m][:3])) for h in healthy if h["farm"] == r["farm"]])) for r in rows]
        right = sum(p <= 3 for p in place.values())
        out["scores"][m] = {"right": right, "first": sum(p == 1 for p in place.values()), "by random order": luck(hit, right),
                            "on healthy stretches": round(sum(usual), 1), "as often on healthy ones": luck(usual, right), "place": place}
    new, old = out["scores"][SCORES[0]], max(out["scores"][m]["right"] for m in SCORES[1:])
    out["marks"] = {"half right": new["right"] >= SHARE * len(rows), "chance": new["by random order"] < CHANCE,
                    "healthy": new["as often on healthy ones"] < CHANCE, "lead": new["right"] >= old + LEAD}
    out["verdict"] = "PASS" if all(out["marks"].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-051: which part of a wind turbine failed?")
    p.add_argument("--data", required=True)
    p.add_argument("--farms", nargs="+", required=True, choices=sorted(PARTS))
    p.add_argument("--json", required=True, type=Path)
    a = p.parse_args(argv)
    if a.json.exists():
        p.error(f"{a.json} exists: the test is run once")
    jobs, healthy = [], []
    with zipfile.ZipFile(a.data) as z:
        for f in a.farms:
            info = table(z, f"Wind Farm {f}/event_info.csv")
            jobs += [(a.data, f, e) for e in PARTS[f]]
            healthy += [(a.data, f, int(e)) for e in info.event_id[info.event_label == "normal"]]
    with ProcessPoolExecutor(4) as ex:
        got = list(ex.map(_run, jobs + healthy))
    out = summary(got[:len(jobs)], got[len(jobs):])
    a.json.write_text(json.dumps({**out, "rows": got}, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
