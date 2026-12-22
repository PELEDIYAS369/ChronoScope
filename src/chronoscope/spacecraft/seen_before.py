"""
"Seen before?": the most similar past events of an event (EXP-036).

An event's fingerprint is the unusualness score of every channel, as in EXP-012 and ``pilot rank``. Two events are similar
when the same channels stood out in both. The most similar past event is a pointer to the team's own notes, not a
diagnosis.

    python -m src.chronoscope.spacecraft.seen_before scores --root <ESA-Mission1> --split 2007-01-01 --out m1.npz
    python -m src.chronoscope.spacecraft.seen_before develop --scores m1.npz m2.npz
    python -m src.chronoscope.spacecraft.seen_before test --scores m1.npz --json t1.json
"""

from __future__ import annotations

import argparse
import itertools
import json
from collections import Counter
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.spacecraft import command_hint as ch
from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft.esa_adb import ESAMission

FLAG = 3.29  # EXP-012's "unusual" level
SEED = 36
N_BOOT = 10_000
NEAR = 3
GRID = {"level": ("plain", "excess", "flag"), "signed": (False, True), "measure": ("cosine", "shared"),
        "length": (0.0, 0.3), "command": (0.0, 0.3)}
# frozen after development (EXP-036), before the tests:
CHOSEN: dict = {"level": "plain", "signed": True, "measure": "shared", "length": 0.0, "command": 0.3}
CLOSE = 0.6  # from here on, a "close match"
WITHOUT_COMMANDS: dict = {**CHOSEN, "command": 0.0}
CLOSE_WITHOUT = 0.45
CUTS = np.round(np.arange(0, 1, 0.05), 2)


# --------------------------------------------------------------------------- #
# Similarity
# --------------------------------------------------------------------------- #


def weights(score: np.ndarray, level: str = "excess") -> np.ndarray:
    """Channel weights of a fingerprint. Channels without data (not finite) weigh nothing."""
    s = np.where(np.isfinite(score), np.maximum(score, 0.0), 0.0)
    if level == "plain":
        return s
    return np.where(s >= FLAG, s if level == "excess" else 1.0, 0.0)


def similarity(event: np.ndarray, past: np.ndarray, measure: str = "cosine") -> np.ndarray:
    """0 (nothing in common) to 1, of one weight vector (channels) with each row of ``past`` (events x channels)."""
    if measure == "cosine":
        size = np.linalg.norm(event) * np.linalg.norm(past, axis=1)
        return np.maximum(np.divide(past @ event, size, out=np.zeros(len(past)), where=size > 0), 0.0)
    same = np.sign(past) == np.sign(event)
    small, large = np.minimum(np.abs(past), np.abs(event)), np.maximum(np.abs(past), np.abs(event))
    total = np.where(same, large, np.abs(past) + np.abs(event)).sum(1)
    return np.divide((small * same).sum(1), total, out=np.zeros(len(past)), where=total > 0)


def direction(x: pd.Series, middle: float) -> float:
    """1 if the samples of a window rose further above ``middle``, the median before it, than they fell below, else -1."""
    middle = float(np.nan_to_num(middle, nan=float(x.iloc[0])))
    return 1.0 if x.max() - middle >= middle - x.min() else -1.0


# --------------------------------------------------------------------------- #
# Fingerprints of a mission's events
# --------------------------------------------------------------------------- #


