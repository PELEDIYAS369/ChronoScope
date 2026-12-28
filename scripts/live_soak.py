"""
``pilot watch`` as a team runs it, for hours: does it stay up, and do its memory and the time of a round stay level? (DEC-071)

    python scripts/live_soak.py --minutes 300

A program writes 100 channels, a sample a second each, to one growing CSV file. Every few minutes it adds a broken line, a wrong date
or lines a second time. At intervals it moves a channel out of its past range and marks that time. Halfway the watch is killed
and started again. In the last part nothing is written any more. At the end it is counted whether every fault was alerted, every marked
time got its report, the silence was told, and the store holds every sample that was written. One line a minute goes to the output.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CHANNELS, INTERVAL = 100, 5


def rss(pid: int) -> float:
    """The memory of a process in MB (Linux)."""
    try:
        text = Path(f"/proc/{pid}/status").read_text()
        return int(text.split("VmRSS:")[1].split()[0]) / 1024
    except (OSError, IndexError):
        return float("nan")


class Hook(http.server.BaseHTTPRequestHandler):
    got: list[dict] = []

    def do_POST(self):
        self.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=300)
    ap.add_argument("--clean", action="store_true", help="No bad lines.")
    a = ap.parse_args()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    work = Path(tempfile.mkdtemp())
    names = [f"c{i:03d}" for i in range(CHANNELS)]
    quiet = max(3.0, 0.05 * a.minutes)  # minutes without data at the end
    every = max(2.0, a.minutes / 20)  # minutes between two faults
    (work / "m.yaml").write_text(f"name: Soak\nsource: {{type: csv, path: live.csv, time_column: t}}\nexpect_data: 2min\nnotify:\n"
                                 f"  - {{type: webhook, url: 'http://127.0.0.1:{server.server_port}/', send: [answers, limits, unvalidated, problems]}}\n")
    rng = np.random.default_rng(1)

    def rows(t: pd.DatetimeIndex) -> pd.DataFrame:
        s = t.asi8[:, None] / 1e9
        k = np.arange(CHANNELS)
        return pd.DataFrame(np.round(10 + k + np.sin(s / 900 + k) + rng.normal(0, 0.05, (len(t), CHANNELS)), 3), index=t, columns=names)

    def text(df: pd.DataFrame) -> str:
        return df.to_csv(header=False, date_format="%Y-%m-%dT%H:%M:%S", lineterminator="\n")

    def clock() -> pd.Timestamp:
        return pd.Timestamp.now("UTC").tz_localize(None).floor("s")

    last = clock()
    past = rows(pd.date_range(last - pd.Timedelta(days=10), last, freq="30s"))
    past.rename_axis("t").to_csv(work / "live.csv", date_format="%Y-%m-%dT%H:%M:%S", lineterminator="\n")
    written = len(past)
    cli = [sys.executable, "-m", "src.chronoscope.cli", "pilot"]
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}

    def start():
        return subprocess.Popen([*cli, "watch", "--store", str(work / "s"), "--config", str(work / "m.yaml"), "--interval", str(INTERVAL)],
                                cwd=ROOT, env=env, stdout=open(work / "log.txt", "a"), stderr=subprocess.STDOUT)

    watch, begun, faults, bad, killed = start(), time.monotonic(), [], 0, False
    until, told, next_bad, next_fault, table = None, 0.0, 1.0, every / 2, []
    log = open(work / "live.csv", "a", encoding="utf-8", errors="surrogateescape")
    print("minute, memory MB, last round s, rounds, store MB, files, messages", flush=True)
    while (m := (time.monotonic() - begun) / 60) < a.minutes:
        time.sleep(1)
        if m < a.minutes - quiet:
            t = clock()
            if t > last:
                df = rows(pd.date_range(last + pd.Timedelta(seconds=1), t, freq="1s"))
                if m >= next_fault and m < a.minutes - quiet - 2:
                    next_fault += every
                    until = (names[(7 * len(faults)) % CHANNELS], t + pd.Timedelta(seconds=40), t)
                    faults.append(until)
                    subprocess.run([*cli, "mark", "--store", str(work / "s"), "--time", f"{t:%Y-%m-%dT%H:%M:%SZ}", "--end", f"{t + pd.Timedelta(seconds=60):%Y-%m-%dT%H:%M:%SZ}"],
                                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
                if until and until[2] <= df.index[-1] and df.index[0] <= until[1]:
                    df.loc[until[2]:until[1], until[0]] += 30
                out = text(df)
                written += len(df)
                if m >= next_bad and not a.clean:
                    next_bad += min(3.0, a.minutes / 20)
                    line, k = out.splitlines()[0], bad % 6
                    values = line.split(",", 1)[1]
                    out += [f"1970-01-01T00:{bad // 60 % 60:02d}:{bad % 60:02d},{values}\n", f"2099-01-01T00:{bad // 60 % 60:02d}:{bad % 60:02d},{values}\n", line + ",1,2\n", line[:60] + "\udcff\udcfe\n",
                            '"' + line + "\n", out][k]
                    bad += 1
                log.write(out)
                log.flush()
                last = t
        if not killed and m > a.minutes / 2:
            watch.kill()
            watch.wait()
            watch, killed = start(), True
        if m >= told:
            told += 1 if a.minutes < 30 else 2
            try:
                note = json.loads((work / "s" / "watch.json").read_text())
            except (OSError, ValueError):
                note = {}
            files = list((work / "s").rglob("*.parquet"))
            table.append((m, rss(watch.pid), note.get("round_seconds") or float("nan")))
            print(f"{m:.0f}, {table[-1][1]:.0f}, {table[-1][2]}, {note.get('rounds')}, {sum(f.stat().st_size for f in files if f.exists()) / 1e6:.0f}, {len(files)}, {len(Hook.got)}", flush=True)
        if watch.poll() is not None:
            print("THE WATCH ENDED", watch.returncode)
            break
    ended = watch.poll()
    watch.terminate()
    watch.wait(60)
    status = subprocess.run([*cli, "status", "--store", str(work / "s"), "--max-data-age", "2min"], cwd=ROOT, capture_output=True, text=True)
    sys.path.insert(0, str(ROOT))
    from src.chronoscope.pilot.store import Store

    st = Store(work / "s")
    first, kept = past.index[0], []
    for c in names:
        t = st.frame(c, first, last, ["timestamp"])["timestamp"]
        kept.append(len(t))
    lines = (work / "s" / "alerts.log").read_text().splitlines() if (work / "s" / "alerts.log").exists() else []
    alerted = sum(any(f" UTC {c}: " in x and x[len("UNVALIDATED ALERT "):][:19] >= str(t)[:19] and x[len("UNVALIDATED ALERT "):][:19] <= str(end)[:19] for x in lines) for c, end, t in faults)
    answers = [json.loads(x) for x in (work / "s" / "answers.jsonl").read_text().splitlines()] if (work / "s" / "answers.jsonl").exists() else []
    full = {x["anomaly_start"]: x["top"][0]["channel"] for x in answers if x["status"] != "early"}
    right = sum(full.get(f"{t:%Y-%m-%dT%H:%M:%SZ}") == c for c, _, t in faults)
    third = len(table) // 6
    early, late = (np.nanmedian(np.array(x), axis=0) for x in (table[third:2 * third + 1], table[-2 * third - 1:]))
    print(f"\nfaults alerted: {alerted} of {len(faults)}\nmarked times with a report: {len(full)}, the right channel first: {right} of {len(faults)}")
    print(f"silence told: {any('No new data' in m.get('summary', '') for m in Hook.got)}\nmessages: {len(Hook.got)}, of them problems: {sorted({m['summary'][:110] for m in Hook.got if m['status'] == 'problem'})}")
    print(f"samples per channel: {min(kept)} to {max(kept)} of {written} written\nbad lines: {bad}\nstill running at the end: {ended is None}")
    print(f"memory early and late: {early[1]:.0f} and {late[1]:.0f} MB; a round: {early[2]:.2f} and {late[2]:.2f} s\nstatus afterwards: {status.stdout.strip()[:300]}")
    problems = [x for x in (work / "log.txt").read_text(errors="replace").splitlines() if "problem" in x or "cannot" in x or "Traceback" in x]
    print(f"lines about problems in the log: {len(problems)}", *problems[:8], sep="\n  ")
    good = alerted == len(faults) and right == len(faults) and min(kept) == max(kept) == written and ended is None
    print("fine" if good else "NOT FINE")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
