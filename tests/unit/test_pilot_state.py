"""Live mode's own files: a cut-off line, a half-written file or a second writer must not stop the reports."""

import json
import os
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.chronoscope.cli import main
from src.chronoscope.pilot import alarms as al
from src.chronoscope.pilot import notify as nt
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot import state
from src.chronoscope.pilot.state import append_line, read_json, read_lines
from src.chronoscope.pilot.store import Store
from tests.unit.test_pilot_alarms import SRC, _yalarm
from tests.unit.test_pilot_cli import AT, _csv
from tests.unit.test_pilot_notify import AUTH, TOKEN, Posted, _answer
from tests.unit.test_pilot_sources import Resp, Session


@pytest.fixture
def sat(tmp_path):
    _csv(tmp_path / "t.csv")
    (tmp_path / "sat.yaml").write_text("name: DemoSat\nsource: {type: csv, path: t.csv, time_column: time}\n")
    return tmp_path


def test_a_store_waits_for_files_that_windows_refuses_for_a_moment(tmp_path, monkeypatch):
    st = Store(tmp_path / "s", create=True)
    batch = {"a": pd.Series([1.0, 2.0], index=pd.date_range("2026-01-01", periods=2, freq="1min"))}
    refused = {}

    def busy(real):  # each file is refused twice, whether it is replaced or read
        def do(*args, **kw):
            key = (real.__name__, str(args[-1] if real is os_replace else args[0]))
            refused[key] = refused.get(key, 0) + 1
            if refused[key] <= 2:
                raise PermissionError(13, "Access is denied")
            return real(*args, **kw)
        return do

    os_replace = os.replace
    monkeypatch.setattr(os, "replace", busy(os.replace))
    monkeypatch.setattr(Path, "read_text", busy(Path.read_text))
    assert st.append(batch) == 2
    assert len(Store(st.root).frame("a")) == 2
    assert {k[0] for k in refused} == {"replace", "read_text"}


def test_a_file_that_stays_refused_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "PATIENCE", 0.05)

    def never(*_):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(os, "replace", never)
    with pytest.raises(PermissionError):
        state.write_json(tmp_path / "x.json", {})


# -- the helpers -------------------------------------------------------------- #


def test_a_line_after_a_cut_off_write_stands_alone(tmp_path):
    p = tmp_path / "x.jsonl"
    p.write_text('{"a": 1}\n{"a": 2, "b"')  # the second write was cut off
    append_line(p, '{"a": 3}')
    append_line(p, '{"a": 4}')
    rows, bad = read_lines(p)
    assert [r["a"] for r in rows] == [1, 3, 4] and bad == [2]
    assert p.read_text().endswith('{"a": 3}\n{"a": 4}\n')


def test_read_lines_checks_each_row(tmp_path):
    p = tmp_path / "x.jsonl"
    p.write_text('{"n": "1"}\n\n[1, 2]\n{"n": "x"}\n{"m": 1}\n{"n": "4"}\n')
    rows, bad = read_lines(p, lambda r: int(r["n"]))
    assert rows == [1, 4] and bad == [3, 4, 5]
    assert read_lines(tmp_path / "none.jsonl") == ([], [])


def test_an_unreadable_json_file_is_moved_aside(tmp_path):
    log = []
    p = tmp_path / "q.json"
    for text in ('{"half": ', '{"a dict": "not a list"}'):
        p.write_text(text)
        assert read_json(p, [], log.append) == [] and not p.exists()
    assert len(list(tmp_path.glob("q.json.bad-*"))) >= 1 and "could not be read" in log[0]
    p.write_text("[1]")
    assert read_json(p, [], log.append) == [1] and len(log) == 2


# -- watch ---------------------------------------------------------------------- #


def test_marks_survive_a_cut_off_line(sat):
    st = Store(sat / "s", create=True)
    (st.root / "anomalies.jsonl").write_text('{"start": "2026-01-19 12:00:00", "end": "2026-01-1')
    w.mark(st, AT)
    bad = []
    assert w.marked(st, bad) == [(AT, AT + pd.Timedelta("30min"))] and bad == [1]


def test_watch_skips_an_unreadable_mark_says_so_once_and_reports_the_rest(sat):
    cfg, st, log = load_config(sat / "sat.yaml"), Store(sat / "s", create=True), []
    (st.root / "anomalies.jsonl").write_text('garbage\n{"start": "not a time", "end": "x"}\n')
    w.mark(st, AT)
    w.watch(cfg, st, sat / "out", cycles=3, sleep=lambda s: None, log=log.append)
    told = [x for x in log if "cannot be read and is skipped" in x]
    assert len(told) == 1 and "line 1, 2 " in told[0]
    assert sum("report written" in x for x in log) == 1
    assert (sat / "out" / "anomaly_20260120T120000.html").exists()


