"""
EXP-024: the operator pipeline on REAL spacecraft telemetry (ESA Anomalies Dataset, Missions 1 and 2).

Unlike EXP-012/013, which called the research code directly, every event here goes through what an operator
would run: the telemetry is written out as files, `pilot ingest` builds a store, `pilot rank` ranks it with a
fixed amount of history (--days), and for the first --loop events `pilot mark` + `pilot watch` writes the
report and sends the answer to a signed webhook (the alarm-to-answer loop).

    python scripts/real_esa_pilot.py --mission ESA-Mission1 --split 2007-01-01 --days 60 --json m1.json
    python scripts/real_esa_pilot.py --download ESA-Mission1 --to data/      (Zenodo 12528696, md5-checked)

Run by .github/workflows/real-data.yml (GitHub's runners can reach Zenodo). The ESA files are pickles: only
files whose md5 matches ESA's published value are loaded (see docs/CHECK_IT_YOURSELF.md).
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.chronoscope.pilot.cli import main as pilot  # noqa: E402
from src.chronoscope.pilot.config import load_config  # noqa: E402
from src.chronoscope.pilot.ranking import rank  # noqa: E402
from src.chronoscope.pilot.store import Store  # noqa: E402
from src.chronoscope.spacecraft.esa_adb import ESAMission  # noqa: E402
from src.chronoscope.spacecraft.root_channel import chance_hit  # noqa: E402

RECORD = "https://zenodo.org/api/records/12528696"
MD5 = {"ESA-Mission1.zip": "80750189d171f5f398fb3d96c49df12b", "ESA-Mission2.zip": "0b7505b7f0731ca037ee889ca2a520ce"}
AFTER = pd.Timedelta(days=1)


def download(name: str, to: Path) -> Path:
    """One mission zip from ESA's Zenodo record, checked against the published md5, then unzipped."""
    to.mkdir(parents=True, exist_ok=True)
    files = requests.get(RECORD, timeout=60).json()["files"]
    f = next(x for x in files if x["key"] == f"{name}.zip")
    print(f"{f['key']}: {f['size'] / 1e9:.2f} GB", flush=True)
    path = to / f["key"]
    md5 = hashlib.md5()
    with requests.get(f["links"]["self"], stream=True, timeout=600) as r, open(path, "wb") as fh:
        r.raise_for_status()
        for chunk in r.iter_content(1 << 22):
            fh.write(chunk)
            md5.update(chunk)
    if md5.hexdigest() != MD5[f["key"]]:
        raise SystemExit(f"{f['key']}: md5 {md5.hexdigest()} is not ESA's {MD5[f['key']]}; refusing to unpickle")
    print("md5 matches ESA's published value", flush=True)
    with zipfile.ZipFile(path) as z:
        z.extractall(to)
    path.unlink()
    root = next(p.parent for p in to.rglob("labels.csv") if name in str(p))
    return root


def export(mission: ESAMission, events, targets, days: float, work: Path) -> None:
    """Each event's history as long-layout Parquet files, one per channel: what a team would export."""
    for name in targets:
        s = mission.read_channel(name).dropna()
        s = s[~s.index.duplicated(keep="last")]
        for ev in events:
            x = s.loc[ev.start - pd.Timedelta(days=days):ev.end + AFTER]
            if len(x):
                d = work / ev.event_id / "data"
                d.mkdir(parents=True, exist_ok=True)
                pd.DataFrame({"time": x.index, "channel": name, "value": x.to_numpy()}).to_parquet(d / f"{name}.parquet")
        print(f"exported {name}", flush=True)


def mapping(folder: Path, name: str, notify: str = "") -> Path:
    text = (f"name: {name}\nsource: {{type: parquet, path: data, layout: long, time_column: time, "
            f"channel_column: channel, value_column: value}}\n") + notify
    (folder / "sat.yaml").write_text(text, encoding="utf-8")
    return folder / "sat.yaml"


