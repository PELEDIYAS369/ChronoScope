"""
Does live mode still say what is wrong when the data are bad? (DEC-071)

Each case is a small satellite whose live mode runs for some simulated hours. Something goes wrong with its data first (a
wrong date, a huge number, late or repeated lines, a sensor that goes away). Then come one move outside a channel's past
range, one value outside the team's own limits, a marked anomaly, and at last no data at all. Whatever the bad data, live mode must

    range    alert on the channel that left its past range
    limit    alert on the channel outside the team's limits
    report   write the report of the marked time, with the right channel first, and not before its data are in
    quiet    tell the team that no data arrive any more
    status   say so in ``pilot status --max-data-age`` as well
    calm     raise no alert on the other channels, or before the trouble starts
    rounds   finish every round

    python scripts/live_stress_check.py [CASE ...]
"""

from __future__ import annotations

import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.chronoscope.pilot import health, notices, notify, sources, watch  # noqa: E402
from src.chronoscope.pilot.config import load_config  # noqa: E402
from src.chronoscope.pilot.store import Store  # noqa: E402

LIVE = pd.Timestamp("2026-03-08 00:00")  # history before, live rounds after
DAYS, STEP, ROUNDS = 7, pd.Timedelta(minutes=5), 24
FAULT, LIMIT = LIVE + pd.Timedelta(minutes=62), LIVE + pd.Timedelta(minutes=102)
NAMES = ["volt", "temp", "cur", "press", "flow", "mode", "count"]
CHECKS = ["range", "limit", "report", "quiet", "status", "calm", "rounds"]


def telemetry() -> pd.DataFrame:
    t = pd.date_range(LIVE - pd.Timedelta(days=DAYS), LIVE + ROUNDS * STEP, freq="1min", inclusive="left")
    rng, n = np.random.default_rng(4), len(t)
    day = 2 * np.pi * np.arange(n) / 1440
    df = pd.DataFrame({"volt": 7.5 + 0.3 * np.sin(day * 15) + rng.normal(0, 0.02, n), "temp": 20 + 5 * np.sin(day * 15 + 1) + rng.normal(0, 0.2, n),
                       "cur": 1 + 0.2 * np.sin(day * 15 + 2) + rng.normal(0, 0.02, n), "press": 100 + rng.normal(0, 1, n), "flow": 3 + rng.normal(0, 0.1, n),
                       "mode": np.where(np.arange(n) % 90 < 60, "SUN", "DARK"), "count": np.arange(n)}, index=t).round(4)
    df.loc[(t >= FAULT) & (t < FAULT + pd.Timedelta(minutes=20)), "temp"] += 25
    df.loc[(t >= LIMIT) & (t < LIMIT + pd.Timedelta(minutes=10)), "volt"] = 9.6
    return df.astype(object)


def lines(df: pd.DataFrame) -> list[str]:
    return [",".join([f"{t:%Y-%m-%dT%H:%M:%S}", *("" if pd.isna(x) else str(x) for x in r)]) for t, r in zip(df.index, df.to_numpy())]


def row(t: str, values: str = "7.5,20,1,100,3,SUN,5") -> str:
    return f"{t},{values}"


# Each case changes the lines that round k (0, 1, ...) brings. The trouble comes in round 12, so the bad data come before or with it.


def extra(line: str, at=(3,)):
    return lambda k, x, df: x + [line] if k in at else x


def cell(name: str, value, at=range(2, 4), one=True):
    """``value`` in column ``name`` in the rounds ``at``: in one line of each, or in all."""
    def f(k, x, df):
        if k in at:
            df = df.copy()
            df.iloc[slice(2, 3) if one else slice(None), df.columns.get_loc(name)] = value
            return lines(df)
        return x
    return f


def every(f):
    return lambda k, x, df: f(x)


def late(k, x, df, held=[]):  # noqa: B006 - one list per process, emptied when used
    if k == 0:
        held.clear()
    if k in (4, 5, 6):
        held.extend(x)
        return []
    if k == 7:
        back, held[:] = list(held), []
        return x + back
    return x


def two_clocks(k, x, df):
    """A satellite that starts anew each hour and counts from 2000 until its clock is set."""
    return ([row(f"2000-01-01T00:0{i}:0{k % 10}") for i in range(3)] if k % 12 == 0 else []) + x


