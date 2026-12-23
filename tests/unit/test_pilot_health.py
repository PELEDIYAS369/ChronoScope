"""'pilot watch' notes each round in watch.json; 'pilot status' and the listener's GET /health read it."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.chronoscope.cli import main
from src.chronoscope.pilot import alarms as al
from src.chronoscope.pilot import health as h
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store

ROOT = Path(__file__).resolve().parents[2]
T0 = pd.Timestamp("2026-02-01")
NOW = pd.Timestamp("2026-03-01 12:00")
TOKEN, READ = "0123456789abcdef", "fedcba9876543210"


@pytest.fixture
def sat(tmp_path):
    (tmp_path / "in").mkdir()
    idx = pd.date_range(T0, periods=200, freq="5min")
    pd.DataFrame({"a": np.arange(200.0)}, index=idx).to_csv(tmp_path / "in" / "0000.csv", index_label="time")
    (tmp_path / "sat.yaml").write_text("name: S\nsource: {type: csv, path: in, time_column: time}\n")
    return tmp_path


def _watch(sat, cycles=2):
    st, log = Store(sat / "s", create=True), []
    w.watch(load_config(sat / "sat.yaml"), st, sat / "out", interval=30, cycles=cycles, sleep=lambda s: None,
            log=log.append)
    return st, log


@pytest.fixture
def beat(tmp_path, monkeypatch):
    """A heartbeat on a store whose newest sample is T0, with a clock the test moves (clock["t"])."""
    clock = {"t": NOW}
    monkeypatch.setattr(h, "now", lambda: clock["t"])
    st = Store(tmp_path / "s", create=True)
    st.append({"a": pd.Series([1.0], index=[T0])})
    return h.Heartbeat(st, 60), clock, st


def _status(st, clock, after, **kw):
    return h.status(st.root, clock=lambda: clock["t"] + pd.Timedelta(after), **kw)


def test_each_round_is_noted_and_a_stop_too(sat):
    st, _ = _watch(sat)
    assert h.status(st.root)["software"] == h.software() and h.software() in h.describe(h.status(st.root))
    note = json.loads((st.root / h.STATUS_FILE).read_text(encoding="utf-8"))
    assert note["rounds"] == 2 and note["interval_seconds"] == 30 and not note["in_round"]
    assert note["newest_sample"] == "2026-02-01T16:35:00Z" and note["new_samples"] == 0  # the first round had 200
    assert note["problems_in_a_row"] == 0 and note["last_good_round"] == note["round_ended"]
    st_ = h.status(st.root)
    assert st_["state"] == "stopped" and not st_["ok"] and "stopped at" in st_["reasons"][0]


def test_running_then_late(beat):
    hb, clock, st = beat
    hb.start()
    clock["t"] += pd.Timedelta("2s")
    hb.end(new=5)
    s = _status(st, clock, "30s")
    assert s["ok"] and s["state"] == "running" and s["reasons"] == [] and s["round_seconds"] == 2
    assert _status(st, clock, "240s")["ok"]  # two intervals plus two minutes
    s = _status(st, clock, "241s")
    assert s["state"] == "late" and not s["ok"] and "is 'pilot watch' still running?" in s["reasons"][0]


def test_a_long_round_counts_as_late_after_an_hour(beat):
    hb, clock, st = beat
    hb.start()
    assert _status(st, clock, "59min")["state"] == "running"
    s = _status(st, clock, "61min")
    assert s["state"] == "late" and "one round has been running for 61 min" in s["reasons"][0]
    slow = h.Heartbeat(st, 3600)  # rounds every hour: three intervals allowed
    slow.start()
    assert _status(st, clock, "2h")["state"] == "running" and _status(st, clock, "181min")["state"] == "late"


def test_failed_rounds_then_a_good_one(beat):
    hb, clock, st = beat
    for msg in ("cannot reach the server", "cannot reach the server again"):
        hb.start()
        hb.end(problem=msg)
    s = _status(st, clock, "10s")
    assert s["state"] == "failing" and not s["ok"] and s["problems_in_a_row"] == 2
    assert s["reasons"] == ["the last 2 round(s) failed: cannot reach the server again"]
    hb.start()
    hb.end(new=0)
    s = _status(st, clock, "10s")
    assert s["ok"] and s["problems_in_a_row"] == 0 and s["last_problem"]["message"] == "cannot reach the server again"


def test_data_too_old(beat):
    hb, clock, st = beat
    clock["t"] = T0 + pd.Timedelta("4h")
    hb.start()
    hb.end(new=1)
    s = _status(st, clock, "0s", max_data_age=pd.Timedelta("3h"))
    assert not s["ok"] and s["state"] == "running"
    assert s["reasons"] == ["no new samples for 4 h 0 min: the newest is from 2026-02-01T00:00:00Z"]
    assert _status(st, clock, "0s", max_data_age=pd.Timedelta("5h"))["ok"]
    for bad in ("soon", "-3h", "0s"):
        with pytest.raises(PilotError, match="3h, 90min or 2d"):
            h.data_age(bad)
    assert h.data_age("90min") == pd.Timedelta(minutes=90) and h.data_age(None) is None


def test_no_note_or_a_broken_one(tmp_path):
    assert h.status(tmp_path)["state"] == "never"
    (tmp_path / h.STATUS_FILE).write_text("{cut off", encoding="utf-8")
    s = h.status(tmp_path)
    assert s["state"] == "unknown" and not s["ok"]
    assert (tmp_path / h.STATUS_FILE).exists()  # a reader leaves the watch's file alone


def test_a_failed_round_in_a_watch_is_noted(sat, monkeypatch):
    real, calls = w.cycle, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise PilotError("server down")
        return real(*a, **k)

    monkeypatch.setattr(w, "cycle", flaky)
    st, log = _watch(sat, cycles=1)
    note = json.loads((st.root / h.STATUS_FILE).read_text(encoding="utf-8"))
    assert note["problems_in_a_row"] == 1 and note["last_problem"]["message"] == "server down"
    assert note["last_good_round"] is None and "problem, will retry: server down" in log
    _watch(sat, cycles=1)  # a new watch starts its own note
    assert json.loads((st.root / h.STATUS_FILE).read_text(encoding="utf-8"))["problems_in_a_row"] == 0


def test_a_note_that_cannot_be_written_does_not_stop_the_watch(sat, monkeypatch):
    def full(*a, **k):
        raise OSError("No space left on device")

    monkeypatch.setattr(h, "write_json", full)
    st, log = _watch(sat, cycles=3)
    assert st.channels == ["a"]
    assert sum("cannot write watch.json" in x for x in log) == 1  # said once


def test_a_note_held_open_by_a_reader_is_written_on_a_second_try(beat, monkeypatch):
    hb, clock, st = beat
    real, tries, log = h.write_json, [], []

    def busy_once(*a, **k):  # what Windows does while 'pilot status' reads the file
        tries.append(1)
        if len(tries) == 1:
            raise PermissionError(13, "Access is denied")
        return real(*a, **k)

    monkeypatch.setattr(h, "write_json", busy_once)
    hb.log = log.append
    hb.start()
    assert len(tries) == 2 and log == [] and h.status(st.root)["in_round"]


def test_status_command(sat, monkeypatch, capsys):
    store = str(sat / "s")
    assert main(["pilot", "status", "--store", store]) == 1  # no store yet
    _watch(sat)
    capsys.readouterr()
    assert main(["pilot", "status", "--store", store]) == 1
    out = capsys.readouterr().out
    assert out.startswith("pilot watch: stopped (not OK).") and "Newest sample: 2026-02-01T16:35:00Z" in out
    hb = h.Heartbeat(Store(sat / "s"), 60)  # a watch that is running now
    hb.start()
    hb.end(new=3)
    assert main(["pilot", "status", "--store", store, "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["ok"] and got["state"] == "running" and got["new_samples"] == 3
    assert main(["pilot", "status", "--store", store, "--max-data-age", "3h"]) == 1  # its data are from February
    assert "no new samples for" in capsys.readouterr().out
    assert main(["pilot", "status", "--store", store, "--max-data-age", "soon"]) == 1
    assert "3h, 90min or 2d" in capsys.readouterr().err


def test_health_endpoint(beat):
    hb, clock, st = beat
    c = TestClient(al.build_app(st, TOKEN, read_token=READ))
    assert c.get("/health").status_code == 401
    r = c.get("/health", headers={"Authorization": f"Bearer {READ}"})
    assert r.status_code == 503 and r.json()["state"] == "never"
    hb.start()
    hb.end(new=1)
    r = c.get("/health", headers={"Authorization": f"Bearer {READ}"})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["checked"] == "2026-03-01T12:00:00Z"
    r = c.get("/health", params={"max_data_age": "3h"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 503 and "no new samples" in r.json()["reasons"][0]
    assert c.get("/health", params={"max_data_age": "x"}, headers={"Authorization": f"Bearer {READ}"}).status_code == 400
    hb.stop()
    assert c.get("/health", headers={"Authorization": f"Bearer {READ}"}).status_code == 503


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGTERM to send: it ends the process at once")
def test_a_stop_signal_ends_the_watch_as_ctrl_c_does(sat):
    cmd = [sys.executable, "-m", "src.chronoscope.cli", "pilot", "watch", "--store", str(sat / "s"), "--config",
           str(sat / "sat.yaml"), "--interval", "0.2"]
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    note = sat / "s" / h.STATUS_FILE
    deadline = time.time() + 60
    while time.time() < deadline and not (note.exists() and json.loads(note.read_text())["rounds"] >= 1):
        time.sleep(0.1)
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=60)
    assert p.returncode == 0 and "stopped" in out
    assert h.status(sat / "s")["state"] == "stopped"