class Receiver:
    """A local webhook receiver standing in for the team's chat or console."""

    def __init__(self, port: int = 8799):
        got = self.got = []

        class Hook(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((json.loads(self.rfile.read(int(self.headers["Content-Length"]))), dict(self.headers)))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass
        self.srv = http.server.HTTPServer(("127.0.0.1", port), Hook)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def run(root: Path, split: pd.Timestamp, days: float, loop: int, limit: int | None, batch: int = 15) -> dict:
    mission = ESAMission(root)
    targets = sorted(mission.target_channels())
    events = [e for e in mission.events(("Anomaly",)) if e.start >= split and set(e.channels) & set(targets)]
    events = events[:limit] if limit else events
    print(f"{root.name}: {len(targets)} target channels, {len(events)} test-half anomalies", flush=True)
    work = Path(tempfile.mkdtemp())
    t = time.time()
    rows = []
    receiver = Receiver() if loop else None
    os.environ["HOOK_SECRET"] = "real-data-check-secret"
    for i, ev in enumerate(events):
        if i % batch == 0:  # export a batch at a time, so the disk never holds every event's history at once
            export(mission, events[i:i + batch], targets, days, work)
        folder = work / ev.event_id
        labelled = sorted(set(ev.channels) & set(targets))
        row = {"event": ev.event_id, "start": str(ev.start), "end": str(ev.end), "labelled": labelled}
        end = min(ev.end, ev.start + pd.Timedelta(hours=24))
        try:
            if not (folder / "data").exists():
                raise RuntimeError("no target-channel data around this event")
            loop_this = receiver is not None and i < loop
            notify = ("notify:\n  - {type: webhook, url: 'http://127.0.0.1:8799/answer', secret_env: HOOK_SECRET}\n"
                      if loop_this else "")
            cfg = mapping(folder, f"{root.name} {ev.event_id}", notify)
            s0 = time.time()
            assert pilot(["ingest", "--config", str(cfg), "--store", str(folder / "s")]) == 0
            store = Store(folder / "s")
            r = rank(store, ev.start, end, baseline_days=days)
            row["seconds"] = round(time.time() - s0, 1)
            top = [x.channel for x in r.ranked]
            row.update(channels=len(top), top3=top[:3], hit=bool(set(top[:3]) & set(labelled)),
                       best_label_rank=min(top.index(c) + 1 for c in labelled if c in top) if set(labelled) & set(top)
                       else None, flagged=sum(x.flagged for x in r.ranked), warnings=r.warnings,
                       chance=chance_hit(len(set(labelled) & set(top)), len(top)))
            if loop_this:
                n = len(receiver.got)
                assert pilot(["mark", "--store", str(folder / "s"), "--time", str(ev.start), "--end", str(end)]) == 0
                s1 = time.time()
                w = load_config(cfg)
                from src.chronoscope.pilot.watch import cycle
                cycle(w, store, folder / "reports", baseline_days=days, log=lambda *a: None)
                deadline = time.time() + 60
                while len(receiver.got) == n and time.time() < deadline:
                    time.sleep(0.5)
                answer, headers = receiver.got[n]
                row["loop"] = {"seconds": round(time.time() - s1, 1), "answer_top3": [x["channel"] for x in answer["top"][:3]],
                               "signed": headers.get("X-ChronoScope-Signature", "").startswith("sha256="),
                               "report": answer["report"].rsplit("/", 1)[-1]}
        except Exception as e:  # one event's failure is a result, not the end of the run
            row["error"] = f"{type(e).__name__}: {e}"
        rows.append(row)
        print(json.dumps(row), flush=True)
        shutil.rmtree(folder, ignore_errors=True)
    ok = [r for r in rows if "hit" in r]
    out = {"mission": root.name, "split": str(split), "history_days": days, "events": len(rows), "ranked": len(ok),
           "top3_hits": sum(r["hit"] for r in ok), "expected_by_chance": round(sum(r["chance"] for r in ok), 1),
           "minutes": round((time.time() - t) / 60, 1), "rows": rows}
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}), flush=True)
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--download")
    p.add_argument("--to", type=Path, default=Path("data"))
    p.add_argument("--mission", type=Path)
    p.add_argument("--split", default="2007-01-01")
    p.add_argument("--days", type=float, default=60)
    p.add_argument("--loop", type=int, default=3, help="Run the full mark -> watch -> webhook loop on this many events.")
    p.add_argument("--limit", type=int)
    p.add_argument("--json", type=Path)
    a = p.parse_args()
    if a.download:
        print(download(a.download, a.to))
        return
    res = run(a.mission, pd.Timestamp(a.split), a.days, a.loop, a.limit)
    if a.json:
        a.json.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
