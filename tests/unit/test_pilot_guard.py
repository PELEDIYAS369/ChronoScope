"""The listener tells the team when live mode itself is down: once, not for an update, and again when it runs."""

import threading

import pandas as pd
import pytest

from src.chronoscope.pilot import alarms as al
from src.chronoscope.pilot import guard as g
from src.chronoscope.pilot import health
from src.chronoscope.pilot import notices, notify
from src.chronoscope.pilot.store import Store
from tests.unit.test_pilot_notices import Clock, _config, _sent
from tests.unit.test_pilot_notify import Posted


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    for m in (g, health, notices):
        monkeypatch.setattr(m, "now", c)
    return c


@pytest.fixture
def posted(monkeypatch):
    import requests

    p = Posted()
    monkeypatch.setattr(requests, "Session", lambda: p)
    return p


class Disk:
    total, free = 100e9, 50e9


@pytest.fixture(autouse=True)
def disk(monkeypatch):
    d = Disk()
    monkeypatch.setattr(g.shutil, "disk_usage", lambda path: d)
    return d


@pytest.fixture
def setup(tmp_path, clock, posted):
    _config(tmp_path, "[answers, problems]")
    st = Store(tmp_path / "sat", create=True)
    st.meta["name"] = "Sat"
    beat = health.Heartbeat(st, 60, print)
    beat.start()
    beat.end(new=1)
    return st, beat, g.Guard(st, tmp_path / "map.yaml", print)


def _minutes(clock, guard, n, each=lambda: None):
    for _ in range(n):
        clock.on(minutes=1)
        each()
        guard.look()


def _round(beat):
    beat.start()
    beat.end(new=0)


def test_a_dead_watch_is_told_once_a_day_and_when_it_runs_again(clock, posted, setup):
    st, beat, guard = setup
    _minutes(clock, guard, 10, lambda: _round(beat))
    assert posted.calls == []
    _minutes(clock, guard, 4)  # late from the fifth minute on, but it may be starting again
    assert posted.calls == []
    _minutes(clock, guard, 60)
    m, = _sent(posted)
    assert m["status"] == "problem" and m["satellite"] == "Sat" and "Live mode is down" in m["summary"] and "no round for" in m["summary"]
    again = g.Guard(st, guard.path, print)  # the listener was restarted
    _minutes(clock, again, 60)
    assert len(posted.calls) == 1
    clock.on(days=1)
    _minutes(clock, again, 3)
    assert [x["status"] for x in _sent(posted)] == ["problem", "problem"]
    _minutes(clock, again, 5, lambda: _round(beat))
    assert [x["status"] for x in _sent(posted)] == ["problem", "problem", "solved"]
    assert _sent(posted)[-1]["anomaly_start"] == m["anomaly_start"]


def test_a_stop_for_an_update_is_quiet_and_a_forgotten_one_is_not(clock, posted, setup):
    _, beat, guard = setup
    beat.stop()
    _minutes(clock, guard, 55)
    assert posted.calls == []
    _minutes(clock, guard, 15)
    m, = _sent(posted)
    assert "not started again" in m["summary"]


def test_a_stop_after_the_message_is_not_running_again(clock, posted, setup):
    _, beat, guard = setup
    _minutes(clock, guard, 10)
    beat.stop()
    _minutes(clock, guard, 30)
    assert [x["status"] for x in _sent(posted)] == ["problem"]


def test_a_watch_that_crashes_in_every_round_is_told(clock, posted, setup):
    st, _, guard = setup
    _minutes(clock, guard, 58, lambda: health.Heartbeat(st, 60, print).start())  # restarted each minute, never finishes
    assert posted.calls == []
    _minutes(clock, guard, 8, lambda: health.Heartbeat(st, 60, print).start())
    m, = _sent(posted)
    assert "has not finished a round" in m["summary"]


def test_after_a_reboot_the_old_note_is_no_alarm(clock, posted, setup):
    st, beat, guard = setup
    clock.on(days=2)
    late = g.Guard(st, guard.path, print)
    late.look()
    _minutes(clock, late, 5, lambda: _round(beat))
    assert posted.calls == []


