"""
EXP-074: live alerts for a whole spacecraft, tested on two space telescopes whose telemetry was not opened before.

    python -m src.chronoscope.spacecraft.space_alerts --get data                          # download and shorten TESS and K2 (about 40 GB pass through)
    python -m src.chronoscope.spacecraft.space_alerts --practice data --json p.json       # Kepler 2009 to 2013: choices were made on it
    python -m src.chronoscope.spacecraft.space_alerts --count data                        # what can be used; no reading is judged
    python -m src.chronoscope.spacecraft.space_alerts --test data --json test.json        # run once

**Alert.** One message for the whole spacecraft when either is true:

1. *One channel:* its sum of weak signs (EXP-073, weights unchanged) is at least ONE, and the highest sum of all channels was that high on at
   most SELDOM of the days of the past year. The second half keeps the number of messages down on a spacecraft with many channels.
2. *All together:* the change of all channels over eight hours, whitened by how they moved together in the last 60 days, is as large as on
   at most one day in 40 of the whole past.

A channel that has spoken stays quiet until it was calm for QUIET samples. Messages less than JOIN hours apart are one.

**Data.** Every 15 minutes the mean of each channel, and as a channel of its own how far its readings lay apart in these minutes. Channels that
only count up are replaced by their steps. Everything uses earlier samples only.

**Troubles.** What the mission teams wrote in their data release notes (archive.stsci.edu), read before any telemetry was looked at.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import subprocess
import urllib.request
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import weighted_signs as signs

DAY, START = signs.DAY, signs.START
ONE, SELDOM, YEAR, FEWEST_DAYS = 5.0, 0.05, 365, 30
TOGETHER, HOURS_8, SHRINK = 1.6, 32, 0.1
QUIET, JOIN = 3 * DAY, 6.0
CHUNK = 120  # channels looked at together for the first half
ARCHIVE = "https://archive.stsci.edu/missions/"
TJD, MJD = 2_457_000.0 - 2_440_587.5, 40_587.0  # days between 1970 and the zero of each count


# --------------------------------------------------------------------------- #
# What the teams wrote down
# --------------------------------------------------------------------------- #


def _cadence(c: float) -> float:
    """MJD of a long cadence number of Kepler and K2 (KSCI-19150-001, equation 1)."""
    return (c - 87434) / 48.9390076863 + 56728.01285243


# name, begin, end; TESS in TJD (sector of the note), Kepler and K2 in MJD
TESS = [("wrong guide star table (4)", 1410.8997, 1413.2647), ("instrument off (4)", 1418.5369, 1421.2117), ("instrument off (8)", 1531.7429, 1535.0026),
        ("star tracker upset (13)", 1665.2983, 1665.3501), ("star tracker upset (15)", 1725.9365, 1725.9400), ("instrument reset (17)", 1789.1837, 1789.1879),
        ("instrument reset (19)", 1838.7317, 1838.7359), ("instrument reset (20)", 1865.4975, 1865.5003), ("instrument reset (21)", 1892.5060, 1892.5088),
        ("computer restart (22)", 1909.4600, 1909.4642), ("computer restart (22)", 1911.9267, 1911.9309), ("computer restart (22)", 1921.0560, 1921.0602),
        ("pointing jitter (23)", 1934.65, 1936.15), ("pointing jitter (24)", 1964.85, 1968.3468), ("star tracker anomaly (31)", 2169.9440, 2173.0),
        ("out of fine pointing (35)", 2268.5758, 2272.0133), ("instrument off (44)", 2513.59, 2513.60), ("safe mode (57)", 2863.2803, 2866.4094),
        ("safe mode (60)", 2949.99, 2955.04), ("detector voltage (65)", 3084.0792, 3087.48), ("out of fine pointing (66)", 3123.1028, 3123.1035),
        ("safe hold (77)", 3409.0228, 3416.9353), ("safe hold (78)", 3423.5469, 3434.2638), ("upset in the data unit (78)", 3449.6140, 3452.3),
        ("loss of guiding (91)", 3782.6449, 3786.4330), ("out of fine pointing (95)", 3895.4768, 3895.4824), ("safe mode (1751)", 4056.5003, 4059.2864)]
K2 = [("coarse pointing (C7)", _cadence(115414), _cadence(115474)), ("loss of fine pointing (C8)", 57419.6990, 57420.94), ("safe and emergency mode (C9)", 57485.0035, 57500.0),
      ("wrong attitude (C10)", 57575.0, 57582.0759), ("loss of module 4 (C10)", 57589.2917, 57603.0), ("anomalous pointing (C13)", 57896.5081, 57897.2581),
      ("anomalous pointing (C13)", 57898.4698, 57898.7198), ("low fuel (C18)", 58301.0, 58302.0), ("erratic pointing (C19)", _cadence(167333), _cadence(167742))]
KEPLER = [("loss of fine point", 55099.91, 55100.04), ("loss of fine point", 55113.05, 55113.83), ("safe mode", 55154.0, 55156.0), ("module 3", 55205.744, 55206.0),
          ("safe mode", _cadence(14091), _cadence(14230)), ("loss of fine point", 55543.0, 55544.0), ("safe mode", 55552.0, 55553.0), ("safe mode", _cadence(31915), _cadence(32045)),
          ("safe mode", 55634.0, 55635.0), ("safe mode", _cadence(47035), _cadence(47148)), ("solar storm", 56103.0, 56103.7), ("wheel 2", 56121.975, 56128.9),
          ("loss of fine point, safe mode", _cadence(63887), _cadence(64083)), ("wheel 4 friction", _cadence(67920), _cadence(68100)),
          ("safe mode", _cadence(72071), _cadence(72325)), ("safe mode", _cadence(72532), _cadence(72532) + 2)]
NOTED = 4290.774  # TJD: end of Sector 107, the last with notes; what TESS sent later cannot be judged
# Work the teams had planned: a message then is neither right nor wrong. Downlinks and momentum dumps are everyday work and do count as wrong.
PLANNED = {"tess": [(1791.1115, 1791.3699), (2266.1091, 2266.3700), (3124.2241, 3126.4269), (3181.0, 3184.0), (3559.4214, 3562.0339), (3595.4269, 3597.2991), (4099.34, 4100.4656)],
           "k2": [], "kepler": [(_cadence(66968), _cadence(67522))]}
# Left out: a full recorder after a missed downlink (77) and after a fire near a ground station (106), since nothing was wrong on board; the safe mode of
# K2 campaign 12, whose telemetry was given up; Sectors 1 to 3 and K2 campaign 0, which are the history; pointing under the new software from Sector 104 on.


def _seconds(days: np.ndarray | float, where: str) -> np.ndarray:
    return (np.asarray(days, float) + (TJD if where == "tess" else -MJD)) * 86400.0


# --------------------------------------------------------------------------- #
# Getting the data
# --------------------------------------------------------------------------- #

FINE = 5 / 1440


def _binned(t: np.ndarray, x: np.ndarray, width: float) -> tuple[np.ndarray, np.ndarray]:
    """(bin numbers, [mean, lowest, highest] of each)."""
    ok = np.isfinite(t) & np.isfinite(x)
    b, x = np.floor(t[ok] / width + 1e-9).astype(np.int64), x[ok]
    o = np.argsort(b, kind="stable")
    b, x = b[o], x[o]
    u, i = np.unique(b, return_index=True)
    return u, np.stack([np.add.reduceat(x, i) / np.diff(np.r_[i, len(b)]), np.minimum.reduceat(x, i), np.maximum.reduceat(x, i)])


def _sector(job: tuple[str, Path]) -> str:
    from astropy.io import fits  # only needed to shorten the files of TESS

    name, root = job
    out = root / (name[:-5] + ".npz")
    if out.exists():
        return name
    path, found = root / name, {}
    subprocess.run(["curl", "-sf", "--retry", "5", "-o", str(path), ARCHIVE + "tess/engineering/" + name], check=True)
    with fits.open(path) as h, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for e in h[1:]:
            if e.data is None or len(e.data) < 200:
                continue
            columns = [c for c in e.columns.names if (re.search(r"Q\d$|NUM", c) if "quat" in name else c in ("COOKED", "VALUE"))]
            for c in columns:
                t, x = np.asarray(e.data["TIME"], float), np.asarray(e.data[c], float)
                if (np.isfinite(t) & np.isfinite(x)).sum() >= 200:
                    u, m = _binned(t, x, FINE)
                    found[f"{e.name}/{c}"], found[f"t:{e.name}/{c}"] = m.astype(np.float32), u.astype(np.int32)
    np.savez_compressed(out, **found)
    path.unlink()
    return name


def get(root: Path, workers: int = 8) -> None:
    listing = urllib.request.urlopen(ARCHIVE + "tess/engineering/", timeout=60).read().decode()
    (root / "tess").mkdir(parents=True, exist_ok=True)
    names = sorted(set(re.findall(r"tess\d+_sector\d+-(?:eng|quat)\.fits", listing)))
    with ProcessPoolExecutor(workers) as pool:
        list(pool.map(_sector, ((n, root / "tess") for n in names)))
    for where, short in (("kepler", "kplr"), ("k2", "ktwo")):
        (root / where).mkdir(exist_ok=True)
        folder = f"{ARCHIVE}{where}/anc-eng/parameter-bundled/"
        for n in sorted(set(re.findall(rf'"({short}[^"]*csv\.gz)"', urllib.request.urlopen(folder, timeout=60).read().decode()))):
            if "ADATTERR" not in n:  # the same errors every four seconds; their 40-second means are in AttitudeErrors
                subprocess.run(["curl", "-sf", "--retry", "5", "-o", str(root / where / n), folder + n], check=True)


# --------------------------------------------------------------------------- #
# Reading it
# --------------------------------------------------------------------------- #


def _tess_file(path: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    z, out = np.load(path), {}
    for k in z.files:
        if not k.startswith("t:"):
            t, (mean, lo, hi) = z["t:" + k] // 3, z[k]
            u, i = np.unique(t, return_index=True)
            out[k.removesuffix("/VALUE").removesuffix("/COOKED")] = u, np.stack([np.add.reduceat(mean, i) / np.diff(np.r_[i, len(t)]), np.minimum.reduceat(lo, i), np.maximum.reduceat(hi, i)])
    return out


def _kepler_file(path: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    last = ""
    with gzip.open(path, "rt") as h:
        for line in h:
            if not line.startswith("#"):
                break
            last = line
    names = [n.strip() for n in last.strip("# \n").split(",")]
    d = pd.read_csv(path, comment="#", header=None, names=names, low_memory=False)
    t = pd.to_numeric(d["MJD"], errors="coerce").to_numpy(float)
    return {c: _binned(t, pd.to_numeric(d[c], errors="coerce").to_numpy(float), 1 / DAY) for c in names[4:]}


def read(root: Path, where: str, workers: int = 4) -> tuple[pd.DataFrame, int]:
    """(one column per channel, then "name ~" for how far its readings lay apart; how many are of the first kind)."""
    job, files = (_tess_file, sorted((root / "tess").glob("*.npz"))) if where == "tess" else (_kepler_file, sorted(p for p in (root / where).glob("*.csv.gz") if "ADATTERR" not in p.name))
    with ProcessPoolExecutor(workers) as pool:
        parts = list(pool.map(job, files))
    names = sorted({k for p in parts for k in p})
    first, last = min(int(u[0]) for p in parts for u, _ in p.values()), max(int(u[-1]) for p in parts for u, _ in p.values())
    v = np.full((3, last - first + 1, len(names)), np.nan, np.float32)
    at = {k: i for i, k in enumerate(names)}
    for p in parts:
        for k, (u, m) in p.items():
            v[:, u - first, at[k]] = m
    index = pd.DatetimeIndex(pd.to_datetime(_seconds(np.arange(first, last + 1) / DAY, where), unit="s"))
    return prepare(v, names, index)


def prepare(v: np.ndarray, names: list[str], index: pd.DatetimeIndex) -> tuple[pd.DataFrame, int]:
    """Decided on the first START samples alone, but for channels that are not there yet: those are decided on their first ones."""
    plain, apart = {}, {}
    for c, name in enumerate(names):
        x, i = v[0, :, c], np.flatnonzero(np.isfinite(v[0, :, c]))
        if len(i) < START // 4:
            continue
        early = x[i[:START]].astype(float)
        step = np.diff(early)
        if (step != 0).mean() > 0.05 and (step[step != 0] > 0).mean() > 0.95:  # it only counts up
            y = np.full(len(x), np.nan, np.float32)
            y[i[1:]] = np.diff(x[i])
            plain[name] = y
            continue
        plain[name] = x
        wide = v[2, :, c] - v[1, :, c]
        w = wide[i[:START]]
        if (w > 0).mean() > 0.05:
            apart[name + " ~"] = np.log10(np.maximum(wide, 0) + np.quantile(w[w > 0], 0.05))
    d = pd.DataFrame(plain | apart, index=index)
    moves = (d.max() > d.min()).to_numpy()
    return d.loc[:, moves], int(moves[: len(plain)].sum())


# --------------------------------------------------------------------------- #
# The rules
# --------------------------------------------------------------------------- #


def seldom(x: np.ndarray, days: int = YEAR) -> np.ndarray:
    """The share of the last ``days`` days that reached each sample at least once; 1 while there are fewer than FEWEST_DAYS."""
    top, out = signs._by_day(np.where(x > -np.inf, x, np.nan)), np.ones(len(x))
    for d in range(len(top)):
        past = top[max(0, d - days):d]
        past = np.sort(past[np.isfinite(past)])
        if len(past) >= FEWEST_DAYS:
            now = slice(d * DAY, min((d + 1) * DAY, len(x)))
            out[now] = (len(past) - np.searchsorted(past, x[now], "left") + 1) / (len(past) + 1)
    return out


def together(x: np.ndarray, h: int = HOURS_8) -> np.ndarray:
    """-log10 of the share of earlier days on which all channels together changed as much within ``h`` samples."""
    n = len(x)
    mean = np.concatenate([pd.DataFrame(x[:, c:c + CHUNK]).ffill(limit=2 * h).rolling(h, min_periods=h // 2).mean().to_numpy(np.float32) for c in range(0, x.shape[1], CHUNK)], 1)
    change, size = np.full_like(mean, np.nan), np.full(n, np.nan)
    change[h:] = mean[h:] - mean[:-h]
    del mean
    for a in range(signs.PAST, n, signs.BLOCK):
        w = change[a - signs.PAST:a]
        use = np.isfinite(w).mean(0) > 0.5
        if use.sum() < 3:
            continue
        w, new = w[:, use], change[a:a + signs.BLOCK][:, use]
        middle = np.nanmedian(w, 0)
        wide = (np.nanquantile(w, 0.95, 0) - np.nanquantile(w, 0.05, 0)) / 3.3
        scale = np.maximum(1.4826 * np.nanmedian(np.abs(w - middle), 0), wide)
        scale = np.where(scale > 0, scale, np.nanstd(w, 0))
        scale = np.where(scale > 0, scale, np.inf)
        z = np.nan_to_num(np.clip((w - middle) / scale, -6, 6))
        inverse = np.linalg.inv((1 - SHRINK) * (z.T @ z) / len(z) + SHRINK * np.eye(z.shape[1]))
        now = np.nan_to_num(np.clip((new - middle) / scale, -60, 60))
        size[a:a + signs.BLOCK] = np.where(np.isfinite(new).any(1), np.sqrt(np.einsum("ij,ij->i", now @ inverse, now) / use.sum()), np.nan)
    size[:START] = np.nan
    t, out = np.flatnonzero(np.isfinite(size)), np.zeros(n)
    out[t] = signs._ever(size, t, True)
    return out


def quiet(high: np.ndarray, level: float) -> np.ndarray:
    """When there is a message: some channel is at ``level`` and none of its samples of the last QUIET ones was."""
    out = np.zeros(len(high), bool)
    for c in range(high.shape[1]):
        t = np.flatnonzero(high[:, c] >= level)
        out[t[np.diff(t, prepend=-(10 ** 9)) > QUIET]] = True
    return out


def scores(v: pd.DataFrame, plain: int, workers: int = 4) -> dict[str, np.ndarray]:
    x = v.to_numpy(np.float32)
    # channels of one part of the spacecraft next to each other, each beside its own spread
    order = np.array(sorted(range(x.shape[1]), key=lambda c: v.columns[c]))
    parts = np.array_split(order, max(1, round(len(order) / CHUNK)))
    top = np.max([signs.total(x[:, p], workers).max(1) for p in parts], 0)
    top[:START] = -np.inf
    far = np.concatenate([signs.distance(x[:, c:min(c + CHUNK, plain)].astype(float)).astype(np.float32) for c in range(0, plain, CHUNK)], 1)
    far[:START] = 0
    with ProcessPoolExecutor(workers) as pool:
        today = np.stack(list(pool.map(signs._today, x[:, :plain].astype(float).T, chunksize=8)), 1)
    today[:START] = False
    return {"top": top, "together": together(x), "far": far, "today": today}


def alarms(s: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    one = np.where(seldom(s["top"]) <= SELDOM, s["top"], -np.inf)
    a, b = quiet(one[:, None], ONE), quiet(s["together"][:, None], TOGETHER)
    return {"new": a | b, "one channel": a, "all together": b, "today": quiet(s["today"], 1), "limit 5": quiet(s["far"], 5.0)}


# --------------------------------------------------------------------------- #
# Counting
# --------------------------------------------------------------------------- #

LEVELS = (3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 30, 50, 100, 200, 500, 1000)
SEED, DRAWS = 74, 10_000


def messages(on: np.ndarray, t: np.ndarray) -> np.ndarray:
    told: list[float] = []
    last = -np.inf
    for s in t[on].tolist():
        if s - last > JOIN * 3600:
            told.append(s)
        last = s
    return np.array(told)


def compare(told: np.ndarray, found: list[tuple[str, float, float]], planned: list[tuple[float, float]]) -> tuple[np.ndarray, np.ndarray]:
    """(hours from the begin of each trouble to its message, or nan; which messages are wrong). A message counts for a trouble from an hour
    before it to six hours after its end or its first day. Until six hours after the end of a trouble or of planned work none is wrong."""
    H = 3600.0
    hours = [next(((s - a) / H for s in told if a - H <= s <= min(b, a + 24 * H) + 6 * H), np.nan) for _, a, b in found]
    free = [(a, b) for _, a, b in found] + planned
    return np.array(hours, float), np.array([not any(a - H <= s <= b + 6 * H for a, b in free) for s in told], bool)


def place(root: Path, where: str) -> tuple[pd.DataFrame, int, list[tuple[str, float, float]], list[tuple[float, float]], np.ndarray]:
    v, plain = read(root, where)
    if where == "tess":
        v = v.loc[:pd.Timestamp(float(_seconds(NOTED, where)), unit="s")]
    t = (v.index - pd.Timestamp(0)).total_seconds().to_numpy(float)
    listed = {"tess": TESS, "k2": K2, "kepler": KEPLER}[where]
    found = [(n, float(_seconds(a, where)), float(_seconds(b, where))) for n, a, b in listed]
    there = v.iloc[:, :plain].notna().any(axis=1).to_numpy()
    found = [(n, a, b) for n, a, b in found if a >= t[START] and there[(t >= a - 3600) & (t <= min(b, a + 86400) + 6 * 3600)].any()]
    return v, plain, found, [(float(_seconds(a, where)), float(_seconds(b, where))) for a, b in PLANNED[where]], t


def judge(root: Path, places: tuple[str, ...], workers: int = 4, keep: Path | None = None) -> dict:
    hit: dict[str, list] = {}
    wrong, late, by, months = {}, {}, {}, 0.0
    lucky: dict[str, list] = {}
    names: list[str] = []
    for where in places:
        v, plain, found, planned, t = place(root, where)
        s = scores(v, plain, workers)
        if keep:
            np.savez(keep / f"scores_{where}.npz", t=t, **s)
        there = v.iloc[:, :plain].notna().any(axis=1).to_numpy()
        m = there[START:].sum() / DAY / 30.4
        months += m
        names += [f"{where}: {n}" for n, _, _ in found]
        on = alarms(s) | {f"limit at {k}": quiet(s["far"], k) for k in LEVELS}
        for k, q in on.items():
            told = messages(q, t)
            hours, bad = compare(told, found, planned)
            hit.setdefault(k, []).extend(np.isfinite(hours).astype(float).tolist())
            late.setdefault(k, []).extend(hours.tolist())
            wrong[k] = wrong.get(k, 0) + int(bad.sum())
            by.setdefault(k, {})[where] = {"found": int(np.isfinite(hours).sum()), "of": len(found), "messages": len(told), "wrong a month": round(float(bad.sum() / m), 2),
                                           "channels": [plain, v.shape[1]], "months": round(float(m), 1), "wrong ones": [str(pd.Timestamp(q, unit="s"))[:16] for q in told[bad]]}
            span = t[-1] - t[START]
            for d in np.random.default_rng(SEED).uniform(30 * 86400, span - 30 * 86400, 50):
                lucky.setdefault(k, []).append((np.isfinite(compare(np.sort(t[START] + (told - t[START] + d) % span), found, planned)[0]).sum(), where))
    # the simple limit at the level that finds most without more wrong messages than the new rule: chosen on the test itself, in favour of the limit
    level = max((k for k in hit if k.startswith("limit at") and wrong[k] <= wrong["new"]), key=lambda k: (sum(hit[k]), -wrong[k]), default="limit at 1000")
    rng = np.random.default_rng(SEED)
    draw = rng.integers(0, len(names), (DRAWS, len(names)))

    def lead(other: str) -> list[float]:
        d = np.array(hit["new"]) - np.array(hit[other])
        return [round(float(q), 3) for q in (d.mean(), *np.quantile(d[draw].mean(1), [0.025, 0.975]))]

    out: dict = {"troubles": len(names), "months": round(months, 1), "rules": {}, "limit used": level}
    for k, got in hit.items():
        h = np.array(late[k])
        out["rules"][k] = {"found": int(sum(got)), "share": round(float(np.mean(got)), 3), "within an hour": int((h <= 1).sum()), "wrong a month": round(float(wrong[k] / months), 2),
                           "by chance": round(float(sum(n for n, _ in lucky[k])) / 50 / len(names), 3), "median hours": float(np.nanmedian(h)) if np.isfinite(h).any() else None, "by place": by[k]}
    out["each"] = {f"{i} {n}": {k: None if np.isnan(late[k][i]) else round(late[k][i], 1) for k in ("new", "one channel", "all together", "today", level)} for i, n in enumerate(names)}
    out["ahead of"] = {"today": lead("today"), "limit": lead(level)}
    new = out["rules"]["new"]
    out["questions"] = {"1 better than today's alert": bool(out["ahead of"]["today"][1] > 0 and wrong["new"] <= wrong["today"]),
                        "2 better than a simple limit": out["ahead of"]["limit"][1] > 0,
                        "3 usable": bool(new["share"] >= 0.4 and new["wrong a month"] <= 1.0)}
    return out


def main(argv: list[str] | None = None) -> None:
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    p = argparse.ArgumentParser(description="EXP-074: live alerts for a whole spacecraft.")
    what = p.add_mutually_exclusive_group(required=True)
    for k in ("get", "practice", "count", "test"):
        what.add_argument(f"--{k}", type=Path)
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.get:
        get(a.get)
        return
    if a.count:
        for where in ("tess", "k2"):
            v, plain, found, _, _ = place(a.count, where)
            print(where, {"from": str(v.index[0]), "judged from": str(v.index[START]), "to": str(v.index[-1]), "channels": plain, "with spreads": v.shape[1], "troubles": len(found)})
            print("   ", [n for n, _, _ in found])
        return
    if a.json is None or (a.test and a.json.exists()):
        p.error("--json needs a new file: the test is run once")
    out = judge(a.practice or a.test, ("kepler",) if a.practice else ("tess", "k2"), keep=a.json.parent)
    a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for k, r in out["rules"].items():
        print(f"{k:14s}", {n: q for n, q in r.items() if n != "by place"}, {w: (q["found"], q["of"], q["wrong a month"]) for w, q in r["by place"].items()})
    print(json.dumps({k: q for k, q in out.items() if k != "rules"}, indent=1))


if __name__ == "__main__":
    main()
