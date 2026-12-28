"""
EXP-073: a live alert that adds up weak signs. The weights were learned from what people had marked as wrong.

    python -m src.chronoscope.spacecraft.weighted_signs --river InputDatasets --count             # what can be used; no reading is judged
    python -m src.chronoscope.spacecraft.weighted_signs --river InputDatasets --json river.json   # run once
    python -m src.chronoscope.spacecraft.weighted_signs --station met --json station.json         # run once, no mark set for it

**Signs.** Every sample of a channel gets 15 signs, for example how far it jumped, how far it is from what the other channels predict, how
far from the same hour of the last seven days, how long it has stood still. Each is told as a rarity against the channel's own last 60 days:
3 means that one sample in 1,000 was as strange. Most of them count a second time against the whole past: on how many days was it as strange?
Everything uses earlier samples only. The view of the last 60 days is made anew every 14 days, the one of the whole past every day.

**Alert.** The weighted sum of the signs is at least ALERT, or the sample is more than FAR standard deviations from the mean of the whole past.
Alerts of one channel at most MERGE samples apart are one message.

**Weights.** A logistic regression that allows no negative weights, fitted on the marks of six places used before (EXP-050, EXP-066, EXP-070,
EXP-072): Cache la Poudre 2019 to 2022 and 2024 to 2025, Red Butte Creek, Provo River, the Oak Ridge towers and ESA Mission 1. The two sets from the
Logan River were left out, since the test is on that river. A trouble counts by itself, not by its length, and every place counts the same.

Test data: five stations of the Logan River Observatory, Utah, 2021 to 2024 (hydroshare.org, resource 61a71043bc5240bea4baf3ec18872e9d), a value
every 15 minutes, with the technicians' marks. 2020 is only the history. ``--station``: raw files and maintenance log of the weather station at
Falling Creek Reservoir, Virginia (github.com/FLARE-forecast/FCRE-data, branch fcre-metstation-data-qaqc).
"""

from __future__ import annotations

import argparse
import json
import warnings
from bisect import bisect_left, insort
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft.change_alert import ChangeAlert

STEP = pd.Timedelta("15min")
DAY = 96  # samples
PAST, BLOCK, LAG = 60 * DAY, 14 * DAY, 7 * DAY  # what a sign is compared with; how often that is renewed; what the signs themselves look back
START = PAST + LAG  # nothing is said before
CLIP, RIDGE = 20.0, 0.03
SHORT = ("level", "slow", "left1", "left8", "leftday", "jump", "leftjump", "daily", "restless", "calm", "stuck", "one", "spike", "near", "drift")
GATE = 3.0  # a sample without any sign this rare is passed over
FEWEST_DAYS, MOST = 30, 3.0
WEIGHTS = {  # against the last 60 days
    "left1": 0.0134, "left8": 0.0237, "jump": 0.3550, "leftjump": 0.0070, "calm": 0.1969, "stuck": 0.1060, "drift": 0.1697, "outside": 0.8299,
    # against the whole past, by days
    "ever slow": 0.1847, "ever left1": 0.3544, "ever left8": 0.0122, "ever jump": 0.1883, "ever daily": 0.1796, "ever restless": 0.1347,
    "ever stuck": 0.0009, "ever spike": 0.1367, "ever near": 0.1807, "ever value": 0.4086, "ever value spike": 1.1583, "ever outside": 2.7420}
ALWAYS = -3.6452
ALERT, FAR, FEWEST = 4.0, 10.0, 2_000
MERGE = 250  # samples, as in live mode
LIMIT = 5.0  # standard deviations: the simple limit that gave about as many wrong messages in practice


# --------------------------------------------------------------------------- #
# The signs
# --------------------------------------------------------------------------- #


def _back(x: np.ndarray, n: int) -> np.ndarray:
    return np.r_[np.full((n, x.shape[1]), np.nan), x[:-n]]


