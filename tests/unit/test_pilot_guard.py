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


@pytest.mark.parametrize("content", ["{", "[]", '{"since": 3}', '{"since": "x", "told": "y"}'])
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