def test_a_message_that_cannot_be_sent_waits_apart_from_the_watchs_queue(clock, posted, setup, monkeypatch):
    st, _, guard = setup
    monkeypatch.setattr(notify, "_age", lambda job: pd.Timedelta(0))  # it uses the real clock
    posted.status = 500
    _minutes(clock, guard, 10)
    assert (st.root / g.QUEUE).exists() and not (st.root / notify.QUEUE).exists()
    n, posted.status = len(posted.calls), 200
    _minutes(clock, guard, 3)
    assert len(posted.calls) == n + 1


def test_a_store_that_no_watch_has_used_is_quiet(tmp_path, clock, posted):
    _config(tmp_path)
    guard = g.Guard(Store(tmp_path / "new", create=True), tmp_path / "map.yaml", print)
    _minutes(clock, guard, 90)
    assert posted.calls == []


def test_the_mapping_file_may_change_or_break(tmp_path, clock, posted, setup):
    st, _, guard = setup
    said = []
    guard.log = said.append
    guard.look()
    guard.path.write_text("name: [", encoding="utf-8")
    _minutes(clock, guard, 10)
    assert sum("last good one" in x for x in said) == 1 and len(posted.calls) == 1
    _config(tmp_path, "[answers]")
    guard.look()
    assert "Nobody is told" in said[-1]
    missing = g.Guard(st, tmp_path / "none.yaml", said.append)
    missing.look()
    assert "nobody is told" in said[-1]


@pytest.mark.parametrize("content", ["{", "[]", '{"watch": 3}', '{"watch": {"since": "x", "told": "y"}}'])
def test_a_damaged_note_does_not_silence_it(clock, posted, setup, content):
    st, _, guard = setup
    (st.root / g.FILE).write_text(content)
    _minutes(clock, guard, 10)
    assert len(posted.calls) == 1


def test_it_keeps_looking_after_an_error_and_ends_with_the_listener(setup, monkeypatch):
    _, _, guard = setup
    monkeypatch.setattr(g, "EVERY", 0.01)
    said, looks, stop = [], [], threading.Event()
    guard.log = said.append

    def look():
        looks.append(1)
        if len(looks) == 5:
            stop.set()
        raise OSError("disk")

    guard.look = look
    guard.run(stop)
    assert len(looks) == 5 and len(said) == 1


def test_listen_starts_it_with_a_mapping_file(setup, monkeypatch):
    import uvicorn

    st, _, guard = setup
    started = threading.Event()
    monkeypatch.setenv(al.TOKEN_ENV, "0123456789abcdef")
    monkeypatch.setattr(g.Guard, "run", lambda self, stop: started.set())

    class Server:
        started = True

        def __init__(self, config):
            pass

        def run(self):
            assert started.wait(5)

    monkeypatch.setattr(uvicorn, "Server", Server)
    al.listen(st, "127.0.0.1", 1, config_file=guard.path)


def _healthy(clock, guard, beat, n):
    _minutes(clock, guard, n, lambda: _round(beat))


def test_a_nearly_full_disk(clock, posted, setup, disk):
    _, beat, guard = setup
    disk.free = 4.9e9
    _healthy(clock, guard, beat, 5)
    m, = _sent(posted)
    assert m["status"] == "problem" and "4.9 GB of 100 GB" in m["summary"]
    disk.free = 5.1e9  # just above the mark is not over yet
    _healthy(clock, guard, beat, 5)
    assert len(posted.calls) == 1
    disk.free = 30e9
    _healthy(clock, guard, beat, 5)
    assert [x["status"] for x in _sent(posted)] == ["problem", "solved"]


def test_a_large_disk_is_not_nearly_full_at_five_percent(clock, posted, setup, disk):
    _, beat, guard = setup
    disk.total, disk.free = 10e12, 100e9
    _healthy(clock, guard, beat, 3)
    assert posted.calls == []


