"""Marking an unusual-change alert as harmless (pilot/harmless.py): rule, web request, command."""

import json

import numpy as np
import pandas as pd
import pytest
from starlette.testclient import TestClient

from src.chronoscope.pilot import harmless as h
from src.chronoscope.pilot import unusual as u
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.alarms import build_app
from src.chronoscope.pilot.cli import main
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.page import PAGE_HTML, alerts_view
from src.chronoscope.pilot.state import append_line
from src.chronoscope.pilot.store import Store

STEP = pd.Timedelta("1min")
T0 = pd.Timestamp("2026-02-01")
TOKEN = "0123456789abcdef0123"


def _part(start, values):
    return pd.Series(np.asarray(values, float), index=pd.date_range(T0 + STEP * start, periods=len(values), freq=STEP))


def _noise(n, seed):
    return np.random.default_rng(seed).uniform(-1, 1, n)


@pytest.fixture
def live(tmp_path):
    """A store with a quiet channel; ``feed`` adds samples as a watch round does and returns the alert."""
    st = Store(tmp_path / "s", create=True)
    st.append({"a": _part(0, _noise(3000, 0))})
    at = [3000]

    def feed(values):
        new = _part(at[0], values)
        _, line = u.check(st, "a", new, 365, w.PREFIX)
        st.append({"a": new})
        at[0] += len(values)
        if line:
            append_line(st.root / "alerts.log", line)
        return line

    return st, feed


def _episode(level, seed):
    """A hundred samples at a level, then 1,500 normal ones."""
    return np.r_[np.full(100, float(level)), _noise(1500, seed)]


def _time(line):
    return line.split("ALERT ")[1][:19]


def test_the_same_level_stays_quiet_and_a_higher_one_does_not(live):
    st, feed = live
    first = feed(_episode(5, 1))
    assert first and feed(_episode(5, 2))  # never learned by itself
    assert h.mark(st.root, _time(first)) == ["a"]
    assert feed(_episode(5, 3)) is None
    assert feed(_episode(9, 4))
    assert feed(_episode(-5, 5))  # the other side was never said to be harmless


def test_undo(live):
    st, feed = live
    first = feed(_episode(5, 1))
    h.mark(st.root, _time(first), "a")
    assert feed(_episode(5, 2)) is None
    assert h.mark(st.root, _time(first), "a", undo=True) == ["a"] and not h.marks(st.root)
    # the quiet repeat was learned as normal while the mark stood, so only what lies beyond it can alert
    assert feed(_episode(9, 3))


def test_a_mark_during_the_alert_quiets_it_and_a_further_rise_alerts(live):
    st, feed = live
    first = feed(np.full(100, 5.0))
    h.mark(st.root, _time(first))
    assert feed(np.full(300, 5.1)) is None
    assert feed(np.full(100, 9.0))


def test_a_state_from_before_this_feature_is_kept(live):
    st, feed = live
    feed(_episode(5, 1))
    path = next((st.root / u.FOLDER).glob("*.npz"))
    with np.load(path) as z:
        old = {k: z[k] for k in z.files if k != "harmless"}
    np.savez(path, **old)
    assert len(u.Channel.load(path).alerts) == 1 and feed(_episode(5, 2))


LOG = """UNVALIDATED ALERT 2026-03-01 12:00:00 UTC a: unusual change, 5 (mean of its last 5 samples) is beyond everything
UNVALIDATED ALERT 2026-03-01 12:10:00 UTC b: unusual change, 7 (mean of its last 5 samples) is beyond everything
not an alert
UNVALIDATED ALERT 2026-03-01 12:11:00 UTC c: 9 is outside your limits (1 to 8)
UNVALIDATED ALERT 2026-03-01 14:00:00 UTC a: unusual change, 6 (mean of its last 5 samples) is beyond everything
"""


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "s", create=True)
    st.append({"a": _part(0, [1, 2, 3])})
    (st.root / "alerts.log").write_text(LOG)
    return st


def test_without_a_channel_the_alerts_around_that_time_are_marked(store):
    assert h.mark(store.root, "2026-03-01T12:00:00Z") == ["a", "b"]
    h.mark(store.root, "2026-03-01T12:00:00Z")  # again: no second line
    assert len((store.root / h.FILE).read_text().splitlines()) == 2
    view = {(a["channel"], a["time"][11:16]): (a["unusual"], a["harmless"]) for a in alerts_view(store.root)["alerts"]}
    assert view == {("a", "14:00"): (True, False), ("c", "12:11"): (False, False), ("b", "12:10"): (True, True), ("a", "12:00"): (True, True)}


def test_what_cannot_be_marked(store):
    with pytest.raises(PilotError, match="channels.limits"):
        h.mark(store.root, "2026-03-01T12:11:00Z", "c")
    with pytest.raises(PilotError, match="no alert at"):
        h.mark(store.root, "2026-03-02T12:00:00Z")
    assert not (store.root / h.FILE).exists()


def test_a_broken_line_is_skipped(store):
    h.mark(store.root, "2026-03-01T14:00:00Z", "a")
    with (store.root / h.FILE).open("a") as f:
        f.write('{"channel": "a", "ti\n')
    assert h.marks(store.root) == {"a": {pd.Timestamp("2026-03-01 14:00")}}


def test_web_request(store):
    client = TestClient(build_app(store, TOKEN, read_token="r" * 20))
    full, read = {"Authorization": f"Bearer {TOKEN}"}, {"Authorization": "Bearer " + "r" * 20}
    body = {"time": "2026-03-01T14:00:00Z", "channel": "a"}
    assert client.post("/harmless", json=body, headers=read).status_code == 401
    assert client.post("/harmless", json=body, headers=full).json() == {"channels": ["a"]}
    assert client.get("/alerts", headers=read).json()["alerts"][0]["harmless"]
    assert client.post("/harmless", json={**body, "undo": True}, headers=full).status_code == 200
    assert not client.get("/alerts", headers=read).json()["alerts"][0]["harmless"]
    for bad in ({}, [], {"time": "x"}, {"time": "2026-03-01T12:11:00Z", "channel": "c"}):
        assert client.post("/harmless", json=bad, headers=full).status_code == 400
    assert "/harmless" in PAGE_HTML


def test_command(store, capsys):
    args = ["harmless", "--store", str(store.root), "--time", "2026-03-01 12:00:00"]
    assert main(args) == 0 and "marked harmless: a, b" in capsys.readouterr().out
    assert main([*args, "--channel", "a", "--undo"]) == 0
    assert list(h.marks(store.root)) == ["b"]
    assert main([*args[:3], "--time", "2027-01-01"]) == 1 and "no alert at" in capsys.readouterr().err
    assert [json.loads(x)["harmless"] for x in (store.root / h.FILE).read_text().splitlines()] == [True, True, False]


def test_year_simulation_counts_marks_and_quiets_the_repeat():
    from src.chronoscope.spacecraft.harmless_year import incidents, one_channel

    past, new = _noise(3000, 0), np.concatenate([_episode(5, i) for i in range(1, 5)])
    alert, marks = one_channel(past, new, None, len(new))
    assert incidents(alert) == 4 and marks == 0
    alert, marks = one_channel(past, new, 144, len(new))
    assert incidents(alert) == 1 and marks == 1


def test_the_demo_steps_past_a_port_in_use():
    import socket

    from src.chronoscope.pilot.demo import free_port

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        assert free_port(taken) > taken
        with pytest.raises(PilotError, match="--port"):
            free_port(taken, tries=1)
