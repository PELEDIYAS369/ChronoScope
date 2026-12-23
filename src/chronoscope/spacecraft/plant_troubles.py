"""
EXP-058: does the ranking name the sensor that the plant's own experts named, on troubles that happened by themselves?

Time series from a continuous distillation plant (zenodo 17628963, CC BY 4.0): a real plant, a sample every 30 seconds, and
for every trouble a note with its begin, end and place. Nothing is tuned: the score under test is the one that
`pilot rank` uses for events of up to 2 hours.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import zipfile
from pathlib import Path

import numpy as np

from src.chronoscope.spacecraft.nasa_smap import ENVELOPE
from src.chronoscope.spacecraft.short_faults import plant_score

STEP = 30  # seconds between samples
LONGEST = 2 * 3600 // STEP  # samples: `pilot rank` uses this score for events of up to 2 hours
BEFORE = 600 // STEP  # samples that must come before a trouble in its own recording
MIN_PAST = 5  # stretches as long as the trouble
METHODS = ("shipped", "z of the mean", "largest z", "BARO")
MIN_RIGHT = 0.60
SEED, TIES, CALM = 58, 200, 20
DAY = 86_400
SPELLING = {"PD101": "PDIC101"}  # the only place that is not a column


def seconds(text: str) -> int:
    """The time of day in seconds."""
    h, m, s = ([int(x) for x in text.strip().split(" ")[-1].split(":")] + [0])[:3]
    return h * 3600 + m * 60 + s


def table(raw: bytes) -> dict:
    """One recording: names, values (samples, channels), the time of day of every sample, and the date it began, if given."""
    rows = [r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace"))) if any(c.strip() for c in r)]
    head = [c.strip() for c in rows[0]]
    keep = [i for i, c in enumerate(head) if c and c != "Time" and not c.startswith("Label")]

    def number(text: str) -> float:
        text = text.strip()
        if text.upper() in ("TRUE", "FALSE"):
            return float(text.upper() == "TRUE")
        try:
            return float(text)
        except ValueError:
            return np.nan

    v = np.array([[number(r[i]) if i < len(r) else np.nan for i in keep] for r in rows[1:]])
    last = np.maximum.accumulate(np.where(np.isnan(v), 0, np.arange(len(v))[:, None]), axis=0)
    v = np.take_along_axis(v, last, axis=0)  # the last value known
    t = [r[head.index("Time")] for r in rows[1:]]
    day = re.match(r"(\d+)/(\d+)/(\d+) ", t[0])
    began = None
    if day:
        d, m, y = map(int, day.groups())
        began = dt.datetime(y % 2000 + 2000, m, d) + dt.timedelta(seconds=seconds(t[0]))
    return {"names": [head[i] for i in keep], "v": v, "time": np.array([seconds(x) for x in t]), "began": began}


def many(x: object) -> list:
    return x if isinstance(x, list) else [x] if x else []


def notes(text: str) -> list[dict]:
    """begin, end (seconds of the day), places and the kind of every trouble."""
    from ruamel.yaml import YAML

    d, out = YAML(typ="safe", pure=True).load(text), []
    for a in many(d.get("anomalies") if isinstance(d, dict) else None):
        modes = [m for m in many(a.get("PerturbationMode")) if isinstance(m, dict)]
        places = [((m.get("happenedAt") or {}).get("System") or {}).get("id") or "" for m in modes]
        right = {SPELLING.get(p, p) for q in places for p in re.findall(r"[A-Z]+\d+", q)}
        out.append({"begin": seconds(str(a["hasBeginning"])), "end": seconds(str(a["hasEnd"])), "right": right,
                    "kind": "; ".join(str(m.get("label")) for m in modes)})
    return out


def placed(time: np.ndarray, found: list[dict]) -> list[dict]:
    """The troubles with their first sample ``a`` and one past their last ``b``. A time that comes twice in a recording of more
    than a day is the first one not before the trouble noted before. Troubles at the same time become one."""
    at = time + DAY * np.r_[0, np.cumsum(np.diff(time) < -DAY // 2)]  # seconds since the midnight before the start
    out, floor = [], at[0]
    for f in found:
        starts = [f["begin"] + DAY * k for k in range(at[-1] // DAY + 1) if at[0] <= f["begin"] + DAY * k <= at[-1]]
        if not starts:
            out.append({**f, "why not": "its begin is not in the recording"})
            continue
        begin = next((s for s in starts if s >= floor), starts[-1])
        floor = begin
        end = begin + (f["end"] - f["begin"]) % DAY
        a, b = int(np.searchsorted(at, begin)), int(np.searchsorted(at, end, "right"))
        same = next((o for o in out if o.get("a") == a and o.get("b") == b), None)
        if same:
            same["right"] = same["right"] | f["right"]
            continue
        out.append({**f, "a": a, "b": b})
    for o in out:
        if "a" in o and o["b"] - o["a"] > LONGEST:
            o["why not"] = "longer than 2 hours"
        elif "a" in o and o["a"] < BEFORE:
            o["why not"] = "less than 10 minutes after the start"
    return out


def baro(past: np.ndarray, now: np.ndarray) -> np.ndarray:
    q1, middle, q3 = np.percentile(past, [25, 50, 75], axis=0)
    kept = ((past != past[0]).mean(0) > 0.1) & ((now != now[0]).mean(0) > 0.1)
    return np.where(kept, ((now - middle) / np.where(q3 > q1, q3 - q1, 1.0)).max(0), -np.inf)


def scores(v: np.ndarray, a: int, b: int, avoid: np.ndarray) -> dict[str, np.ndarray]:
    """Every method's score per channel for the samples a to b. ``avoid``: samples that are not normal."""
    past, now = v[:a][~avoid[:a]], v[a:b]
    mean, sd = past.mean(0), np.maximum(past.std(0), 1e-9)
    return {"shipped": np.array([plant_score(v[:, c], a, b, avoid[:b]) for c in range(v.shape[1])]),
            "z of the mean": np.abs(now.mean(0) - mean) / sd, "largest z": (np.abs(now - mean) / sd).max(0), "BARO": baro(past, now)}