def channel_scores(root: str, split: pd.Timestamp, t0: pd.Timestamp, last: pd.Timestamp, windows: list, starts: dict,
                   name: str) -> tuple[np.ndarray, np.ndarray]:
    """(score, direction) of one channel for every event window; score is NaN without data."""
    s = ESAMission(root).read_channel(name, None, last - pd.Timedelta(milliseconds=1)).dropna()
    s = s[~s.index.duplicated(keep="last")]
    n, n_dev = int((last - t0) // rc.BIN), int((split - t0) // rc.BIN)
    err = rc.ChannelErrors(rc.bin_series(s, t0, n))
    null = {w: np.sort(maximum_filter1d(err.series[:, :n_dev], w, axis=1, origin=-(w // 2))[:, i], axis=1)
            for w, i in starts.items()}
    score, up = np.full(len(windows), np.nan), np.zeros(len(windows))
    for j, (a, b) in enumerate(windows):
        x = s.loc[a:b]
        if not len(x):
            continue
        ia, ib = max(0, int((a - t0) // rc.BIN)), int((b - t0) // rc.BIN)
        w = next(q for q in rc.LENGTHS if q >= ib - ia + 1)
        e = rc.window_error(err, ia, ib, s.loc[max(a, t0 + rc.BIN * ib):b])
        score[j] = sum(rc.rarity(e[k], null[w][k]) for k in range(2))
        up[j] = direction(x, err.med[ia])
    return score, up


def mission_scores(root: str, split: pd.Timestamp, processes: int = 4) -> dict[str, np.ndarray]:
    m = ESAMission(root)
    targets = sorted(m.target_channels(), key=lambda c: (len(c), c))
    events = [e for e in m.events() if set(e.channels) & set(targets)]
    index = m.read_channel(targets[0]).index
    t0, last = index[0].floor("D"), index[-1].ceil("D")
    nominal = np.ones(int((split - t0) // rc.BIN), dtype=bool)
    early = m._labels[m._labels["StartTime"] < split]
    for a, b in zip(early["StartTime"], early["EndTime"]):
        nominal[max(0, int((a - t0) // rc.BIN) - 24):int((b - t0) // rc.BIN) + 25] = False
    starts = {w: rc.null_starts(nominal, w, rc.WARMUP_BINS) for w in rc.LENGTHS}
    job = partial(channel_scores, root, split, t0, last, [rc.event_window(e) for e in events], starts)
    if processes > 1:
        with Pool(processes) as pool:
            got = pool.map(job, targets, chunksize=1)
    else:
        got = [job(t) for t in targets]
    start = np.array([e.start for e in events], dtype="datetime64[ns]")
    cmds = {c: np.sort(m.read_telecommand(c).to_numpy().astype("datetime64[ns]")) for c in m.telecommands}
    length = pd.Timedelta(minutes=15) + ch.AFTER
    ref = ch.reference_starts(t0, split, length, list(zip(early["StartTime"], early["EndTime"])))
    hint = ch.CommandHint({c: t for c, t in cmds.items() if len(t)}, ref, length)
    surprise, name = hint.surprise(start - np.timedelta64(15, "m"))
    cls = pd.read_csv(m.root / "anomaly_types.csv", dtype=str).set_index("ID")["Class"].fillna("unknown")
    return {"id": np.array([e.event_id for e in events]), "category": np.array([e.category for e in events]),
            "class": np.array([cls[e.event_id] for e in events]), "start": start,
            "end": np.array([e.end for e in events], dtype="datetime64[ns]"), "split": np.datetime64(split, "ns"),
            "channels": np.array(targets), "score": np.array([g[0] for g in got]).T, "up": np.array([g[1] for g in got]).T,
            "command": np.array([c if c and q <= 0.01 else "" for c, q in zip(name, surprise)])}


# --------------------------------------------------------------------------- #
# Suggestions and their score
# --------------------------------------------------------------------------- #


def suggest(d: dict, late: bool, level: str, signed: bool, measure: str, length: float, command: float) -> pd.DataFrame:
    """One row per event of one half: its class, S's suggestion, the baselines' and the similarity."""
    known = d["class"] != "unknown"
    v = weights(d["score"], level) * (d["up"] if signed else 1.0)
    hours = np.log10(1 + (d["end"] - d["start"]) / np.timedelta64(1, "h"))
    rows = []
    for j in np.flatnonzero(known & ((d["start"] >= d["split"]) == late)):
        past = np.flatnonzero(known & (d["end"] < d["start"][j]))
        row = {"id": d["id"][j], "category": d["category"][j], "class": d["class"][j], "S": "", "F": "", "L": "",
               "similarity": 0.0, "near": False, "answerable": bool((d["class"][past] == d["class"][j]).any())}
        if len(past):
            sim = (1 - length - command) * similarity(v[j], v[past], measure)
            sim += length * np.maximum(0, 1 - np.abs(hours[past] - hours[j])) + command * (d["command"][past] == d["command"][j])
            order = past[np.lexsort((-d["end"][past].astype("int64"), -np.round(sim, 9)))]  # ties: the latest first
            c = d["class"][order]
            row |= {"S": c[0], "similarity": float(sim.max()), "near": bool((c[:NEAR] == d["class"][j]).any()),
                    "F": Counter(d["class"][past]).most_common(1)[0][0], "L": d["class"][past[np.argmax(d["end"][past])]]}
        rows.append(row)
    return pd.DataFrame(rows)


def per_class(t: pd.DataFrame, who: str) -> np.ndarray:
    """Share of right answers per true class, over answerable events, classes in name order."""
    a = t[t["answerable"]]
    return (a[who] == a["class"]).groupby(a["class"]).mean().to_numpy()


def result(t: pd.DataFrame, cut: float) -> dict:
    a = t[t["answerable"]]
    acc = {w: per_class(t, w) for w in "SFL"}
    best = max("FL", key=lambda w: acc[w].mean())
    pick = np.random.default_rng(SEED).integers(0, len(acc["S"]), (N_BOOT, len(acc["S"])))
    ci = [float(q) for q in np.percentile((acc["S"] - acc[best])[pick].mean(1), [2.5, 97.5])]
    close = t[t["similarity"] >= cut]
    right = float((close["S"] == close["class"]).mean()) if len(close) else 0.0
    out = {"events": len(t), "answerable": len(a), "classes": len(acc["S"]),
           "balanced": {w: float(v.mean()) for w, v in acc.items()}, "plain": {w: float((a[w] == a["class"]).mean()) for w in "SFL"},
           "best_baseline": best, "S_minus_best_ci95": ci, "among_three_nearest": float(a["near"].mean()),
           "close": len(close), "close_right": right, "close_share": len(close) / len(t)}
    an = t[t["category"] == "Anomaly"]
    ok = an[an["answerable"]]
    out["anomalies"] = {"events": len(an), "answerable": len(ok), **{w: int((ok[w] == ok["class"]).sum()) for w in "SFL"},
                        "among_three_nearest": int(ok["near"].sum()), "close": int((an["similarity"] >= cut).sum()),
                        "close_right": int(((an["similarity"] >= cut) & (an["S"] == an["class"])).sum())}
    out["rules"] = [ci[0] > 0, right >= 0.7 and out["close_share"] >= 0.3]
    out["pass"] = all(out["rules"])
    return out


def load(path: str) -> dict:
    with np.load(path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def develop(paths: list[str]) -> list[dict]:
    """Every setting on the first halves, best mean class-balanced accuracy first; for the best one, every cut."""
    data, out = [load(p) for p in paths], []
    for values in itertools.product(*GRID.values()):
        s = dict(zip(GRID, values))
        each = [result(suggest(d, False, **s), 0.0) for d in data]
        out.append({"setting": s, "mean": float(np.mean([q["balanced"]["S"] for q in each])), "each": each})
    out.sort(key=lambda q: -q["mean"])
    best = [suggest(d, False, **out[0]["setting"]) for d in data]
    out[0]["cuts"] = {str(c): [[q[k] for k in ("close_right", "close_share")] for q in (result(t, c) for t in best)]
                      for c in CUTS}
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("scores")
    q.add_argument("--root", required=True)
    q.add_argument("--split", type=pd.Timestamp, required=True)
    q.add_argument("--out", type=Path, required=True)
    q = sub.add_parser("develop")
    q.add_argument("--scores", nargs="+", required=True)
    q.add_argument("--json", type=Path, required=True)
    q = sub.add_parser("test")
    q.add_argument("--scores", required=True)
    q.add_argument("--json", type=Path, required=True)
    a = p.parse_args(argv)
    if a.cmd == "scores":
        np.savez(a.out, **mission_scores(a.root, a.split))
        return
    if a.cmd == "develop":
        out = develop(a.scores)
        a.json.write_text(json.dumps(out, indent=1))
        return
    if a.json.exists():
        raise SystemExit("give a new --json file: the test is run once")
    d = load(a.scores)
    t = suggest(d, True, **CHOSEN)
    out = {**result(t, CLOSE), "without_commands": result(suggest(d, True, **WITHOUT_COMMANDS), CLOSE_WITHOUT)}
    a.json.write_text(json.dumps({**out, "rows": t.to_dict("records")}, indent=1, default=str))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