def test_a_half_written_reports_file_does_not_stop_the_watch(sat):
    cfg, st, log = load_config(sat / "sat.yaml"), Store(sat / "s", create=True), []
    w.mark(st, AT)
    w.watch(cfg, st, sat / "out", cycles=1, log=log.append)
    (st.root / "reports.json").write_text('{"2026-01-20 12:00:00": {"window": [')
    w.watch(cfg, st, sat / "out", cycles=1, log=log.append)
    assert any("reports.json could not be read" in x for x in log)
    assert not any("unexpected problem" in x or "will retry" in x for x in log)
    assert len(list(st.root.glob("reports.json.bad-*"))) == 1  # kept for a person to look at


# -- notify --------------------------------------------------------------------- #


TARGETS = [{"type": "webhook", "url": "https://a.example.org/h", "name": "ops"},
           {"type": "webhook", "url": "https://b.example.org/h", "name": "flaky"}]


def _flaky(monkeypatch, error):
    """The 'flaky' target raises ``error``; 'ops' works."""
    real = nt.SENDERS["webhook"]

    def send(t, a, session):
        if t["name"] == "flaky":
            raise error
        real(t, a, session)

    monkeypatch.setitem(nt.SENDERS, "webhook", send)


def test_an_unexpected_sending_error_waits_alone_and_nothing_is_sent_twice(tmp_path, monkeypatch):
    st, log, s = Store(tmp_path / "s", create=True), [], Posted()
    _flaky(monkeypatch, ValueError("port is not a number"))
    nt.enqueue(st, TARGETS, _answer(sent_at=f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z"))
    assert nt.deliver(st, TARGETS, s, log.append) == 1
    assert nt.deliver(st, TARGETS, s, log.append) == 0
    assert len(s.calls) == 1  # 'ops' got it once, not once per round
    q = json.loads((st.root / "notify_queue.json").read_text())
    assert [j["target"] for j in q] == [1] and q[0]["tries"] == 2
    assert sum("flaky failed, will retry: ValueError: port is not a number" in x for x in log) == 2


def test_an_old_failing_message_is_given_up(tmp_path, monkeypatch):
    st, log = Store(tmp_path / "s", create=True), []
    _flaky(monkeypatch, RuntimeError("boom"))
    nt.enqueue(st, TARGETS[1:], _answer(sent_at="2026-01-01T00:00:00Z"))
    assert nt.deliver(st, TARGETS[1:], Posted(), log.append) == 0
    assert "gave up on flaky after 1 tries: RuntimeError: boom" in log[0]
    assert json.loads((st.root / "notify_queue.json").read_text()) == []
    assert json.loads((st.root / "notify.log").read_text().splitlines()[-1])["failed"] == "flaky"


def test_an_interrupted_round_keeps_what_was_delivered(tmp_path, monkeypatch):
    st, s = Store(tmp_path / "s", create=True), Posted()
    _flaky(monkeypatch, KeyboardInterrupt())
    nt.enqueue(st, TARGETS, _answer(sent_at=f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z"))
    with pytest.raises(KeyboardInterrupt):
        nt.deliver(st, TARGETS, s, lambda *_: None)
    q = json.loads((st.root / "notify_queue.json").read_text())
    assert len(s.calls) == 1 and [j["target"] for j in q] == [1]


def test_a_broken_queue_is_moved_aside_and_queued_messages_still_go(tmp_path):
    st, log, s = Store(tmp_path / "s", create=True), [], Posted()
    (st.root / "notify_queue.json").write_text('[{"target": 0, "ty')
    nt.enqueue(st, TARGETS[:1], _answer(sent_at=f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z"), log.append)
    assert "notify_queue.json could not be read" in log[0]
    assert nt.deliver(st, TARGETS[:1], s, log.append) == 1
    (st.root / "notify_queue.json").write_text('[{"target": 0}, "x"]')
    assert nt.deliver(st, TARGETS[:1], s, log.append) == 0 and len(s.calls) == 1
    assert log.count("notify: dropped a queued message that cannot be read") == 2


# -- the listener and Yamcs polling ------------------------------------------- #


def test_answers_skip_a_cut_off_line(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "now", lambda: pd.Timestamp("2026-03-01 12:00"))
    st = Store(tmp_path / "s", create=True)
    (st.root / "answers.jsonl").write_text(json.dumps(_answer()) + '\n{"satellite": "DemoSat", "anoma')
    c = TestClient(al.build_app(st, TOKEN))
    r = c.get("/answers", headers=AUTH)
    assert r.status_code == 200 and len(r.json()["answers"]) == 1
    assert len(c.get("/answers", params={"format": "table"}, headers=AUTH).json()) == 1


def test_an_unreadable_poll_time_does_not_stop_yamcs_alarms(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "now", lambda: pd.Timestamp("2026-03-01 12:00"))
    st, log = Store(tmp_path / "s", create=True), []
    (st.root / "alarms_polled.txt").write_text("2026-03-0")
    s = Session(Resp({"alarms": [_yalarm("2026-03-01T11:30:00Z")]}))
    al.poll_yamcs(SRC, st, s, log.append)
    assert "cannot be read" in log[0] and len(w.marked(st)) == 1
    assert s.calls[0][2]["params"]["start"].startswith("2026-03-01T11:00")
    assert (st.root / "alarms_polled.txt").read_text() == "2026-03-01 12:00:00"


# -- one writer per store ------------------------------------------------------ #


def test_one_writer_per_store(tmp_path):
    st = Store(tmp_path / "s", create=True)
    st.save()
    with st.writer():
        with pytest.raises(PilotError, match="another 'pilot watch' or 'pilot ingest' is writing"):
            with Store(tmp_path / "s").writer():
                pass
        assert Store(tmp_path / "s").channels == []  # reading needs no lock
    with Store(tmp_path / "s").writer():  # released when the first writer is done
        pass


def test_ingest_stops_while_a_watch_writes_the_store(sat, capsys):
    args = ["pilot", "ingest", "--config", str(sat / "sat.yaml"), "--store", str(sat / "s")]
    assert main(args) == 0
    with Store(sat / "s").writer():
        assert main(args) == 1
    assert "is writing" in capsys.readouterr().err
    assert main(args) == 0


def test_a_power_cut_finds_what_was_written_on_the_disk(tmp_path, monkeypatch):
    """New chunks reach the disk before the meta.json that lists them, and that one before what it replaced is deleted."""
    st = Store(tmp_path / "s", create=True)
    t = pd.date_range("2026-01-01", periods=4, freq="1min")
    st.append({"a": pd.Series([1.0, 2.0], index=t[:2]), "b": pd.Series([1.0, 2.0], index=t[:2])})
    st.append({"a": pd.Series([3.0], index=t[2:3])})
    did, fsync, replace, unlink = [], os.fsync, os.replace, Path.unlink
    names = {}  # inode -> name

    def sync(fd):
        did.append(("disk", os.fstat(fd).st_ino))
        fsync(fd)

    def rename(a, b):
        names[os.stat(a).st_ino] = Path(b).relative_to(st.root).as_posix()
        did.append(("name", Path(b).relative_to(st.root).as_posix()))
        replace(a, b)

    def delete(self, **kw):
        did.append(("gone", self.relative_to(st.root).as_posix()))
        unlink(self, **kw)

    monkeypatch.setattr(os, "fsync", sync)
    monkeypatch.setattr(os, "replace", rename)
    monkeypatch.setattr(Path, "unlink", delete)
    st.append({"a": pd.Series([4.0], index=t[3:]), "b": pd.Series([4.0], index=t[3:])})
    steps = [(k, names.get(v, "a folder") if k == "disk" else v) for k, v in did]
    listed = steps.index(("name", "meta.json"))
    for name in ("a", "b"):
        assert ("disk", st.meta["chunks"][name][-1]["file"]) in steps[:listed]
    assert ("disk", "meta.json") in steps[:listed]
    gone = [i for i, (k, _) in enumerate(steps) if k == "gone"]
    assert gone and min(gone) > listed
    did.clear()
    w.mark(st, "2026-01-01T00:00:00Z")
    assert [k for k, _ in did] == ["disk"]


def test_a_damaged_store_says_so_and_what_to_do(sat, capsys):
    s = sat / "s"
    assert main(["pilot", "ingest", "--store", str(s), "--config", str(sat / "sat.yaml")]) == 0
    good = (s / "meta.json").read_bytes()
    (s / "meta.json").write_bytes(b"\0" * len(good))  # what a power cut can leave on some disks
    assert main(["pilot", "check", "--store", str(s)]) == 1
    said = capsys.readouterr().err
    assert "meta.json is damaged" in said and "pilot restore" in said
    (s / "meta.json").write_bytes(good)
    st = Store(s)
    chunk = s / st.meta["chunks"][st.channels[0]][0]["file"]
    for left in (b"", b"\0" * 5000):
        chunk.write_bytes(left)
        with pytest.raises(PilotError, match="damaged.*pilot restore"):
            st.frame(st.channels[0])


def test_a_report_that_a_power_cut_left_empty_is_written_again(sat):
    s, cfg = sat / "s", load_config(sat / "sat.yaml")
    st = Store(s, create=True)
    w.cycle(cfg, st, s / "reports", log=lambda *_: None)
    w.mark(st, AT)
    w.cycle(cfg, st, s / "reports", log=lambda *_: None)
    page, = (s / "reports").glob("anomaly_*.html")
    good = page.read_bytes()
    for left in (b"", b"\0" * len(good)):
        page.write_bytes(left)
        w.cycle(cfg, st, s / "reports", log=lambda *_: None)
        assert page.read_bytes().rstrip().endswith(b"</html>")


def test_an_empty_report_whose_mark_is_gone_is_named_once(sat):
    s, cfg, said, state_ = sat / "s", load_config(sat / "sat.yaml"), [], {}
    (s / "reports").mkdir(parents=True)
    (s / "reports" / "anomaly_20260110T030000.html").write_bytes(b"")
    (s / "reports" / "anomaly_mine.html").write_bytes(b"")
    for _ in range(2):
        w.cycle(cfg, Store(s, create=True), s / "reports", log=said.append, state=state_)
    assert [x for x in said if "marks are gone" in x and x.endswith(": 2026-01-10T03:00:00Z")] and sum("marks are gone" in x for x in said) == 1
