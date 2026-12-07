"""
EXP-016: EXP-012's affected-channel ranking on channels that hold status words.

Each state of a channel becomes a 0/1 series (1 while the channel is in that state), the
frozen EXP-012 errors and rarities are computed on it unchanged, and the channel's score is
the largest over its states. For a two-state channel both series give the same score.

GlobalSTD runs on the same series with ESA's unlabelled-only mean and SD. A state that never
changed in the reference half has SD 0; the SD is floored so that a change there ranks
first, instead of scoring 0, which would handicap the baseline.

HONEST LIMITS
- On 0/1 data "how big was the jump" only means "did it flip, and how rarely does it flip".
- A flip on a channel that never flipped before gets an arbitrary, huge score.

CLI (refuses to overwrite its output: run once):
    python -m src.chronoscope.spacecraft.status_channels --root <ESA-Mission3> --split 2004-01-01 --json out.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft.esa_adb import ESAMission

THRESHOLD = 3.29  # EXP-012's flag threshold
SD_FLOOR = 1e-9
METHODS = ("rarity", "B1_globalstd", "B1_globalstd_no_floor", "B3_usual_suspects")


def read_states(mission: ESAMission, name: str) -> pd.Series:
    """A channel's words, one per timestamp, oldest first."""
    obj = pd.read_pickle(mission.root / "channels" / f"{name}.zip")
    s = (obj.iloc[:, 0] if isinstance(obj, pd.DataFrame) else pd.Series(obj)).dropna()
    s.index = pd.to_datetime(s.index, utc=True).tz_localize(None)
    s = s.sort_index(kind="stable")
    return s[~s.index.duplicated(keep="last")]


def indicators(s: pd.Series) -> list[pd.Series]:
    """One 0/1 series per state."""
    codes, states = pd.factorize(s.to_numpy(), sort=True)
    return [pd.Series((codes == k).astype(float), index=s.index) for k in range(len(states))]


def max_z(x: np.ndarray, mu: float, sd: float, floor: float) -> float:
    sd = max(sd, floor)
    return float(np.abs(x - mu).max() / sd) if sd > 0 else 0.0


