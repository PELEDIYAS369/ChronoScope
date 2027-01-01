"""Research code of EXP-078: the live alert of EXP-077, which also remembers which status signals changed during the troubles a team has noted. Not
used by the product.

A change of a status signal is one state of one signal that appears, or that is missing, as in EXP-077. From a week after the end of a noted trouble
the changes seen within it count as signs of trouble. When such a change comes back, its weight is

    k / (k + n + 1)     k: noted troubles in which it was seen; n: earlier days with it outside any trouble

and a weight of at least SURE, one half, sends a message by itself: the change was seen in more noted troubles than on other days. A sign that is often
there without a trouble stays quiet. The other parts are those of EXP-077 with less allowance, most of it for the
status signals.

    python -m src.chronoscope.spacecraft.returning_flags --get ROOT          INTEGRAL's housekeeping, shortened (about an hour and a half)
    python -m src.chronoscope.spacecraft.returning_flags --count ROOT        signals and troubles of the test, nothing scored
    python -m src.chronoscope.spacecraft.returning_flags --test ROOT --json F    the test, once
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import integral, self_learning
from src.chronoscope.spacecraft import jump_alerts as jumps
from src.chronoscope.spacecraft import space_alerts as whole
from src.chronoscope.spacecraft import status_alerts as status

DAY, START = jumps.DAY, jumps.START
SURE, LATER = 0.5, 7 * 86400.0  # the weight that is enough; a team's note is known a week after the end of the trouble
VALUES, APPEARS, GONE = 0.3, 0.3, 0.1  # messages a month that the parts without a memory may send
BEFORE = (status.VALUES, status.APPEARS, status.GONE)  # the best alert so far (EXP-077)


def weights(e: np.ndarray, zero: float, found: list[tuple[str, float, float]], neither: list[tuple[float, float]]) -> tuple[np.ndarray, np.ndarray]:
    """(time, weight) of every change in ``e``, the rows of status_alerts.all_changes. Each uses earlier changes and the notes known by then."""
    t = zero + 900.0 * e[:, 0]
    trouble, apart = np.full(len(e), -1), np.zeros(len(e), bool)
    for i, (_, a, b) in enumerate(found):
        trouble[(t >= a - 3600) & (t <= min(b, a + 86400) + 6 * 3600)] = i
    for a, b in [(a, b) for _, a, b in found] + neither:
        apart |= (t >= a - 3600) & (t <= b + 6 * 3600)
    known = np.array([b + LATER for _, _, b in found])
    out = np.zeros(len(e))
    order = np.lexsort((e[:, 0], e[:, 2], e[:, 1], e[:, 4]))
    first = np.flatnonzero((np.diff(e[order][:, [1, 2, 4]], axis=0, prepend=np.nan) != 0).any(1)) if len(e) else np.zeros(0, int)
    for lo, hi in zip(first, np.r_[first[1:], len(order)]):
        g = order[lo:hi]  # one change, all its times
        in_trouble, day = trouble[g], e[g, 0] // DAY
        if (in_trouble < 0).all():
            continue
        for i in range(1, len(g)):
            k = sum(known[q] <= t[g[i]] for q in set(in_trouble[:i][in_trouble[:i] >= 0].tolist()))
            if k:
                out[g[i]] = k / (k + len(set(day[:i][~apart[g[:i]]].tolist())) + 1)
    return t, out


def returning(e: np.ndarray, zero: float, t: np.ndarray, found: list[tuple[str, float, float]], neither: list[tuple[float, float]]) -> np.ndarray:
    """Messages about changes that came back, with a calm day between them."""
    when, w = weights(e, zero, found, neither)
    i = np.round((when[w >= SURE] - t[0]) / 900).astype(int)
    on = np.zeros(len(t))
    on[i[(i >= START) & (i < len(t))]] = 1
    return whole.messages(jumps.begins(on, 0.5), t)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    for k in ("--get", "--count", "--test", "--json"):
        p.add_argument(k, type=Path)
    a = p.parse_args(argv)
    if a.get:
        integral.get(a.get)
        return
    if a.test and (a.json is None or a.json.exists()):
        p.error("--test needs --json with a new file: the test is run once")
    root = a.count or a.test
    if root is None:
        p.error("one of --get, --count, --test")
    s = status.gather(integral.files(root))
    v, plain = integral.read(root)
    t, there = (v.index - pd.Timestamp(0)).total_seconds().to_numpy(float), v.iloc[:, :plain].notna().any(axis=1).to_numpy()
    listed = jumps.noted(integral.TROUBLES)
    found, neither = jumps.usable(listed, t, there), [(b, e) for _, b, e in jumps.noted(integral.NEITHER)]
    print({"from": str(v.index[0]), "judged from": str(v.index[START]), "to": str(v.index[-1]), "measured values": plain, "with spreads": v.shape[1], "whole-number signals": len(s.names),
           "samples": len(v), "with readings": int(there.sum()), "troubles": f"{len(found)} of {len(listed)}", "of them monitor resets": sum(bool(integral.MONITOR.search(n)) for n, _, _ in found)}, flush=True)
    if a.count:
        return
    e = status.all_changes(s)
    np.savez_compressed(a.json.with_name(a.json.stem + "_changes.npz"), changes=e, names=np.array(s.names))
    appears, gone = status.status(e, s.names, round((t[0] - integral.ZERO) / 900), there)
    del s
    q = self_learning.tables(v, plain, a.json.parent / "integral_parts")
    base = q["strength"]
    np.savez_compressed(a.json.with_suffix(".npz"), t=t, there=there, appears=appears, missing=gone, values=base, today=q["today"], limits=q["limits"])

    def sent(high: np.ndarray, allowed: float) -> np.ndarray:
        return whole.messages(jumps.tuned(high, t, there, allowed)[0], t)

    def plainly(on: np.ndarray) -> np.ndarray:
        on[:START] = False
        return whole.messages(on, t)

    def parts(*allowed: float) -> np.ndarray:
        return status.joined(sent(x, k) for x, k in zip((base, appears, gone), allowed))

    back = returning(e, integral.ZERO, t, listed, neither)  # also troubles of the first weeks are remembered
    told = {"new": status.joined([parts(VALUES, APPEARS, GONE), back]), "before": parts(*BEFORE)}
    told |= {f"before, {k} times as many allowed": parts(*(k * x for x in BEFORE)) for k in (1.25, 1.5, 2.0, 2.5, 3.0)}
    told |= {"returning": back, "new without memory": parts(VALUES, APPEARS, GONE), "appears": sent(appears, APPEARS), "missing": sent(gone, GONE), "values": sent(base, 1.0)}
    told |= {"today": plainly(q["today"])} | {f"limit at {k}": plainly(q["limits"][:, i]) for i, k in enumerate(whole.LEVELS)}
    out = status.judge(told, t, there, found, neither, "before")
    other = [f for f in found if not integral.MONITOR.search(f[0])]
    out["without monitor resets"] = status.judge(told, t, there, other, neither + [(b, c) for n, b, c in found if integral.MONITOR.search(n)], "before")
    a.json.write_text(json.dumps(out, indent=1))
    for x in (out, out["without monitor resets"]):
        for k, r in x["rules"].items():
            print(f"{k:36s}", {n: q for n, q in r.items() if n != "wrong ones"})
        print({k: x[k] for k in ("troubles", "months", "limit used", "ahead of", "questions")})


if __name__ == "__main__":
    main()
