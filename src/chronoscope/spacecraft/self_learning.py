"""Research code of EXP-076: the live alert of EXP-075, which now learns from a team's own marks. Not used by the product.

After every message the team marks it as right or wrong, and it adds the troubles that were missed. Every week, from marks at least a week old:
  the level     is the lowest that would have sent at most 0.9 WRONG messages a month in the past year. Without marks, right messages count too;
  the weights   say which channels, moving far in which direction, came with troubles and which came with everyday work. They are made anew every
                four weeks: a logistic regression around the unlearned alert, which it stays equal to as long as nothing was marked;
  the version   with weights is used only while it has found more of the marked troubles than the one without, each at its own level on the
                whole past. Every version is kept.
Nothing uses a reading or a mark from later than the week it is used in.

    python -m src.chronoscope.spacecraft.self_learning --get ROOT                NICER's housekeeping, shortened (hours)
    python -m src.chronoscope.spacecraft.self_learning --count ROOT              channels and troubles of the test, nothing scored
    python -m src.chronoscope.spacecraft.self_learning --test ROOT --json F      the test, once
"""

from __future__ import annotations

import argparse
import gc
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.ndimage import maximum_filter1d
from scipy.optimize import minimize

from src.chronoscope.spacecraft import jump_alerts as jumps
from src.chronoscope.spacecraft import nicer
from src.chronoscope.spacecraft import space_alerts as whole
from src.chronoscope.spacecraft import weighted_signs as signs

DAY, START, WEEK, MONTH, YEAR = signs.DAY, signs.START, jumps.WEEK, jumps.MONTH, jumps.YEAR
HOUR = 4  # samples
DELAY = 7  # days until a message or a missed trouble is marked
A_MONTH, FEWEST_DAYS, FIRST_LEVEL = 0.9, 60, 1.5  # a little below the one a month that is allowed, since next year is never quite like the last
LEVELS = np.r_[np.arange(0.3, 4.01, 0.1), np.arange(4.25, 8.1, 0.25)]
FAR, WEAK, WEAK_PART = 0.6, 2.0, 5.0  # what counts as a sign of a channel: 4 standard deviations (as a logarithm), a weighted sum of 2
STEADY, HOLD, WEEKS, LOW = 1.0, 4.0, 4, 0.3


# --------------------------------------------------------------------------- #
# The unlearned alert, and what every channel did, hour by hour; in steps on disk, since all channels at once do not fit into memory
# --------------------------------------------------------------------------- #


def hourly(x: np.ndarray) -> np.ndarray:
    n = len(x) // HOUR * HOUR
    return np.maximum.reduceat(x[:n], np.arange(0, n, HOUR), axis=0)


