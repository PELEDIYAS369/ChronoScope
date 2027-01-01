"""Research code of EXP-079: the live alert of EXP-078, whose memory of earlier troubles now keeps an eye on its own wrong messages. Not used by the
product.

What a returning status change is worth is unchanged (returning_flags.weights). Two things are new:
  few signs     when only one or two signals of the last hour were seen in an earlier trouble, the best weight counts FEW times as much;
  own level     every week the weight that is needed is set again: the lowest one with which the whole alert, all parts together, would have sent
                at most ALL wrong messages a month in the last three years. The memory itself may always send LEAST and never more than MOST.
A message is known to be wrong a week after it, when the team has noted no trouble for it. Until there are 60 days to look back on, FIRST is the level.

    python -m src.chronoscope.spacecraft.strict_memory --get ROOT          Hubble's telemetry, shortened (about an hour)
    python -m src.chronoscope.spacecraft.strict_memory --count ROOT        signals and troubles of the test, nothing scored
    python -m src.chronoscope.spacecraft.strict_memory --test ROOT --json F    the test, once
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import hubble, self_learning
from src.chronoscope.spacecraft import jump_alerts as jumps
from src.chronoscope.spacecraft import returning_flags as back
from src.chronoscope.spacecraft import space_alerts as whole
from src.chronoscope.spacecraft import status_alerts as status

DAY, START, WEEK, HOUR = jumps.DAY, jumps.START, jumps.WEEK, jumps.HOUR
FEW, SIGN = 0.85, 0.34  # one or two signals of at least this weight are few
LEVELS = np.array([0.2, 0.25, 0.3, 0.34, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9])
ALL, LEAST, MOST, FIRST = 0.85, 0.1, 0.6, 0.6  # wrong messages a month; the level at the start
BACK, FEWEST_DAYS = 1100, 60  # days to look back on, and how many of them must have readings

Noted = list[tuple[str, float, float]]


def signs(e: np.ndarray, when: np.ndarray, w: np.ndarray, t: np.ndarray) -> np.ndarray:
    """The best weight among the changes of the last hour, for every sample at which a change came back; less if only few signals say so."""
    out = np.zeros(len(t))
    ok = w >= 0.1
    i, w, c = np.round((when[ok] - t[0]) / 900).astype(int), w[ok], e[ok, 4].astype(int)
    o = np.argsort(i, kind="stable")
    i, w, c = i[o], w[o], c[o]
    for a in np.unique(i):
        if START <= a < len(t):
            k = slice(np.searchsorted(i, a - HOUR + 1), np.searchsorted(i, a, side="right"))
            many = len(set(c[k][w[k] >= SIGN].tolist())) > 2
            out[a] = w[k].max() * (1 if many else FEW)
    return out


def strict(high: np.ndarray, t: np.ndarray, there: np.ndarray, others: np.ndarray, found: Noted, neither: list[tuple[float, float]]) -> tuple[np.ndarray, np.ndarray]:
    """(messages of the memory, its level in every week). ``others``: the messages of the parts without a memory."""
    on = [jumps.begins(high, level) for level in LEVELS]

    def wrong(q: np.ndarray) -> np.ndarray:
        return np.sort(q[whole.compare(q, found, neither)[1]])

    own = [whole.messages(o, t) for o in on]
    alone, together = [wrong(q) for q in own], [wrong(status.joined([others, q])) for q in own]
    days, out, levels = np.cumsum(there) / DAY, np.zeros(len(high), bool), []
    for a in range(START, len(high), WEEK):
        b = max(START, a - BACK * DAY)
        months, k = (days[a] - days[b]) / jumps.MONTH, int(np.argmin(np.abs(LEVELS - FIRST)))
        if days[a] - days[b] >= FEWEST_DAYS:
            for k in range(len(LEVELS)):
                mine, both = (np.searchsorted(q[k], t[a] - back.LATER) - np.searchsorted(q[k], t[b]) for q in (alone, together))
                if mine <= MOST * months and (both <= ALL * months or mine <= LEAST * months):
                    break
        levels.append(LEVELS[k])
        out[a:a + WEEK] = on[k][a:a + WEEK]
    return whole.messages(out, t), np.array(levels)


def marks(everything: dict, apart: dict) -> dict[str, bool]:
    """The pass marks. ``apart``: the same without the commonest trouble."""
    new, last, other = everything["rules"]["new"], everything["rules"]["last"], apart["rules"]["new"]
    quiet = new["wrong a month"] <= 1.0
    return {"1 usable": bool(quiet and new["share"] >= 0.4 and other["share"] >= 0.4),
            "2 better than the best quiet alert so far": bool(quiet and everything["ahead of"]["before"][1] > 0 and apart["ahead of"]["before"][1] > 0),
            "3 better than a simple limit": bool(everything["ahead of"][everything["limit used"]][1] > 0 and apart["ahead of"][apart["limit used"]][1] > 0),
            "4 stricter than EXP-078 without losing much": bool(new["wrong"] < last["wrong"] and new["found"] >= 0.8 * last["found"])}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    for k in ("--get", "--count", "--test", "--json"):
        p.add_argument(k, type=Path)
    a = p.parse_args(argv)
    if a.get:
        hubble.get(a.get)
        return
    if a.test and (a.json is None or a.json.exists()):
        p.error("--test needs --json with a new file: the test is run once")
    root = a.count or a.test
    if root is None:
        p.error("one of --get, --count, --test")
    s = status.gather(hubble.files(root))
    v, plain = hubble.read(root)
    t, there = (v.index - pd.Timestamp(0)).total_seconds().to_numpy(float), v.iloc[:, :plain].notna().any(axis=1).to_numpy()
    listed = jumps.noted(hubble.TROUBLES)
    found, neither = jumps.usable(listed, t, there), [(b, e) for _, b, e in jumps.noted(hubble.NEITHER)]
    guide = [f for f in found if hubble.GUIDE.search(f[0])]
    print({"from": str(v.index[0]), "judged from": str(v.index[START]), "to": str(v.index[-1]), "measured values": plain, "with spreads": v.shape[1], "whole-number signals": len(s.names),
           "samples": len(v), "with readings": int(there.sum()), "troubles": f"{len(found)} of {len(listed)}", "of them with guide stars": len(guide)}, flush=True)
    if a.count:
        return
    e = status.all_changes(s)
    np.savez_compressed(a.json.with_name(a.json.stem + "_changes.npz"), changes=e, names=np.array(s.names))
    appears, gone = status.status(e, s.names, round((t[0] - hubble.ZERO) / 900), there)
    del s
    q = self_learning.tables(v, plain, a.json.parent / "hubble_parts")
    base = q["strength"]
    np.savez_compressed(a.json.with_suffix(".npz"), t=t, there=there, appears=appears, missing=gone, values=base, today=q["today"], limits=q["limits"])

    def sent(high: np.ndarray, allowed: float) -> np.ndarray:
        return whole.messages(jumps.tuned(high, t, there, allowed)[0], t)

    def plainly(on: np.ndarray) -> np.ndarray:
        on[:START] = False
        return whole.messages(on, t)

    def parts(*allowed: float) -> np.ndarray:
        return status.joined(sent(x, k) for x, k in zip((base, appears, gone), allowed))

    others = parts(back.VALUES, back.APPEARS, back.GONE)
    when, w = back.weights(e, hubble.ZERO, listed, neither)
    memory, levels = strict(signs(e, when, w, t), t, there, others, listed, neither)
    loose = back.returning(e, hubble.ZERO, t, listed, neither)
    told = {"new": status.joined([others, memory]), "before": parts(*back.BEFORE)}
    told |= {f"before, {k} times as many allowed": parts(*(k * x for x in back.BEFORE)) for k in (1.25, 1.5, 2.0, 2.5, 3.0)}
    told |= {"last": status.joined([others, loose]), "memory": memory, "memory of EXP-078": loose, "without memory": others}
    told |= {"appears": sent(appears, back.APPEARS), "missing": sent(gone, back.GONE), "values": sent(base, 1.0)}
    told |= {"today": plainly(q["today"])} | {f"limit at {k}": plainly(q["limits"][:, i]) for i, k in enumerate(whole.LEVELS)}
    everything = status.judge(told, t, there, found, neither, "before")
    apart = status.judge(told, t, there, [f for f in found if f not in guide], neither + [(b, c) for _, b, c in guide], "before")
    out = {"all": everything, "without guide stars": apart, "levels": levels.tolist(), "marks": marks(everything, apart)}
    a.json.write_text(json.dumps(out, indent=1))
    for x in (everything, apart):
        for k, r in x["rules"].items():
            print(f"{k:36s}", {n: z for n, z in r.items() if n != "wrong ones"})
        print({k: x[k] for k in ("troubles", "months", "limit used", "ahead of")})
    print(out["marks"])


if __name__ == "__main__":
    main()
