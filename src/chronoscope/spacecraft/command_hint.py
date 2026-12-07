"""
EXP-017: was an event preceded by an unusual telecommand?

Every telecommand has a base rate: the share of random reference windows that contain it.
A window's surprise is the share of reference windows whose rarest command is at least as
rare as this window's. An event is command-linked if its surprise is at most alpha.

This is a hint about the kind of event. A command just before an event need not be its cause.

CLI:
    python -m src.chronoscope.spacecraft.command_hint --root <ESA-Mission1> --split 2007-01-01 --part tune --json dev.json
    python -m src.chronoscope.spacecraft.command_hint --root <...> --split <...> --part test|all --window W --alpha A --json out.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact

from src.chronoscope.spacecraft.esa_adb import ESAMission

AFTER = pd.Timedelta(minutes=5)
GUARD = pd.Timedelta(hours=2)
WINDOWS = (5, 15, 30, 60, 120)  # minutes
ALPHAS = (0.01, 0.02, 0.05, 0.1, 0.2, 0.5)
N_REF = 5000
SEED = 17


def counts(times: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """How many of the sorted times lie in each closed window."""
    return np.searchsorted(times, ends, "right") - np.searchsorted(times, starts, "left")


def reference_starts(lo, hi, length, busy: list, n: int = N_REF, seed: int = SEED) -> np.ndarray:
    """n random window starts in [lo, hi) whose window stays GUARD away from every busy interval."""
    a = np.array([np.datetime64(x - GUARD, "ns") for x, _ in busy], dtype="datetime64[ns]")
    b = np.array([np.datetime64(y + GUARD, "ns") for _, y in busy], dtype="datetime64[ns]")
    order = np.argsort(a)
    a, b = a[order], np.maximum.accumulate(b[order]) if len(b) else b
    rng = np.random.default_rng(seed)
    base, width = np.datetime64(lo, "ns"), np.timedelta64(length, "ns")
    span = int((hi - lo - length) / pd.Timedelta(1))
    out = np.empty(0, dtype="datetime64[ns]")
    for _ in range(1000):
        s = base + rng.integers(0, span, n).astype("timedelta64[ns]")
        k = np.searchsorted(a, s + width, "right")  # busy intervals that begin before the window ends
        clear = (k == 0) | (np.r_[b, base][np.maximum(k - 1, 0)] < s)
        out = np.r_[out, s[clear]]
        if len(out) >= n:
            return out[:n]
    raise ValueError("not enough unlabelled time for the reference")


class CommandHint:
    """Learns base rates from reference windows, then gives the surprise of any window."""

    def __init__(self, commands: dict[str, np.ndarray], ref: np.ndarray, length: pd.Timedelta) -> None:
        self.commands, self.width = commands, np.timedelta64(length, "ns")
        self.rate = {}
        rarest = np.ones(len(ref))
        for c, t in commands.items():
            hit = counts(t, ref, ref + self.width) > 0
            self.rate[c] = float(hit.mean())
            rarest[hit] = np.minimum(rarest[hit], self.rate[c])
        self.null = np.sort(rarest)

    def surprise(self, starts: np.ndarray) -> tuple[np.ndarray, list[str | None]]:
        rarest, name = np.full(len(starts), np.inf), [None] * len(starts)
        for c, t in self.commands.items():
            for i in np.flatnonzero(counts(t, starts, starts + self.width) > 0):
                if self.rate[c] < rarest[i]:
                    rarest[i], name[i] = self.rate[c], c
        s = np.searchsorted(self.null, np.minimum(rarest, 1.0), "right") / len(self.null)
        return np.where(np.isinf(rarest), 1.0, s), name


def balanced(linked: np.ndarray, rare: np.ndarray) -> float:
    return float((linked[rare].mean() + (~linked[~rare]).mean()) / 2)


def class_bootstrap(linked: np.ndarray, rare: np.ndarray, cls: np.ndarray, n: int = 10_000, seed: int = SEED) -> list[float]:
    """95% CI of balanced accuracy, resampling classes within each category."""
    rng, total = np.random.default_rng(seed), np.zeros(n)
    for right, mask in ((linked, rare), (~linked, ~rare)):
        _, k = np.unique(cls[mask], return_inverse=True)
        good, size = np.bincount(k, right[mask]), np.bincount(k)
        pick = rng.integers(0, len(size), (n, len(size)))
        total += good[pick].sum(1) / size[pick].sum(1)
    return [float(q) for q in np.percentile(total / 2, [2.5, 97.5])]


def summary(linked: np.ndarray, rare: np.ndarray, cls: np.ndarray) -> dict:
    a, b = int(linked[rare].sum()), int(linked[~rare].sum())
    table = [[a, int(rare.sum()) - a], [b, int((~rare).sum()) - b]]
    return {"rare_linked": f"{a}/{rare.sum()}", "anomaly_linked": f"{b}/{(~rare).sum()}",
            "balanced_accuracy": balanced(linked, rare), "ci95": class_bootstrap(linked, rare, cls),
            "fisher_p": float(fisher_exact(table, "greater")[1]), "accuracy": float((linked == rare).mean()),
            "majority_accuracy": float(max(rare.mean(), 1 - rare.mean()))}


def run(mission: ESAMission, split: pd.Timestamp, part: str, window: int | None = None, alpha: float | None = None) -> dict:
    cmds = {c: np.sort(mission.read_telecommand(c).to_numpy().astype("datetime64[ns]")) for c in mission.telecommands}
    cmds = {c: t for c, t in cmds.items() if len(t)}
    lab = mission._labels
    early = lab[lab["StartTime"] < split]
    busy = list(zip(early["StartTime"], early["EndTime"]))
    targets = mission.target_channels()
    lo = mission.read_channel(targets[0]).index[0].floor("D")
    meta = pd.read_csv(mission.root / "anomaly_types.csv").set_index("ID")["Class"]
    ev = [e for e in mission.events() if set(e.channels) & set(targets)]
    ev = [e for e in ev if part == "all" or (e.start < split) == (part == "tune")]
    start = np.array([e.start for e in ev], dtype="datetime64[ns]")
    rare = np.array([e.category == "Rare Event" for e in ev])
    cls = np.array([e.event_id if meta[e.event_id] == "unknown" else meta[e.event_id] for e in ev])

    def hint(w: int):
        length = pd.Timedelta(minutes=w) + AFTER
        h = CommandHint(cmds, reference_starts(lo, split, length, busy), length)
        return h.surprise(start - np.timedelta64(w, "m"))

    if part == "tune":
        grid = []
        for w in WINDOWS:
            s, _ = hint(w)
            grid += [{"window": w, "alpha": q, **summary(s <= q, rare, cls)} for q in ALPHAS]
        best = max(grid, key=lambda g: (round(g["balanced_accuracy"], 9), -g["alpha"], -g["window"]))
        return {"part": part, "commands": len(cmds), "best": best, "grid": grid}
    s, name = hint(window)
    linked = s <= alpha
    plain = np.zeros(len(ev), dtype=int)
    for t in cmds.values():
        plain += counts(t, start - np.timedelta64(30, "m"), start)
    out = {"part": part, "split": str(split), "window": window, "alpha": alpha, "commands": len(cmds),
           "result": summary(linked, rare, cls), "any_command_30min": summary(plain > 0, rare, cls)}
    if part == "all":
        early_ev = np.array([e.start < split for e in ev])
        out["by_half"] = {k: summary(linked[m], rare[m], cls[m]) for k, m in (("early", early_ev), ("late", ~early_ev))}
    out["pass"] = out["result"]["ci95"][0] > 0.5
    out["events"] = [{"id": e.event_id, "category": e.category, "class": str(c), "surprise": float(x), "command": n}
                     for e, c, x, n in zip(ev, cls, s, name)]
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="EXP-017: was an event preceded by an unusual telecommand?")
    ap.add_argument("--root", required=True)
    ap.add_argument("--split", type=pd.Timestamp, required=True)
    ap.add_argument("--part", choices=["tune", "test", "all"], required=True)
    ap.add_argument("--window", type=int)
    ap.add_argument("--alpha", type=float)
    ap.add_argument("--json", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.part != "tune":
        if args.window is None or args.alpha is None:
            ap.error("needs the frozen --window and --alpha")
        if args.json.exists():
            ap.error(f"{args.json} exists: this is run once")
    r = run(ESAMission(args.root), args.split, args.part, args.window, args.alpha)
    args.json.write_text(json.dumps(r, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "events"}, indent=1))


if __name__ == "__main__":
    main()