def _mean(x: np.ndarray, n: int) -> np.ndarray:
    """Mean of each sample and the n - 1 before it, where at least half of them are there."""
    there, i = np.isfinite(x), np.maximum(np.arange(len(x)) + 1 - n, 0)
    zero = np.zeros((1, x.shape[1]))
    total, count = np.r_[zero, np.cumsum(np.where(there, x, 0), 0)], np.r_[zero, np.cumsum(there, 0)]
    k = count[1:] - count[i]
    return np.where(k >= max(1, n // 2), (total[1:] - total[i]) / np.maximum(k, 1), np.nan)


def _filled(x: np.ndarray, limit: int | None = None) -> np.ndarray:
    return pd.DataFrame(x).ffill(limit=limit).to_numpy()


def _still(x: np.ndarray) -> np.ndarray:
    """How many samples in a row had this value."""
    out = np.zeros(x.shape)
    for c in range(x.shape[1]):
        i = np.flatnonzero(np.isfinite(x[:, c]))
        if len(i) > 1:
            y, at = x[i, c], np.arange(len(i))
            out[i, c] = at - np.maximum.accumulate(np.where(np.r_[True, y[1:] != y[:-1]], at, 0))
    return out


def _rarity(s: np.ndarray, a: int) -> np.ndarray:
    """-log10 of how often the first ``a`` samples reached what the later ones have; beyond the largest one it goes on by the slope of the tail."""
    out = np.zeros((len(s) - a, s.shape[1]))
    for c in range(s.shape[1]):
        past = np.sort(s[:a, c][np.isfinite(s[:a, c])])
        n, now = len(past), s[a:, c]
        if n < FEWEST:
            continue
        r = -np.log10((n - np.searchsorted(past, now, "left") + 1) / (n + 1))
        slope = max(np.log10(max(past[int(0.9995 * n)], 1e-12) / max(past[int(0.99 * n)], 1e-12)), 0.05) / 1.3
        beyond = np.log10(np.maximum(now, 1e-12) / max(past[-1], 1e-9)) / slope
        out[:, c] = np.where(np.isfinite(now), np.where(now > past[-1], np.log10(n + 1) + np.minimum(beyond, 6), r), 0)
    return out


def _block(job: tuple[np.ndarray, int]) -> tuple[np.ndarray, np.ndarray]:
    """(rarity of every sign, how far outside the range) of the last ``new`` samples of ``x``, by the PAST before them."""
    x, new = job
    x, a = x.astype(float), len(x) - new
    there, w = np.isfinite(x), x[LAG:a]
    with warnings.catch_warnings(), np.errstate(all="ignore"):
        warnings.simplefilter("ignore", RuntimeWarning)  # channels that sent nothing
        middle, lo, hi = np.nanmedian(w, 0), np.nanmin(w, 0), np.nanmax(w, 0)
        mad, wide, sd = 1.4826 * np.nanmedian(np.abs(w - middle), 0), np.nanquantile(w, 0.95, 0) - np.nanquantile(w, 0.05, 0), np.nanstd(w, 0)
        scale = np.where(mad > 0.1 * wide, mad, np.where(wide > 0, wide / 3.3, np.where(sd > 0, sd, 1.0)))
        z = np.clip((x - middle) / scale, -3 * CLIP, 3 * CLIP)
        f = np.where(there, np.clip(z, -CLIP / 2, CLIP / 2) * (there[LAG:a].mean(0) > 0.5), 0.0)
        square = f[LAG:a].T @ f[LAG:a] / PAST + RIDGE * np.eye(x.shape[1])
        inverse = np.linalg.inv(square)
        by = -inverse / np.diag(inverse)  # column c: how the others predict channel c
        np.fill_diagonal(by, 0)
        left = np.where(there, z - f @ by, np.nan)
        week = np.nanmedian(np.stack([_back(z, k * DAY) for k in range(1, 8)]), 0)
        step, left_step = (np.r_[np.zeros((1, x.shape[1])), np.abs(np.diff(_filled(q), axis=0))] for q in (z, left))
        restless, held = _mean(left_step, 8), _filled(left, 8)
        spike = np.abs(left - np.nanmedian(np.stack([_back(held, k) for k in range(1, 6)]), 0))
        alike = square / np.sqrt(np.outer(np.diag(square), np.diag(square)))
        np.fill_diagonal(alike, 0)
        near = z.copy()
        for c in range(x.shape[1]):
            q = [k for k in np.argsort(-np.abs(alike[c]))[:3] if abs(alike[c, k]) > 0.5]
            if q:
                near[:, c] -= np.nanmedian(z[:, q] * np.sign(alike[c, q]), 1)
        signs = {"level": _mean(z, 8), "slow": _mean(z, DAY) - _back(_mean(z, 7 * DAY), DAY), "left1": left, "left8": _mean(left, 8),
                 "leftday": _mean(left, DAY // 4) - _back(_mean(left, DAY), DAY // 4), "jump": step, "leftjump": left_step, "daily": z - week,
                 "restless": restless, "calm": 1 / (restless + 1e-3), "stuck": _still(x), "one": z, "spike": spike, "near": _mean(near, 4),
                 "drift": _mean(left, 3 * DAY) - _back(_mean(left, 14 * DAY), 3 * DAY)}
        rare = np.stack([_rarity(np.abs(signs[k])[LAG:], PAST) for k in SHORT], -1)
        size = np.where(hi > lo, hi - lo, 1)
        mean = np.nan_to_num(np.maximum(_mean(z, 8)[a:] * scale + middle - hi, lo - _mean(z, 8)[a:] * scale - middle) / size, nan=-1)
        one = np.nan_to_num(np.maximum(x[a:] - hi, lo - x[a:]) / size, nan=-1)
    gone = ~there[a:]
    rare[gone], mean[gone], one[gone] = 0, -1, -1
    return rare.astype(np.float32), np.stack([mean, one], -1).astype(np.float32)


def _by_day(x: np.ndarray) -> np.ndarray:
    """The largest value of every day; nan where there was none."""
    d = np.r_[x, np.full(-len(x) % DAY, np.nan)].reshape(-1, DAY)
    top = np.where(np.isnan(d), -np.inf, d).max(1)
    return np.where(np.isfinite(top), top, np.nan)


def _ever(x: np.ndarray, t: np.ndarray, ratio: bool) -> np.ndarray:
    """-log10 of the share of earlier days that reached ``x[t]``; beyond the largest of them it goes on, by doublings if ``ratio``."""
    days, seen, day, out = _by_day(x), [], 0, np.zeros(len(t))
    for i, (at, v) in enumerate(zip((t // DAY).tolist(), np.nan_to_num(x[t]).tolist())):
        for d in range(day, at):
            if days[d] == days[d]:
                insort(seen, float(days[d]))
        day = max(day, at)
        if len(seen) >= FEWEST_DAYS:
            out[i] = -np.log10((len(seen) - bisect_left(seen, v) + 1) / (len(seen) + 1))
            if v > seen[-1]:
                out[i] += min(MOST, np.log2(v / max(seen[-1], 1e-9)) if ratio else v - seen[-1])
    return out


def _sum(job: tuple[np.ndarray, np.ndarray, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """(samples with any sign, their weighted sum) of one channel."""
    x, rare, outside = job
    there = np.isfinite(x)
    t = np.flatnonzero(there & ((rare.max(1) >= GATE) | (outside > 0).any(1)))
    t = t[t >= START]
    if not len(t):
        return t, np.zeros(0)
    signs = {k: rare[t, i] for i, k in enumerate(SHORT)} | {"outside": np.clip(outside[t, 1], 0, 2)}
    for i, k in enumerate(SHORT):
        if f"ever {k}" in WEIGHTS:
            signs[f"ever {k}"] = _ever(np.where(there & (np.arange(len(x)) >= START), rare[:, i], np.nan), t, False)
    first = x[:START] if np.isfinite(x[:START]).any() else x[:4 * START]
    middle = np.nanmedian(first) if np.isfinite(first).any() else np.nanmedian(x)
    up, down = (np.where(there, np.maximum(q, 0) + 1e-9, np.nan) for q in (x - middle, middle - x))
    signs["ever value"] = np.maximum(_ever(up, t, True), _ever(down, t, True))
    before = pd.Series(x).ffill(limit=8).shift(1).rolling(5, min_periods=1).median().to_numpy()
    signs["ever value spike"] = _ever(np.abs(x - before) + 1e-9, t, True)
    hi, lo = (pd.Series(_by_day(q)).cummax().shift(1).ffill().to_numpy()[t // DAY] for q in (x, -x))
    with np.errstate(all="ignore"):
        beyond = np.maximum(x[t] - hi, -lo - x[t]) / np.where(hi + lo > 0, hi + lo, np.inf)
    signs["ever outside"] = np.sqrt(np.clip(np.nan_to_num(beyond), 0, 2))
    return t, ALWAYS + sum(w * signs[k] for k, w in WEIGHTS.items())


def distance(x: np.ndarray) -> np.ndarray:
    """How many standard deviations from the mean of all earlier days."""
    there, about = np.isfinite(x), np.nan_to_num(np.nanmean(x, 0))
    y = np.where(there, x - about, 0)
    end = np.maximum(np.arange(len(x)) // DAY * DAY - 1, 0)
    count, s1, s2 = (np.cumsum(q, 0)[end] for q in (there, y, y * y))
    mean = s1 / np.maximum(count, 1)
    sd = np.sqrt(np.maximum(s2 / np.maximum(count, 1) - mean ** 2, 1e-12))
    return np.where(there & (count > FEWEST), np.abs(y - mean) / np.maximum(sd, 1e-9), 0)


def total(x: np.ndarray, workers: int = 4) -> np.ndarray:
    """The weighted sum for every sample; -inf where there is no sign at all."""
    x = x.astype(np.float32)
    begin = range(START, len(x), BLOCK)
    rare, outside = np.zeros((*x.shape, len(SHORT)), np.float32), np.full((*x.shape, 2), -1, np.float32)
    out = np.full(x.shape, -np.inf)
    with ProcessPoolExecutor(workers) as pool:
        for a, (r, o) in zip(begin, pool.map(_block, ((x[a - START:a + BLOCK], min(len(x), a + BLOCK) - a) for a in begin))):
            rare[a:a + len(r)], outside[a:a + len(r)] = r, o
        for c, (t, s) in enumerate(pool.map(_sum, ((x[:, c].astype(float), rare[:, c], outside[:, c]) for c in range(x.shape[1])))):
            out[t, c] = s
    return out


def _today(x: np.ndarray) -> np.ndarray:
    """The alert in the product, built from the same START samples of history."""
    on, i = np.zeros(len(x), bool), np.flatnonzero(np.isfinite(x))
    k = int(np.searchsorted(i, START))
    if k >= 1_000 and k < len(i):
        rule = ChangeAlert(x[i[:k]])
        on[i[k:]] = [rule.step(v) for v in x[i[k:]].tolist()]
    return on


def rules(x: np.ndarray, workers: int = 4) -> dict[str, np.ndarray]:
    far = distance(x)
    with ProcessPoolExecutor(workers) as pool:
        today = np.stack(list(pool.map(_today, x.astype(float).T)), 1)
    out = {"new": (total(x, workers) >= ALERT) | (far > FAR), "today": today, "limit": far > LIMIT}
    for on in out.values():
        on[:START] = False
    return out


# --------------------------------------------------------------------------- #
# Counting
# --------------------------------------------------------------------------- #

SAME, EARLY, LATE, NEAR = DAY // 4, 4, DAY // 4, DAY // 4
SEED, DRAWS = 73, 4_000


def troubles(m: np.ndarray, there: np.ndarray, start: int) -> list[tuple[int, int, int]]:
    """(begin, end, channel) of every trouble: marks less than six hours apart, a day without a mark before, a failed sensor (2) in it."""
    out = []
    for c in range(m.shape[1]):
        joined: list[list[int]] = []
        for a, b in np.flatnonzero(np.diff(np.r_[0, ((m[:, c] > 0) & there[:, c]).astype(int), 0])).reshape(-1, 2).tolist():
            if joined and a - joined[-1][1] < SAME:
                joined[-1][1] = b
            else:
                joined.append([a, b])
        last = -(10 ** 9)
        for a, b in joined:
            if a - last >= DAY and a >= start and (m[a:b, c] == 2).any():
                out.append((a, b, c))
            last = b
    return sorted(out)


def messages(on: np.ndarray) -> list[tuple[int, int]]:
    out = []
    for c in range(on.shape[1]):
        t = np.flatnonzero(on[:, c])
        out += [(int(i), c) for i in t[np.diff(t, prepend=-(10 ** 9)) > MERGE]]
    return sorted(out)


def compare(told: list[tuple[int, int]], m: np.ndarray, found: list[tuple[int, int, int]]) -> tuple[np.ndarray, np.ndarray]:
    """(hours from the begin of every trouble to its message, or nan; which messages have a mark within six hours). A message counts for a
    trouble from an hour before it to six hours after its end or its first day."""
    by: dict[int, list[int]] = {}
    for t, c in told:
        by.setdefault(c, []).append(t)
    hours = [next(((t - a) / 4 for t in by.get(c, ()) if a - EARLY <= t <= min(b, a + DAY) + LATE), np.nan) for a, b, c in found]
    return np.array(hours, float), np.array([(m[max(0, t - NEAR):t + NEAR + 1, c] > 0).any() for t, c in told], bool)


def lead(d: np.ndarray, week: np.ndarray) -> list[float]:
    """Mean difference with a 95% interval, whole weeks drawn."""
    g = pd.DataFrame({"d": d, "w": week}).groupby("w")["d"].agg(["sum", "size"]).to_numpy(float)
    i = np.random.default_rng(SEED).integers(0, len(g), (DRAWS, len(g)))
    s = g[i].sum(1)
    return [round(float(q), 4) for q in (d.mean(), *np.quantile(s[:, 0] / s[:, 1], [0.025, 0.975]))]


def judge(v: pd.DataFrame, m: np.ndarray, start: int, workers: int = 4) -> dict:
    """``m``: 0 fine, 1 marked, 2 marked as failed, -1 never looked at (such channels only help to predict the others)."""
    x = v.to_numpy(float)
    judged = (m >= 0).any(0)
    alarms, m = {k: on[:, judged] for k, on in rules(x, workers).items()}, np.maximum(m[:, judged], 0)
    there, names = np.isfinite(x[:, judged]), v.columns[judged]
    found = troubles(m, there, start)
    week = np.array([a // (7 * DAY) for a, _, _ in found])
    years = there[start:].sum() / (365.25 * DAY)
    length = np.array([b - a for a, b, _ in found])
    out: dict = {"sensors": int(judged.sum()), "sensor years": round(float(years), 1), "troubles": len(found), "marked": round(float((m[start:] > 0)[there[start:]].mean()), 4), "rules": {}}
    hit = {}
    span = len(x) - start
    away = min(30 * DAY, span // 4)
    shifts = np.random.default_rng(SEED).integers(away, span - away, 20)
    for k, on in alarms.items():
        on[:start] = False
        told = messages(on)
        hours, right = compare(told, m, found)
        hit[k] = np.isfinite(hours).astype(float)
        moved = [np.isfinite(compare(sorted((start + (t - start + s) % span, c) for t, c in told), m, found)[0]).mean() for s in shifts]
        out["rules"][k] = {
            "found": round(float(hit[k].mean()), 4), "by chance": round(float(np.mean(moved)), 4), "messages": len(told), "right": round(float(right.mean()), 4),
            "wrong a sensor and year": round(float((~right).sum() / years), 3), "hours to the message": float(np.nanmedian(hours)) if hit[k].any() else None,
            "by length": {n: [int(q.sum()), round(float(hit[k][q].mean()), 3)] for n, q in (("one reading", length == 1), ("to 2 h", (length > 1) & (length <= 8)),
                          ("to a day", (length > 8) & (length <= DAY)), ("longer", length > DAY)) if q.any()},
            "by sensor": {n: [sum(names[c] == n for _, _, c in found), int(sum(h for h, (_, _, c) in zip(hit[k], found) if names[c] == n)), int(sum(names[c] == n and not r for r, (_, c) in zip(right, told)))]
                          for n in names},
            "wrong ones": [[str(v.index[t]), names[c]] for r, (t, c) in zip(right, told) if not r]}
    out["ahead of"] = {k: lead(hit["new"] - hit[k], week) for k in ("today", "limit")}
    new, today, limit = (out["rules"][k] for k in ("new", "today", "limit"))
    wrong = "wrong a sensor and year"
    out["questions"] = {"1 better than today's alert": out["ahead of"]["today"][1] > 0 and new["right"] >= today["right"],
                        "2 better than a simple limit": out["ahead of"]["limit"][1] > 0 and new[wrong] <= limit[wrong],
                        "3 usable": new["right"] >= 0.5 and new[wrong] <= 1.0}
    return out


# --------------------------------------------------------------------------- #
# The two places
# --------------------------------------------------------------------------- #

VARIABLES = ("ODO", "SpCond", "Stage", "WaterTemp_EXO", "pH", "TurbMed")
FAILED = ("SM", "S", "LI")  # as in EXP-071: sensor malfunction, suspicious values, values replaced by a straight line


def _csv(paths: list[Path], time: str) -> pd.DataFrame:
    d = pd.concat([pd.read_csv(p, low_memory=False).astype(object) for p in sorted(paths)])
    d.index = pd.DatetimeIndex(pd.to_datetime(d.pop(time), errors="coerce")).round(STEP)
    return d[d.index.notna()].loc[lambda q: ~q.index.duplicated()].sort_index()


def river(root: Path) -> tuple[pd.DataFrame, np.ndarray, int]:
    values, marks = {}, {}
    for s in sorted({p.stem[len("RawAquatic_"):-5] for p in (root / "Raw_data/RawAquatic").glob("*.csv")}):
        d = _csv(list((root / "Raw_data/RawAquatic").glob(f"RawAquatic_{s}_*.csv")), "LocalDateTime")
        for c in d:
            values[f"{s}/{c}"] = pd.to_numeric(d[c], errors="coerce").where(lambda q: q > -6999)
        for c in VARIABLES:
            code = _csv(list((root / "QC_data").glob(f"QC_data_{c}_{s}_*.csv")), "LocalDateTime")["QualifierCode"].fillna("").astype(str).str.strip()
            marks[f"{s}/{c}"] = code.map(lambda q: 2 if q in FAILED else int(q not in ("", "nan")))
    for s in ("LR_GC_C", "LR_TG_C"):
        d = _csv(list((root / "Raw_data/RawClimate").glob(f"DataSetClimate_{s}_*.csv")), "LocalDateTime")
        for c in d:
            values[f"{s}/{c}"] = pd.to_numeric(d[c], errors="coerce").where(lambda q: q > -6999)
    at = pd.date_range("2020-01-01", "2025-01-01", freq=STEP, inclusive="left")
    v = pd.DataFrame(values).reindex(at)
    m = pd.DataFrame({c: marks[c].reindex(at) if c in marks else -1 for c in v}, index=at).fillna(0).to_numpy(int)
    return v, m, int(at.searchsorted(pd.Timestamp("2021-01-01")))


LOGGED = {"PAR_umolm2s_Average": "PAR_Den_Avg", "PAR_Total_mmol_m2": "PAR_Tot_Tot", "BP_Average_kPa": "BP_kPa_Avg", "AirTemp_C_Average": "AirTC_Avg", "RH_percent": "RH",
          "Rain_Total_mm": "Rain_mm_Tot", "WindSpeed_Average_m_s": "WS_ms_Avg", "WindDir_degrees": "WindDir", "ShortwaveRadiationUp_Average_W_m2": "SR01Up_Avg",
          "ShortwaveRadiationDown_Average_W_m2": "SR01Dn_Avg", "InfraredRadiationUp_Average_W_m2": "IR01UpCo_Avg", "InfraredRadiationDown_Average_W_m2": "IR01DnCo_Avg",
          "Albedo_Average_W_m2": "Albedo_Avg"}


def station(root: Path) -> tuple[pd.DataFrame, np.ndarray, int]:
    """The mean of every 15 minutes. A note with flag 4 (values taken out) is a failed sensor, any other note is only a mark."""
    parts = [pd.read_csv(p, skiprows=[0, 2, 3], na_values=["NAN"], low_memory=False, on_bad_lines="skip") for p in sorted(root.glob("FCRmet_legacy_*.csv"))]
    d = pd.concat(parts)
    d.index = pd.to_datetime(d.pop("TIMESTAMP"), errors="coerce")
    d = d[d.index.notna()].drop(columns="RECORD").apply(pd.to_numeric, errors="coerce")
    v = d.resample(STEP).mean().astype(float)
    names = list(LOGGED)
    m = pd.DataFrame({c: 0 if c in LOGGED.values() else -1 for c in v}, index=v.index)
    for line in (root / "MET_maintenancelog_new.csv").read_text(encoding="utf-8-sig").splitlines()[1:]:
        q = [p.strip() for p in line.split(";")]
        if len(q) < 8 or q[5] not in LOGGED:
            continue
        i = names.index(q[5])
        j = names.index(q[6]) if q[6] in LOGGED else i
        a, b = (pd.to_datetime(q[k].replace(" EST", "")).floor(STEP) for k in (3, 4))
        for c in names[min(i, j):max(i, j) + 1]:
            m.loc[a:b, LOGGED[c]] = np.maximum(m.loc[a:b, LOGGED[c]], 2 if q[7] == "4" else 1)
    return v, m.to_numpy(int), START


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-073: a live alert that adds up weak signs.")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--river", type=Path)
    where.add_argument("--station", type=Path)
    p.add_argument("--count", action="store_true", help="what can be used; no reading is judged")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    v, m, start = river(a.river) if a.river else station(a.station)
    if a.count:
        there = v.notna().to_numpy()
        found = troubles(np.maximum(m, 0), there, start)
        print({"from": str(v.index[0]), "judged from": str(v.index[start]), "to": str(v.index[-1]), "channels": v.shape[1], "judged": int((m >= 0).any(0).sum()), "troubles": len(found),
               "weeks": len({t // (7 * DAY) for t, _, _ in found}), "by sensor": pd.Series([v.columns[c] for _, _, c in found]).value_counts().to_dict(),
               "hours": np.quantile([(e - b) / 4 for b, e, _ in found], [0.1, 0.25, 0.5, 0.75, 0.9]).tolist()})
        return
    if a.json is None or a.json.exists():
        p.error("--json needs a new file: the test is run once")
    out = judge(v, m, start)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: q for k, q in out.items() if k != "rules"}, indent=1))
    for k, r in out["rules"].items():
        print(k, {n: q for n, q in r.items() if n not in ("by sensor", "wrong ones")})


if __name__ == "__main__":
    main()