CASES = {
    "nothing wrong": every(lambda x: x),
    "one line dated 2099": extra(row("2099-01-01T00:00:00")),
    "one line dated in three months": extra(row("2026-06-08T00:00:00")),
    "one line dated 1970, before": extra(row("1970-01-01T00:00:05")),
    "a line dated 1970 every round": lambda k, x, df: [row(f"1970-01-01T00:00:{k:02d}")] + x,
    "a line dated 2099 every round": lambda k, x, df: x + [row(f"2099-01-01T00:00:{k:02d}")],
    "clock starts at 2000 each hour": two_clocks,
    "one channel 5.5 h ahead": lambda k, x, df: [",".join([l.split(",")[0], *l.split(",")[1:5], "", *l.split(",")[6:]]) for l in x]
    + [f"{t + pd.Timedelta(hours=5.5):%Y-%m-%dT%H:%M:%S},,,,,{v},," for t, v in df["flow"].items()],
    "unreadable time": extra("2026-13-45T99:00:00,7.5,20,1,100,3,SUN,5"),
    "huge number, same channel": cell("temp", 1e300),
    "1e30, same channel": cell("temp", 1e30),
    "-9999, same channel": cell("temp", -9999),
    "too large for a number": cell("temp", "1e999"),
    "huge number, other channel": cell("press", 1e38),
    "one odd number, same channel": cell("temp", 1.2e9, at=(3,)),
    "NaN and inf": cell("press", "inf", one=False),
    "words in a number channel": cell("temp", "ERR", one=False),
    "words in the channel with limits": lambda k, x, df: cell("volt", "ERR", range(0, 18), False)(k, x, df) + (
        [f"{t + pd.Timedelta(seconds=s):%Y-%m-%dT%H:%M:%S},ERR,,,,,," for t in df.index for s in range(5, 60, 5)] if k < 18 else []),
    "one word in the channel with limits": cell("volt", "ERR", range(0, 24)),
    "every line twice": every(lambda x: [l for l in x for _ in range(2)]),
    "the last hour again": lambda k, x, df: x if k != 9 else lines(FRAME.loc[df.index[0] - pd.Timedelta(hours=1):df.index[-1]]),
    "lines in reverse order": every(lambda x: x[::-1]),
    "lines 20 minutes late": late,
    "a line with too many cells": extra(row("2026-03-08T00:17:30") + ",1,2,3"),
    "a line with too few cells": extra("2026-03-08T00:17:30,7.5"),
    "an open quote": extra('2026-03-08T00:17:30,"7.5,20,1,100,3,SUN,5'),
    "bytes that are no text": extra("2026-03-08T00:17:30,7.5,20,1,100,3,S\udcff\udcfeN,5"),
    "zero bytes": extra("\0" * 64),
    "header again": extra(",".join(["t", *NAMES])),
    "an empty round": lambda k, x, df: [] if k in (5, 6) else x,
    "a sensor goes away": cell("press", np.nan, range(3, 99), False),
    "a new sensor from round 10": lambda k, x, df: x if k < 10 else [",".join(["t", *NAMES, "extra"])] + [f"{l},{i}" for i, l in enumerate(x)],
    "times written another way from round 10": lambda k, x, df: x if k < 10 else [f"{l[8:10]}.{l[5:7]}.{l[:4]} {l[11:]}" for l in x],
    "all but one sensor go away": lambda k, x, df: x if k < 23 else [f"{l.split(',')[0]},,,,,,,{l.split(',')[-1]}" for l in x],
}
FRAME = telemetry()
GONE = {"a sensor goes away": "press"}  # case -> the channel that the team must be told about
MAY = {"huge number, other channel": "press", "an empty round": "count"}  # case -> a channel that may alert, since its data are odd


class Clock:
    def __init__(self):
        self.t = LIVE

    def __call__(self):
        return self.t