def test_a_full_disk_is_still_told_and_only_once(clock, posted, setup, disk, monkeypatch):
    _, beat, guard = setup
    disk.free = 0

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(g, "write_json", full)
    monkeypatch.setattr(notify, "write_json", full)
    _healthy(clock, guard, beat, 5)
    m, = _sent(posted)
    assert "nearly full" in m["summary"]


def test_what_waits_is_not_sent_again_and_again_on_a_full_disk(clock, posted, setup, monkeypatch):
    st, _, guard = setup
    guard.look()
    notify.enqueue(st, guard.cfg.notify, notify.test_answer("Sat"))

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(notify, "write_json", full)
    for _ in range(3):
        with pytest.raises(OSError):
            notify.deliver(st, guard.cfg.notify)
    assert posted.calls == []


def test_backups_that_stopped_working(tmp_path, clock, posted, setup):
    st, beat, _ = setup
    folder = tmp_path / "backups"
    folder.mkdir()
    guard = g.Guard(st, tmp_path / "map.yaml", print, folder)

    def made(name="sat"):
        (folder / f"{name}-{clock():%Y%m%dT%H%M%S%f}Z.zip").touch()

    made()
    clock.on(hours=49)
    _healthy(clock, guard, beat, 3)
    assert posted.calls == []
    clock.on(hours=2)
    made("other")  # of another satellite
    _healthy(clock, guard, beat, 3)
    m, = _sent(posted)
    assert m["status"] == "problem" and "the newest is 2 d 3 h old" in m["summary"]
    made()
    _healthy(clock, guard, beat, 3)
    assert [x["status"] for x in _sent(posted)] == ["problem", "solved"]


@pytest.mark.parametrize("exists", [True, False])
def test_backups_that_never_worked(tmp_path, clock, posted, setup, exists):
    st, beat, _ = setup
    folder = tmp_path / "backups"
    if exists:
        folder.mkdir()
    guard = g.Guard(st, tmp_path / "map.yaml", print, folder)
    _healthy(clock, guard, beat, 3)
    assert posted.calls == []  # a new setup has none until the first night
    clock.on(hours=51)
    _healthy(clock, guard, beat, 3)
    m, = _sent(posted)
    assert ("there is none" if exists else "cannot be read") in m["summary"]


def test_the_name_of_a_real_backup_is_understood(tmp_path, clock, posted, setup, monkeypatch, disk):
    from src.chronoscope.pilot import backup as b

    st, _, _ = setup
    st.save()
    disk.free = 50_000_000_000
    monkeypatch.setattr(b, "now", clock)
    b.backup(st.root, tmp_path / "backups")
    guard = g.Guard(st, tmp_path / "map.yaml", print, tmp_path / "backups")
    assert guard._backup(clock()).over


def _tls(**valid):
    return type("Tls", (), {"cert": "page.pem", "valid": tuple(int(t.timestamp()) for t in valid.values())})()


def test_a_certificate_that_expires(clock, posted, setup):
    st, beat, _ = setup
    day = pd.Timedelta(days=1)
    tls = _tls(start=clock() - 350 * day, end=clock() + 15 * day)
    guard = g.Guard(st, setup[2].path, print, tls=tls)
    _healthy(clock, guard, beat, 3)
    assert posted.calls == []
    clock.on(days=2)
    _healthy(clock, guard, beat, 3)
    m, = _sent(posted)
    assert "expires on 2026-04-15" in m["summary"] and "page.pem" in m["summary"]
    tls.valid = _tls(start=clock(), end=clock() + 365 * day).valid
    _healthy(clock, guard, beat, 3)
    assert [x["status"] for x in _sent(posted)] == ["problem", "solved"]


def test_a_certificate_made_for_a_week_is_not_always_expiring(clock, posted, setup):
    st, beat, _ = setup
    day = pd.Timedelta(days=1)
    guard = g.Guard(st, setup[2].path, print, tls=_tls(start=clock(), end=clock() + 7 * day))
    _healthy(clock, guard, beat, 3)
    assert posted.calls == []
