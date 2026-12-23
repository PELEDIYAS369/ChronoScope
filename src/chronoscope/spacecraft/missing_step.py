"""
EXP-057: the step that should have come and did not.

On and off signals of a machine that works in steps all look normal one by one, even when a sensor or a valve is broken:
each of them has been on and off before. What is wrong is the order or the waiting time. This learns from normal
operation which change always follows which other one and how long that takes. In a fault it ranks the signals by the
answers that did not come, or came later than ever (``missing``), and by the calls that got no answer (``unanswered``).

Practice: the lathe of EXP-056 and made-up faults in the station's normal run. Test, once: the part-marking station of
DAYPSCI v1 (doi 10.71486/2drf-1g53, CC BY 4.0): a real Siemens control with simulated sensors and valves, 14 signals.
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

from src.chronoscope.spacecraft.short_faults import plant_score, rarity

SHARE = 0.95  # of the calls that must have been answered before the next call of the same kind
LEAST = 5  # calls seen
MOST_VALUES = 6  # more different values than this: not a signal with states
STEP_MS = 5  # one sample, about one cycle of the station's control
SIGNALS = ["a0", "a1", "b0", "b1", "c0", "c1", "B_1", "B_2", "YA_p", "YA_m", "YB_p", "YB_m", "YC_p", "YC_m"]
FAULT_STATE = "7"
METHODS = ("new", "shipped", "z of the mean", "longest rest")
MIN_RIGHT = 0.60
SEED = 57
TIES = 200

Change = tuple[int, float]  # channel, the value it turns to


def changes(v: np.ndarray, channels: list[int], starts: np.ndarray | None = None) -> dict[Change, np.ndarray]:
    """change -> the samples where it happens. ``starts``: first samples of new recordings, where a jump means nothing."""
    out = {}
    for c in channels:
        at = np.flatnonzero(np.diff(v[:, c]) != 0) + 1
        if starts is not None:
            at = at[~np.isin(at, starts)]
        for q in np.unique(v[at, c]):
            out[c, float(q)] = at[v[at, c] == q]
    return out


def stateful(v: np.ndarray) -> list[int]:
    """The channels that switch between a few values."""
    return [c for c in range(v.shape[1]) if 2 <= len(np.unique(v[:, c])) <= MOST_VALUES]


def learn(seen: dict[Change, np.ndarray], ends: np.ndarray, since: dict[Change, float] | None = None,
          least: int = LEAST) -> dict[tuple[Change, Change], np.ndarray]:
    """(call, answer) -> how long every answer took, for each pair where the answer practically always came before the next
    call. ``seen``: the sorted times of every change. ``ends``: where the recordings end; a call cut off by one says nothing.
    ``since``: from when on the times of a change are complete, where that is not from the beginning."""
    out, ends = {}, np.asarray(ends)
    for call, a in seen.items():
        again, stop = np.r_[a[1:], np.inf], ends[np.searchsorted(ends, a, "right")]
        for answer, b in seen.items():
            # every answer serves one call, so too few answers cannot be enough
            old = since.get(answer, -np.inf) if since else -np.inf
            if answer == call or len(a) < least or len(b) < SHARE * (np.count_nonzero(a >= old) - len(ends)) or not len(b):
                continue
            first = np.r_[b, np.inf][np.searchsorted(b, a)]
            came = (first <= again) & (first < stop)
            came &= a >= old
            whole = came | ((again < stop) & (a >= old))
            if whole.sum() >= least and came[whole].mean() >= SHARE:
                out[call, answer] = (first - a)[came].astype(float)
    return out


def judge_waits(seen: dict[Change, np.ndarray], start: float, end: float, learned: dict[tuple[Change, Change], np.ndarray],
                tick: dict[int, float] | None = None, late_from: float = -np.inf) -> tuple[dict[int, float], list[dict]]:
    """(channel -> score, the waits longer than ever before) for the event from ``start`` to ``end``. Waits up to ``tick`` of
    the two channels, one step of their clock, count as no wait. Waits that were longer than ever already at ``late_from`` belong to
    something older and are left out. The test of EXP-057 had neither."""
    missing, unanswered, why = {}, {}, []
    for (call, answer), past in learned.items():
        at = seen.get(call)
        if at is None or not len(at):
            continue
        b = seen.get(answer, np.array([], float))
        came = np.r_[b, end][np.searchsorted(b, at)]
        until = np.minimum(came, np.r_[at[1:], end])
        if tick:
            past = np.maximum(past, max(tick[call[0]], tick[answer[0]]))
        inside = (until > start) & (at + past.max() >= late_from)
        if not inside.any():
            continue
        k = int(np.argmax(np.where(inside, until - at, -1)))
        waited = float(until[k] - at[k])
        s = rarity(waited, past)
        missing[answer[0]] = max(missing.get(answer[0], 0.0), s)
        unanswered[call[0]] = max(unanswered.get(call[0], 0.0), s)
        if waited > past.max():
            why.append({"call": call, "answer": answer, "waited": waited, "longest before": float(past.max()), "score": s,
                        "came": bool(np.searchsorted(b, at[k]) < len(b) and came[k] <= until[k]), "times": len(past),
                        "usual": float(np.quantile(past, 0.99, method="higher"))})
    score = {c: missing.get(c, 0.0) + unanswered.get(c, 0.0) for c in sorted(missing.keys() | unanswered.keys())}
    return score, sorted(why, key=lambda w: -w["score"])


def rules(v: np.ndarray, ends: np.ndarray | None = None) -> dict[tuple[Change, Change], np.ndarray]:
    """``learn`` from (samples, channels). ``ends``: one past the last sample of every recording in v."""
    ends = np.array([len(v)]) if ends is None else np.asarray(ends)
    return learn(changes(v, stateful(v), ends[:-1]), ends)


def broken(v: np.ndarray, a: int, learned: dict[tuple[Change, Change], np.ndarray],
           tick: dict[int, float] | None = None) -> tuple[np.ndarray, list[dict]]:
    """(score of every channel, the rules behind it) for the event v[a:]; v may begin some time before it."""
    score, why = judge_waits(changes(v, sorted({c for pair in learned for c, _ in pair})), a, len(v), learned, tick)
    return np.array([score.get(c, 0.0) for c in range(v.shape[1])]), why


# --- the station ----------------------------------------------------------------

def rows(raw: bytes) -> tuple[list[dict], np.ndarray]:
    """(the rows, their times in milliseconds) of one run."""
    r = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
    t = [dt.datetime.strptime(x["ts_plc"], "%d/%m/%Y %H:%M:%S,%f") for x in r]
    return r, np.array([(x - t[0]).total_seconds() * 1000 for x in t])


def sampled(r: list[dict], t: np.ndarray, first: int, end: float) -> np.ndarray:
    """(samples, SIGNALS) from row ``first`` up to the time ``end``: the last state known at the end of every sample."""
    x = np.array([[float(q[s]) for s in SIGNALS] for q in r])
    at = t[first] + np.arange(int((end - t[first]) // STEP_MS) + 1) * STEP_MS + STEP_MS - 1
    return x[np.maximum(np.searchsorted(t, at, "right") - 1, first)]


def named(readme: str) -> dict[int, set[str]]:
    """part -> the signals that were made faulty, from the notes of a run."""
    out = {}
    for part, what in re.findall(r"Part (\d+) \(([^)]*)\)", readme):
        names = {("B_" + n[1]) if n in ("B1", "B2") else n for n in re.findall(r"Y[ABC]_[pm]|[abc][01]|B[12]", what)}
        out[int(part)] = names
    return out


def longest_rest(past: np.ndarray, event: np.ndarray, a: int) -> np.ndarray:
    """The simple rival: how rare the longest rest of each signal alone is."""
    out = np.zeros(past.shape[1])
    for c in range(past.shape[1]):
        def rests(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
            at = np.r_[0, np.flatnonzero(np.diff(x) != 0) + 1]
            return x[at], np.diff(np.r_[at, len(x)]), np.r_[at[1:], len(x)]
        s, d, _ = rests(past[:, c])
        for q, n, end in zip(*rests(event[:, c]), strict=True):
            if end > a and (s == q).any():
                out[c] = max(out[c], rarity(float(n), d[s == q].astype(float)))
    return out


def judge(past: np.ndarray, learned: dict, event: np.ndarray, a: int, right: set[str]) -> dict:
    """Is a faulty signal first or among the first three, for every method, averaged over TIES orders of equal scores?"""
    v = np.concatenate([past, event])
    i = len(past) + a
    new, why = broken(event, a, learned)
    scores = {"new": new, "shipped": np.array([plant_score(v[:, c], i, len(v)) for c in range(v.shape[1])]),
              "z of the mean": np.abs(event[a:].mean(0) - past.mean(0)) / np.maximum(past.std(0), 1e-9),
              "longest rest": longest_rest(past, event, a)}
    good, rng, out = np.array([s in right for s in SIGNALS]), np.random.default_rng(SEED), {}
    for m, s in scores.items():
        top = np.array([good[np.lexsort((rng.permutation(len(s)), -s))[:3]] for _ in range(TIES)])
        out[m] = {"first": float(top[:, 0].mean()), "in3": float(top.any(1).mean())}
    out["why"] = [{**w, "call": [SIGNALS[w["call"][0]], w["call"][1]], "answer": [SIGNALS[w["answer"][0]], w["answer"][1]]} for w in why[:3]]
    return out


def run(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        base = next(n for n in names if "baseline" in n and n.endswith(".csv"))
        r, t = rows(z.read(base))
        past = sampled(r, t, 0, t[-1])
        learned = rules(past)
        cases, quiet = [], []
        for n in sorted(x for x in names if x.endswith(".csv") and x != base):
            faults = named(z.read(n.rsplit("/", 1)[0] + "/README.md").decode())
            r, t = rows(z.read(n))
            part = np.array([int(q["part_id"]) for q in r])
            state = np.array([q["gemma"] == FAULT_STATE for q in r])
            for p in sorted(set(part.tolist()) - {0}):
                i = int(np.flatnonzero(part == p)[0])
                later = np.flatnonzero(part > p)
                stop = int(later[0]) if len(later) else len(r) - 1
                stopped = np.flatnonzero(state[i:stop + 1])
                end = t[i + stopped[0]] if len(stopped) else t[stop]
                before = np.flatnonzero(part == p - 1)
                first = int(before[0]) if len(before) else 0
                event, a = sampled(r, t, first, end), int((t[i] - t[first]) // STEP_MS)
                if p in faults:
                    cases.append({"run": n.split("/")[-1][3:-4], "part": p, "right": sorted(faults[p]), "seconds": float(end - t[i]) / 1000,
                                  "machine stopped": bool(len(stopped)), **judge(past, learned, event, a, faults[p])})
                elif p - 1 not in faults and not len(stopped):
                    why = broken(event, a, learned)[1]
                    quiet.append({"run": n.split("/")[-1][3:-4], "part": p, "late": len(why),
                                  "largest": max((w["waited"] / max(w["longest before"], 1.0) for w in why), default=1.0)})
    return {"rules": len(learned), "cases": cases, "normal parts": quiet, **summary(cases)}


def summary(cases: list[dict], rounds: int = 10_000) -> dict:
    """Every kind of fault in one signal counts once, however often it was repeated."""
    groups: dict[tuple, list[dict]] = {}
    for c in cases:
        groups.setdefault((c["run"], *c["right"]), []).append(c)
    score = {m: {k: np.array([np.mean([c[m][k] for c in g]) for g in groups.values()]) for k in ("first", "in3")} for m in METHODS}
    pick = np.random.default_rng(SEED).integers(0, len(groups), (rounds, len(groups)))
    lead = {m: [float((score["new"]["in3"] - score[m]["in3"]).mean()),
                *map(float, np.percentile((score["new"]["in3"] - score[m]["in3"])[pick].mean(1), [2.5, 97.5]))] for m in METHODS[1:]}
    kinds = sorted({g[0] for g in groups})
    out = {"parts": len(cases), "kinds of fault": len(groups), "all": {m: {k: float(x.mean()) for k, x in score[m].items()} for m in METHODS},
           "by run": {r: {m: float(np.mean([x for g, x in zip(groups, score[m]["in3"], strict=True) if g[0] == r])) for m in METHODS} for r in kinds},
           "lead in3": lead,
           "question 1": {"right often enough": bool(score["new"]["in3"].mean() >= MIN_RIGHT), "beats shipped": lead["shipped"][1] > 0},
           "question 2": {f"beats {m}": lead[m][1] > 0 for m in METHODS[2:]}}
    for q in ("question 1", "question 2"):
        out[q]["verdict"] = "PASS" if all(out[q].values()) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-057: the step that should have come and did not.")
    p.add_argument("--data", required=True, type=Path, help="2026_Martin_DAYPSCI_v1.zip")
    p.add_argument("--json", required=True, type=Path)
    args = p.parse_args(argv)
    if args.json.exists():
        p.error("--json names a new file: the test is run once")
    out = run(args.data)
    args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("cases", "normal parts")}, indent=1))


if __name__ == "__main__":
    main()
