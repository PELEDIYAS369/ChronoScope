"""``pilot rehearse``: live mode's rule run over a store's own history."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import cli
from src.chronoscope.pilot import rehearse as r
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2024-01-01")


def _store(root, days=420, spikes=(), known=(), channels=("a", "b"), freq="15min"):
    """Two quiet channels; ``spikes``: (channel, day) pairs where it jumps for two hours."""
    t = pd.date_range(T0, T0 + pd.Timedelta(days=days), freq=freq, inclusive="left")
    rng, batch = np.random.default_rng(5), {}
    for c in channels:
        v = np.clip(rng.normal(size=len(t)), -2, 2)
        for name, day in spikes:
            if name == c:
                v[(t >= T0 + pd.Timedelta(days=day)) & (t < T0 + pd.Timedelta(days=day, hours=2))] = 50
        batch[c] = pd.Series(v, index=t)
    st = Store(root, create=True)
    st.meta["known_events"] = [[str(T0 + pd.Timedelta(days=d)), str(T0 + pd.Timedelta(days=d, hours=2))] for d in known]
    st.append(batch)
    return st


def test_alarms_are_counted_by_length_of_history(tmp_path):
    got = r.rehearse(_store(tmp_path / "s", spikes=[("a", 40), ("b", 200), ("a", 400)], known=[400]))
    assert [(a["weeks"], a["with an alert"]) for a in got.ages()] == [(12, 1), (40, 1), (6, 0)]  # the last alarm is the known event
    assert got.channels == {"a": 1, "b": 1}
    assert [e["found"] for e in got.events] == [True] and got.events[0]["chance"] == 0
    text = "\n".join(got.lines())
    assert "an alert in 1 of 12 ordinary weeks (8%)" in text and "1 of 1 would have been announced" in text and "about 0.0" in text


def test_a_missed_event_and_the_share_that_luck_would_find(tmp_path):
    got = r.rehearse(_store(tmp_path / "s", days=80, spikes=[("a", 30), ("a", 50)], known=[70]))
    e = got.events[0]
    rate = 2 / 10  # two alarms in ten ordinary weeks
    assert not e["found"] and e["chance"] == pytest.approx(1 - np.exp(-rate * 2 / 168))


def test_channels_that_go_together_are_one_alarm(tmp_path):
    got = r.rehearse(_store(tmp_path / "s", days=80, spikes=[("a", 50), ("b", 50)]))
    assert got.ages()[0]["alarms"] == 1 and got.channels == {"a": 1, "b": 1}
    assert "List past faults under known_events" in "\n".join(got.lines())


def test_two_incidents_in_one_week_are_both_counted(tmp_path):
    got = r.rehearse(_store(tmp_path / "s", days=80, spikes=[("a", 50), ("a", 54)], channels=("a",)))
    assert got.channels == {"a": 2} and got.ages()[0]["with an alert"] == 1


def test_it_gives_what_live_mode_gives(tmp_path):
    from src.chronoscope.pilot import unusual as u

    st = _store(tmp_path / "s", days=80, spikes=[("a", 30), ("a", 60)], channels=("a",))
    s = st.load("a")[1]
    start = T0 + pd.Timedelta(days=14)  # the first week boundary with 1,000 samples before it
    ch, told = u.Channel.build(s.loc[:start - pd.Timedelta(1)], u._spans([]), u._spans([])), []
    for day in pd.date_range(start, s.index[-1], freq="D"):
        one = ch.feed(s.loc[day:day + pd.Timedelta(days=1) - pd.Timedelta(1)])
        told += [one[0]] if one else []
    assert len(told) == 2 and r.messages(s, u._spans([]), pd.date_range(T0 + r.WEEK, s.index[-1], freq=r.WEEK)) == told


def test_too_little_data_is_said(tmp_path):
    with pytest.raises(PilotError, match="less than two weeks"):
        r.rehearse(_store(tmp_path / "short", days=6))
    with pytest.raises(PilotError, match="1,000 samples"):
        r.rehearse(_store(tmp_path / "sparse", days=60, freq="4h"))


def test_command_writes_nothing_to_the_store(tmp_path, capsys):
    root = tmp_path / "s"
    _store(root, days=80, spikes=[("a", 50)])
    before = {p: p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}
    assert not cli.main(["rehearse", "--store", str(root), "--json", str(tmp_path / "out.json")])
    assert "Rehearsal of the unusual-change alert" in capsys.readouterr().out
    assert json.loads((tmp_path / "out.json").read_text())["messages per channel"] == {"a": 1}
    assert {p: p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()} == before