def new_distance(far: np.ndarray) -> np.ndarray:
    """The distance where it is half as far again as anything in the three days before, else 0."""
    out = np.zeros(far.shape, np.float32)
    for c in range(far.shape[1]):
        x = np.nan_to_num(far[:, c], posinf=1e9).astype(np.float32)
        before = np.r_[0, maximum_filter1d(x, whole.QUIET, origin=(whole.QUIET - 1) // 2, mode="constant")[:-1]]
        out[:, c] = np.where(x > jumps.NEWER * before, x, 0)
    return out


def tables(v: pd.DataFrame, plain: int, keep: Path, workers: int = 3) -> dict[str, np.ndarray]:
    """strength: the alert of EXP-075, every sample. up, down, weak: every channel, every hour. today, limits: when the alerts compared with
    begin, each channel for itself."""
    keep.mkdir(parents=True, exist_ok=True)
    x = v.to_numpy(np.float32)
    n, c = x.shape
    there = np.isfinite(x[:, :plain]).any(1)
    order = np.array(sorted(range(c), key=lambda k: str(v.columns[k])))
    top, weak = np.full(n, -np.inf, np.float32), np.zeros((n // HOUR, c), np.float32)
    for i, part in enumerate(np.array_split(order, max(1, round(c / whole.CHUNK)))):
        path = keep / f"weak{i}.npy"
        if not path.exists():
            y = signs.total(x[:, part], workers).astype(np.float32)
            y[:START] = -np.inf
            np.save(keep / "part.npy", y)
            (keep / "part.npy").rename(path)
        y = np.load(path)
        top, weak[:, part] = np.maximum(top, y.max(1)), hourly(np.clip(y, 0, 10))
        del y
        gc.collect()
    up, down = np.zeros((n // HOUR, c), np.float32), np.zeros((n // HOUR, c), np.float32)
    six, limits = np.zeros((n, jumps.FURTHEST), np.float32), np.zeros((n, len(whole.LEVELS)), bool)
    for a in range(0, c, 40):
        y = x[:, a:a + 40].astype(float)
        d = signs.distance(y).astype(np.float32)
        d[:START] = 0
        ok = np.isfinite(y)
        above = np.nan_to_num(y) >= np.cumsum(np.where(ok, y, 0), 0) / np.maximum(np.cumsum(ok, 0), 1)
        new = new_distance(d)
        up[:, a:a + 40], down[:, a:a + 40] = (np.log10(np.maximum(hourly(np.where(q, new, 0)), 1)) for q in (above, ~above))
        k = max(0, min(new.shape[1], plain - a))
        if k:
            last = maximum_filter1d(new[:, :k], HOUR, axis=0, origin=(HOUR - 1) // 2, mode="constant")
            six = -np.sort(-np.c_[six, last], 1)[:, :jumps.FURTHEST]
            limits |= np.stack([whole.quiet(d[:, :k], q) for q in whole.LEVELS], 1)
    today = np.zeros(n, bool)
    with ProcessPoolExecutor(workers) as pool:
        for a in range(0, plain, 60):
            for on in pool.map(signs._today, (x[:, k].astype(float) for k in range(a, min(plain, a + 60)))):
                on[:START] = False
                today |= whole.quiet(on[:, None], 1)
    parts = (jumps.rarity(np.log10(np.maximum(six, 1)).mean(1), there), whole.together(x), jumps.rarity(top, there))
    return {"there": there, "strength": np.sqrt(sum(p.astype(np.float32) ** 2 for p in parts)), "up": up, "down": down, "weak": weak, "today": today, "limits": limits}


# --------------------------------------------------------------------------- #
# Learning
# --------------------------------------------------------------------------- #


def signature(s: dict[str, np.ndarray]) -> sparse.csr_matrix:
    """What stood out in every hour: a row of length 1 at most, so that an hour in which everything moves does not count more for that."""
    x = sparse.hstack([sparse.csr_matrix(np.where(s[k] >= FAR, s[k], 0)) for k in ("up", "down")]
                      + [sparse.csr_matrix(np.where(s["weak"] >= WEAK, s["weak"] / WEAK_PART, 0))]).tocsr()
    size = np.sqrt(np.asarray(x.multiply(x).sum(1)).ravel())
    return (sparse.diags(1 / np.maximum(size, 1)) @ x).tocsr()


def fitted(x: sparse.csr_matrix, base: np.ndarray, y: np.ndarray, begin: np.ndarray) -> np.ndarray:
    """[constant, weights]: chance of a trouble = logistic(base + constant + weights * signature), weights held near 0."""

    def loss(q: np.ndarray) -> tuple[float, np.ndarray]:
        z = base + q[0] + x @ q[1:]
        e = 1 / (1 + np.exp(-np.clip(z, -40, 40))) - y
        return float((np.logaddexp(0, z) - y * z).sum() + STEADY / 2 * (q[1:] @ q[1:])), np.r_[e.sum(), x.T @ e + STEADY * q[1:]]

    return minimize(loss, begin, jac=True, method="L-BFGS-B", options={"maxiter": 60}).x


def learned(s: dict[str, np.ndarray], t: np.ndarray, found: list[tuple[str, float, float]], neither: list[tuple[float, float]]) -> tuple[np.ndarray, list[dict]]:
    """(strength with what was learned until then, every version of the weights)."""
    x, base = signature(s), hourly(s["strength"])
    n, th, first = len(base), t[::HOUR][:len(base)], START // HOUR
    free = np.zeros(n, bool)  # neither everyday work nor a trouble
    for a, b in [(a, b) for _, a, b in found] + neither:
        free[(th >= a - 3600) & (th <= b + 6 * 3600)] = True
    at = [np.flatnonzero((th >= a - 3600) & (th <= min(b, a + 86400) + 6 * 3600)) for _, a, b in found]
    known = [b + DELAY * 86400 for _, _, b in found]
    out, q, versions = base.astype(float), np.r_[-6.0, np.zeros(x.shape[1])], []
    for h in range(first, n, WEEKS * 7 * 24):
        marked = [i for i, k in enumerate(known) if k <= th[h] and len(at[i]) and at[i][0] >= first]
        if marked:
            now, end = base + x @ q[1:] / HOLD, max(first, h - DELAY * 24)
            right = np.array([at[i][np.argmax(now[at[i]])] for i in marked])  # the hour of each trouble that showed most
            other = np.flatnonzero(~free[first:end] & (base[first:end] >= LOW)) + first
            rows = np.r_[right, other]
            q = fitted(x[rows], HOLD * base[rows], np.r_[np.ones(len(right)), np.zeros(len(other))], q)
            versions.append({"from": float(th[h]), "troubles": len(right), "weights": q[1:].astype(np.float32)})
        out[h:h + WEEKS * 7 * 24] = base[h:h + WEEKS * 7 * 24] + x[h:h + WEEKS * 7 * 24] @ q[1:] / HOLD
    more = np.repeat(out - base, HOUR)
    return s["strength"] + np.r_[more, np.zeros(len(t) - len(more))], versions


def alerts(strengths: list[np.ndarray], t: np.ndarray, there: np.ndarray, found: list[tuple[str, float, float]], neither: list[tuple[float, float]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(when there is a message, which version was used in every week, at which level). A later version replaces an earlier one only if it found more."""
    books = []
    for x in strengths:
        on = [jumps.begins(x, level) for level in LEVELS]
        for o in on:
            o[:START] = False
        told = [whole.messages(o, t) for o in on]
        judged = [whole.compare(m, found, neither) for m in told]
        books.append((on, [m[bad] for m, (_, bad) in zip(told, judged)], np.array([np.isfinite(h) for h, _ in judged])))
    days, known = np.cumsum(there) / DAY, np.array([b + DELAY * 86400 for _, _, b in found])
    out, used, levels, now = np.zeros(len(t), bool), [], [], 0

    def lowest(wrong: list[np.ndarray], a: int, b: int) -> int | None:
        span = days[b] - days[a]
        if span < FEWEST_DAYS:
            return None
        k = len(LEVELS) - 1
        while k and np.searchsorted(wrong[k - 1], t[b]) - np.searchsorted(wrong[k - 1], t[a]) <= A_MONTH * span / MONTH:
            k -= 1
        return k

    for a in range(START, len(t), WEEK):
        end = max(START, a - DELAY * DAY)
        best = [lowest(wrong, START, end) for _, wrong, _ in books]
        record = [-1 if k is None else int(hit[k][known <= t[a]].sum()) for k, (_, _, hit) in zip(best, books)]
        if max(record) > record[now]:
            now = int(np.argmax(record))
        k = lowest(books[now][1], max(START, end - YEAR * DAY), end)
        k = int(np.argmin(np.abs(LEVELS - FIRST_LEVEL))) if k is None else k
        used.append(now)
        levels.append(LEVELS[k])
        out[a:a + WEEK] = books[now][0][k][a:a + WEEK]
    return out, np.array(used), np.array(levels)


# --------------------------------------------------------------------------- #
# The test
# --------------------------------------------------------------------------- #


def judge(s: dict[str, np.ndarray], t: np.ndarray, found: list[tuple[str, float, float]], neither: list[tuple[float, float]]) -> tuple[dict, list[dict]]:
    there = s["there"]
    months = there[START:].sum() / DAY / MONTH
    better, versions = learned(s, t, found, neither)
    new, used, levels = alerts([s["strength"], better], t, there, found, neither)
    fixed = {f"unlearned at {q:.2f}": jumps.begins(s["strength"], q) for q in LEVELS}
    limit = {f"limit at {q}": s["limits"][:, i].copy() for i, q in enumerate(whole.LEVELS)}
    on = {"learning": new, "unlearned": jumps.tuned(s["strength"], t, there)[0], "only the level learned": alerts([s["strength"]], t, there, found, neither)[0],
          "today": s["today"].copy()} | fixed | limit
    rules, hit, late, span = {}, {}, {}, t[-1] - t[START]
    for k, o in on.items():
        o[:START] = False
        told = whole.messages(o, t)
        hours, bad = whole.compare(told, found, neither)
        late[k], hit[k], got = hours, np.isfinite(hours).astype(float), hours[np.isfinite(hours)]
        moved = [np.isfinite(whole.compare(np.sort(t[START] + (told - t[START] + d) % span), found, neither)[0]).mean() for d in np.random.default_rng(whole.SEED).uniform(30 * 86400, span - 30 * 86400, 50)]
        rules[k] = {"found": int(hit[k].sum()), "share": round(float(hit[k].mean()), 3), "wrong": int(bad.sum()), "wrong a month": round(float(bad.sum() / months), 3), "messages": len(told),
                    "within an hour": int((got <= 1).sum()), "median hours": round(float(np.median(got)), 1) if len(got) else None, "by chance": round(float(np.mean(moved)), 3),
                    "wrong ones": [str(pd.Timestamp(q, unit="s"))[:16] for q in told[bad]]}

    def best(names: dict) -> str:  # chosen on the test itself: most found without more wrong messages than the learning alert, which favours these
        return max((k for k in names if rules[k]["wrong"] <= rules["learning"]["wrong"]), key=lambda k: (rules[k]["found"], -rules[k]["wrong"]), default=list(names)[-1])

    draw = np.random.default_rng(whole.SEED).integers(0, len(found), (whole.DRAWS, len(found)))

    def lead(other: str) -> list[float]:
        d = hit["learning"] - hit[other]
        return [round(float(q), 3) for q in (d.mean(), *np.quantile(d[draw].mean(1), [0.025, 0.975]))]

    same, simple = best(fixed), best(limit)
    ahead = {k: lead(k) for k in ("unlearned", "only the level learned", "today", same, simple)}
    order = np.argsort([a for _, a, _ in found])
    out = {"troubles": len(found), "months": round(float(months), 1), "unlearned with as many wrong messages": same, "limit used": simple,
           "share of weeks with weights": round(float(np.mean(used)), 2), "levels": [round(float(q), 2) for q in np.quantile(levels, [0, 0.5, 1])], "rules": {k: r for k, r in rules.items() if k not in on or k not in fixed | limit or k in (same, simple)},
           "ahead of": ahead, "found in the first and second half": {k: [int(hit[k][h].sum()) for h in np.array_split(order, 2)] for k in ("learning", "unlearned")},
           "each": {f"{pd.Timestamp(a, unit='s'):%Y-%m-%d %H:%M} {n}": {k: None if np.isnan(late[k][i]) else round(float(late[k][i]), 1) for k in ("learning", "unlearned", "today", simple)} for i, (n, a, _) in enumerate(found)},
           "questions": {"1 usable": bool(rules["learning"]["share"] >= 0.4 and rules["learning"]["wrong a month"] <= 1.0),
                         "2 better than the same alert without learning": bool(ahead["unlearned"][1] > 0 and rules["learning"]["wrong a month"] <= 1.0),
                         "3 better than a simple limit": bool(ahead[simple][1] > 0)}}
    return out, versions


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    for k in ("--get", "--count", "--test", "--json"):
        p.add_argument(k, type=Path)
    a = p.parse_args(argv)
    if a.get:
        nicer.get(a.get)
        return
    if a.test and (a.json is None or a.json.exists()):
        p.error("--test needs --json with a new file: the test is run once")
    root = a.count or a.test
    if root is None:
        p.error("one of --get, --count, --test")
    v, plain = nicer.read(root)
    t, there = (v.index - pd.Timestamp(0)).total_seconds().to_numpy(float), v.iloc[:, :plain].notna().any(axis=1).to_numpy()
    listed = jumps.noted(nicer.TROUBLES)
    found, neither = jumps.usable(listed, t, there), [(b, e) for _, b, e in jumps.noted(nicer.NEITHER)]
    print({"from": str(v.index[0]), "judged from": str(v.index[START]), "to": str(v.index[-1]), "channels": plain, "with spreads": v.shape[1], "samples": len(v), "with readings": int(there.sum()),
           "troubles": f"{len(found)} of {len(listed)}"}, flush=True)
    if a.count:
        return
    s = tables(v, plain, a.json.parent / "nicer_parts")
    np.savez(a.json.with_suffix(".npz"), t=t, **s)
    out, versions = judge(s, t, found, neither)
    a.json.write_text(json.dumps(out, indent=1))
    np.savez_compressed(a.json.with_name(a.json.stem + "_versions.npz"), when=np.array([q["from"] for q in versions]), troubles=np.array([q["troubles"] for q in versions]), weights=np.array([q["weights"] for q in versions]), columns=np.array([str(q) for q in v.columns]))
    for k, r in out["rules"].items():
        print(f"{k:24s}", {n: q for n, q in r.items() if n != "wrong ones"})
    print(json.dumps({k: q for k, q in out.items() if k != "rules"}, indent=1))


if __name__ == "__main__":
    main()