def hit(s: np.ndarray, good: np.ndarray, rng: np.random.Generator) -> dict[str, float]:
    """Is a named sensor first, among the first three? Averaged over TIES orders of equal scores."""
    top = np.array([good[np.lexsort((rng.permutation(len(s)), -s))[:3]] for _ in range(TIES)])
    return {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean())}


def joined(parts: list[dict], names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """(values, samples to avoid) of recordings one after the other. What follows a seam is compared with another recording, so
    the first ENVELOPE samples after it are avoided."""
    v = np.concatenate([p["v"][:, [p["names"].index(n) for n in names]] for p in parts])
    avoid = np.concatenate([np.r_[np.arange(len(p["v"])) < (ENVELOPE if k else 0)] for k, p in enumerate(parts)])
    return v, avoid


def run(path: Path, calm_only: bool = False) -> dict:
    """``calm_only``: only the recordings without trouble are read, for the count at ordinary moments."""
    cases, left, calm = [], [], []
    with zipfile.ZipFile(path) as z:
        files = sorted(n for n in z.namelist() if re.search(r"experiment_\d+\.csv$", n))
        plants = sorted({n.split("/")[1] for n in files})
        for plant in plants:
            mine = [n for n in files if n.split("/")[1] == plant]
            normal = [table(z.read(n)) for n in mine if "train_normal" in n]
            troubles = []
            for name in (n for n in mine if "anormal" in n):
                found = notes(z.read(name[:-4] + ".yaml").decode("utf-8"))
                label = f"{plant[8]} {name.split('/')[2][-3:]} {name[-7:-4]}"
                if calm_only:
                    troubles += [{**f, "length": min(LONGEST, max(1, (f["end"] - f["begin"]) % DAY // STEP + 1))} for f in found]
                    continue
                own = table(z.read(name))
                spots = placed(own["time"], found)
                before = [p for p in normal if not (own["began"] and p["began"]) or p["began"] < own["began"]]
                parts = [*before, own]
                names = [n for n in own["names"] if all(n in p["names"] for p in parts)]
                v, avoid = joined(parts, names)
                keep = ~np.isnan(v).any(0)
                v, names = v[:, keep], [n for n, k in zip(names, keep, strict=True) if k]
                shift, trouble = sum(len(p["v"]) for p in before), np.zeros(len(own["v"]), dtype=bool)
                for f in spots:
                    if "a" in f:
                        trouble[f["a"]:f["b"]] = True
                avoid[shift:] |= trouble
                for f in spots:
                    f = {**f, "run": label, "right": sorted(f["right"]), "channels": len(names)}
                    good = np.array([n in f["right"] for n in names])
                    if "why not" not in f and not good.any():
                        f["why not"] = "no named place is a channel"
                    if "why not" not in f and (~avoid[:shift + f["a"]]).sum() < MIN_PAST * (f["b"] - f["a"]):
                        f["why not"] = "too little before it"
                    if "why not" in f:
                        left.append(f)
                        continue
                    a, b = shift + f["a"], shift + f["b"]
                    s, rng = scores(v, a, b, avoid), np.random.default_rng(SEED)
                    top = np.argsort(-s["shipped"], kind="stable")[:3]
                    k = int(good.sum())
                    if (~trouble[:f["a"]]).sum() >= MIN_PAST * (b - a):  # a side count: nothing but this recording as the past
                        f["own past"] = {m: hit(x, good, rng) for m, x in scores(v[shift:], f["a"], f["b"], trouble).items()}
                    cases.append({**f, "past hours": float((~avoid[:a]).sum() * STEP / 3600), **{m: hit(x, good, rng) for m, x in s.items()},
                                  "chance": 1 - float(np.prod([(len(names) - k - i) / (len(names) - i) for i in range(3)])),
                                  "shipped names": [names[i] for i in top]})
            if calm_only:
                names = [n for n in normal[0]["names"] if all(n in p["names"] for p in normal)]
                v, avoid = joined(normal, names)
                keep = ~np.isnan(v).any(0)
                v, names, rng = v[:, keep], [n for n, k in zip(names, keep, strict=True) if k], np.random.default_rng(SEED)
                for f in troubles:
                    good, n = np.array([c in f["right"] for c in names]), f["length"]
                    free = [i for i in range(MIN_PAST * n, len(v) - n) if i > len(v) // 3 and not avoid[i:i + n].any()]
                    if not good.any() or not free:
                        continue
                    for i in rng.choice(free, CALM):
                        s = scores(v, int(i), int(i) + n, avoid)
                        calm.append({"plant": plant[8], **{m: hit(x, good, rng) for m, x in s.items()}})
    return {"calm moments": len(calm), **{m: {k: float(np.mean([c[m][k] for c in calm])) for k in ("first", "in3")} for m in METHODS}} if calm_only \
        else {**summary(cases), "cases": cases, "left out": left}


def summary(cases: list[dict], rounds: int = 10_000) -> dict:
    """The same place in the same recording counts once, however often it had trouble."""
    groups: dict[tuple, list[dict]] = {}
    for c in cases:
        groups.setdefault((c["run"], *c["right"]), []).append(c)
    score = {m: {k: np.array([np.mean([c[m][k] for c in g]) for g in groups.values()]) for k in ("first", "in3")} for m in METHODS}
    pick = np.random.default_rng(SEED).integers(0, len(groups), (rounds, len(groups)))

    def lead(m: str, k: str) -> list[float]:
        d = score["shipped"][k] - score[m][k]
        return [float(d.mean()), *map(float, np.percentile(d[pick].mean(1), [2.5, 97.5]))]

    kinds, own = sorted({c["kind"] for c in cases}), [c for c in cases if "own past" in c]
    out = {"troubles": len(cases), "places": len(groups), "chance": float(np.mean([np.mean([c["chance"] for c in g]) for g in groups.values()])),
           "all": {m: {k: float(x.mean()) for k, x in score[m].items()} for m in METHODS},
           "every trouble": {m: {k: float(np.mean([c[m][k] for c in cases])) for k in ("first", "in3")} for m in METHODS},
           "by kind": {q: {"troubles": sum(c["kind"] == q for c in cases)} | {m: float(np.mean([c[m]["in3"] for c in cases if c["kind"] == q])) for m in METHODS}
                       for q in kinds},
           "own past only": {"troubles": len(own)} | {q: {m: float(np.mean([c[q][m]["in3"] if q in c else c[m]["in3"] for c in own])) for m in METHODS}
                                                      for q in ("own past", "all past")} if own else {},
           "lead in3": {m: lead(m, "in3") for m in METHODS[1:]}, "lead first": {m: lead(m, "first") for m in METHODS[1:]}}
    out["question 1"] = {"right often enough": bool(score["shipped"]["in3"].mean() >= MIN_RIGHT)}
    out["question 2"] = {f"beats {m}": out["lead in3"][m][1] > 0 for m in METHODS[1:]}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-058: troubles of a real distillation plant.")
    p.add_argument("--data", required=True, type=Path, help="the zip file of zenodo 17628963")
    p.add_argument("--json", required=True, type=Path)
    p.add_argument("--calm", action="store_true", help="only count at ordinary moments of the recordings without trouble")
    args = p.parse_args(argv)
    if args.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(args.data, args.calm)
    args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("cases", "left out")}, indent=1))


if __name__ == "__main__":
    main()