def run(mission: ESAMission, split: pd.Timestamp, warmup: int = rc.WARMUP_BINS) -> dict:
    targets = sorted(mission.target_channels(), key=lambda c: (len(c), c))
    first = read_states(mission, targets[0]).index
    t0, last = first[0].floor("D"), first[-1].ceil("D")
    n, n_dev = int((last - t0) // rc.BIN), int((split - t0) // rc.BIN)
    events = [e for e in mission.events() if set(e.channels) & set(targets)]
    real = len(events)
    events = events + rc.quiet_windows(mission, split + rc.BEFORE, last)

    lab = mission._labels[mission._labels["StartTime"] < split]
    nominal = np.ones(n_dev, dtype=bool)
    grid = pd.date_range(t0, split, freq="30s", inclusive="left")
    plain = np.ones(len(grid), dtype=bool)
    for a, b in zip(lab["StartTime"], lab["EndTime"]):
        nominal[max(0, int((a - t0) // rc.BIN) - 24):max(0, int((b - t0) // rc.BIN) + 25)] = False
        plain[grid.searchsorted(a):grid.searchsorted(b, "right")] = False
    starts = {w: rc.null_starts(nominal, w, warmup) for w in rc.LENGTHS}

    wins = [rc.event_window(e) for e in events]
    ab = [(max(0, int((a - t0) // rc.BIN)), int((b - t0) // rc.BIN)) for a, b in wins]
    ne, nc = len(events), len(targets)
    score = {m: np.full((ne, nc), -np.inf) for m in METHODS}
    avail = np.zeros((ne, nc), dtype=bool)
    n_states = {}
    for c, name in enumerate(targets):
        states = read_states(mission, name)
        states = states[states.index < last]
        hold = np.maximum(states.index[states.index < split].searchsorted(grid, "right") - 1, 0)[plain]
        series = indicators(states)
        n_states[name] = len(series)
        for s in series:
            err = rc.ChannelErrors(rc.bin_series(s, t0, n))
            null = {}
            for w in rc.LENGTHS:
                roll = maximum_filter1d(err.series[:, :n_dev], w, axis=1, origin=-(w // 2))
                null[w] = np.sort(roll[:, starts[w]], axis=1)
            ref = s.to_numpy()[hold]
            mu, sd = float(ref.mean()), float(ref.std())
            for j, ((a, b), (ia, ib)) in enumerate(zip(wins, ab)):
                x = s.loc[a:b]
                if x.empty:
                    continue
                avail[j, c] = True
                w = next(q for q in rc.LENGTHS if q >= ib - ia + 1)
                e = rc.window_error(err, ia, ib, s.loc[max(a, t0 + rc.BIN * ib):b])
                for m, v in (("rarity", sum(rc.rarity(e[k], null[w][k]) for k in range(2))),
                             ("B1_globalstd", max_z(x.to_numpy(), mu, sd, SD_FLOOR)),
                             ("B1_globalstd_no_floor", max_z(x.to_numpy(), mu, sd, 0.0))):
                    score[m][j, c] = max(score[m][j, c], v)
        print(f"{name} done", flush=True)
    suspects = [e for e in mission.events(("Anomaly",)) if e.start < split]
    score["B3_usual_suspects"][:] = [sum(t in e.channels for e in suspects) for t in targets]

    rng = np.random.default_rng(rc.SEED)
    order = {m: [rc.ranking(v[j], avail[j], rng) for j in range(ne)] for m, v in score.items()}
    labelled = np.array([[t in e.channels for t in targets] for e in events]) & avail
    flag = score["rarity"] >= THRESHOLD
    out: dict = {"split": str(split), "states": n_states, "groups": {}}
    for half in ("test", "reference"):
        for cat in ("Anomaly", "Rare Event"):
            js = [j for j in range(real) if events[j].category == cat and labelled[j].any()
                  and (events[j].start >= split) == (half == "test")]
            if not js:
                continue
            p = [rc.chance_hit(int(labelled[j].sum()), int(avail[j].sum())) for j in js]
            hit = {m: np.array([labelled[j, o[j][:3]].any() for j in js]) for m, o in order.items()}
            g = {"events": len(js), "chance_top3": sum(p),
                 "top3": {m: int(h.sum()) for m, h in hit.items()},
                 "p_vs_chance": {m: rc.poisson_binomial_tail(p, int(h.sum())) for m, h in hit.items()},
                 "rarity_minus_B1_ci95": rc.paired_bootstrap(hit["rarity"], hit["B1_globalstd"]),
                 "flags": rc._counts(flag[js], labelled[js])}
            out["groups"][f"{half} {cat}"] = g
    quiet = np.arange(ne) >= real
    out["quiet_windows"] = {"n": int(quiet.sum()), "with_a_flag": int(flag[quiet].any(1).sum())}
    g = out["groups"].get("test Anomaly")
    if g and g["events"] >= 3:
        chance, b1 = g["p_vs_chance"]["rarity"] < 0.01, g["rarity_minus_B1_ci95"][0] > 0
        out["pass"] = {"beats_chance": chance, "beats_B1": b1}
        out["verdict"] = "PASS" if chance and b1 else "FAIL"
    else:
        out["verdict"] = "NO VERDICT"
    out["events"] = [{"id": e.event_id, "category": e.category, "start": str(e.start),
                      "labelled": int(labelled[j].sum()), "available": int(avail[j].sum()),
                      "top3": {m: [[targets[c], float(score[m][j, c])] for c in o[j][:3]] for m, o in order.items()},
                      "hit": {m: bool(labelled[j, o[j][:3]].any()) for m, o in order.items()}}
                     for j, e in enumerate(events[:real])]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="EXP-016: affected-channel ranking on status channels.")
    ap.add_argument("--root", required=True)
    ap.add_argument("--split", type=pd.Timestamp, required=True)
    ap.add_argument("--json", type=Path, required=True)
    args = ap.parse_args()
    if args.json.exists():
        raise SystemExit(f"{args.json} exists: this is run once.")
    r = run(ESAMission(args.root), args.split)
    args.json.write_text(json.dumps(r, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "events"}, indent=1))


if __name__ == "__main__":
    main()