def run(name: str, unusual: bool = False, folder: bool = False) -> dict:
    """One case: check -> True/False, and what went wrong. ``folder``: each round brings a file of its own instead of new lines."""
    clock, sent, log = Clock(), [], []
    saved = [(m, m.now) for m in (watch, notices, health, sources, notify) if hasattr(m, "now")]
    for m, _ in saved:
        m.now = clock
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "in").mkdir()
            (root / "map.yaml").write_text(
                f"name: Sat\nsource: {{type: csv, path: 'in/*.csv', time_column: t}}\nexpect_data: 30min\n"
                f"channels: {{limits: {{volt: [6, 9]}}, unusual: {str(unusual).lower()}}}\n"
                "notify: [{type: webhook, url: 'https://ops.example.org/h', send: [answers, limits, unvalidated, problems]}]\n", encoding="utf-8")
            cfg = load_config(root / "map.yaml")
            head = ",".join(["t", *NAMES]) + "\n"
            first = root / "in" / "a.csv"
            first.write_text(head + "\n".join(lines(FRAME[FRAME.index < LIVE])) + "\n", encoding="utf-8")
            st = Store(root / "store", create=True)
            out = root / "store" / "reports"
            state, beat = {}, health.Heartbeat(st, 300, log.append)
            failed = []

            def deliver(store, targets, session=None, log=print, *a):
                import json as j
                q = store.root / "notify_queue.json"
                if q.exists():
                    sent.extend((clock.t, m["answer"]) for m in j.loads(q.read_text(encoding="utf-8")))
                    q.unlink()

            notify.deliver, notices.deliver, old = deliver, deliver, (notify.deliver, notices.deliver)
            try:
                def one_round():
                    beat.start()
                    new = problem = None
                    try:
                        new = watch.cycle(cfg, st, out, log=log.append, state=state)["new"]
                    except Exception as e:  # as watch() does
                        problem = f"{type(e).__name__}: {e}"
                        failed.append(problem)
                    beat.end(new=new, problem=problem)
                    notices.round_ended(cfg, st, new, problem, log=log.append)

                with st.writer():
                    one_round()
                    page = out / f"anomaly_{FAULT:%Y%m%dT%H%M%S}.html"
                    made = None
                    for k in range(ROUNDS):
                        a = LIVE + k * STEP
                        clock.t = a + STEP
                        df = FRAME[(FRAME.index >= a) & (FRAME.index < a + STEP)]
                        text = "".join(x + "\n" for x in CASES[name](k, lines(df), df)).encode("utf-8", "surrogateescape")
                        if folder and text:
                            (root / "in" / f"b{k:03d}.csv").write_bytes(text if text.startswith(b"t,") else head.encode() + text)
                        elif text:
                            with open(first, "ab") as f:
                                f.write(text)
                        if a <= FAULT < a + STEP:
                            watch.mark(st, FAULT, FAULT + pd.Timedelta(minutes=30))
                        one_round()
                        if made is None and page.exists():
                            made = clock.t
                    before_silence = len(sent)
                    for _ in range(12):
                        clock.t += STEP
                        one_round()
                    ok = health.status(st.root, pd.Timedelta("30min"), clock=clock)
            finally:
                notify.deliver, notices.deliver = old
            alerts = (st.root / "alerts.log").read_text(encoding="utf-8").splitlines() if (st.root / "alerts.log").exists() else []
            import json as j
            answers = [j.loads(x) for x in (st.root / "answers.jsonl").read_text(encoding="utf-8").splitlines()] if (st.root / "answers.jsonl").exists() else []
            full = [a for a in answers if a.get("status") != "early"]

            def on(c, a, b):
                return any(f" UTC {c}: " in x and a <= pd.Timestamp(x[len(watch.PREFIX) + 1:][:19]) < b for x in alerts)

            end = FAULT + pd.Timedelta(minutes=30)
            got = {
                "range": on("temp", FAULT, FAULT + pd.Timedelta(minutes=20)),
                "limit": on("volt", LIMIT, LIMIT + pd.Timedelta(minutes=10)),
                "report": bool(full) and full[-1]["top"][0]["channel"] == "temp" and made is not None and made >= end,
                "quiet": any(m["status"] == "problem" and "No new data" in m["summary"] for _, m in sent[before_silence:]),
                "status": not ok["ok"] and any("samples" in r for r in ok["reasons"]),
                "calm": not [x for x in alerts if not any(f" UTC {c}: " in x for c in ("temp", "volt", MAY.get(name)))],
                "rounds": not failed,
            }
            if name.endswith("from round 10") and not (folder and "sensor" in name):  # nobody can read these lines: then the team must be told that
                got = {"told": any(m["status"] == "problem" and "has failed" in m["summary"] for _, m in sent[:before_silence])}
            if (c := GONE.get(name)):
                got["gone"] = any(c in str(m["summary"]) and m["status"] == "problem" for _, m in sent)
            return {"name": name, "got": got, "failed": sorted(set(failed))[:2], "alerts": alerts, "log": log, "sent": sent, "made": made}
    finally:
        for m, f in saved:
            m.now = f


def _run(a):
    return run(*a)


def main(names: list[str], show: bool = False) -> int:
    jobs = [(n, u, f) for u, f in ((False, False), (False, True), (True, False)) for n in names or CASES]
    wrong = 0
    with ProcessPoolExecutor() as pool:
        for job, r in zip(jobs, pool.map(_run, jobs)):
            bad = [k for k, v in r["got"].items() if not v]
            wrong += bool(bad)
            print(f"{'fine ' if not bad else 'WRONG'} {'folder' if job[2] else 'one file'}{', unusual' if job[1] else ''}: {r['name']}"
                  + (f"  <- {', '.join(bad)}" if bad else "") + (f"  {r['failed'][0][:140]}" if r["failed"] else ""), flush=True)
            if show:
                print(*r["log"], *r["alerts"], *(f"{t} {m['status']} {m['summary']}" for t, m in r["sent"]), sep="\n   ")
    print(f"{len(jobs) - wrong} of {len(jobs)} fine")
    return 1 if wrong else 0


if __name__ == "__main__":
    show = "--show" in sys.argv
    sys.exit(main([a for a in sys.argv[1:] if a != "--show"], show))
