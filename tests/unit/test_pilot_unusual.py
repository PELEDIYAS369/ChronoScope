"""Unusual-change alerts in live mode (pilot/unusual.py, channels.unusual)."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import unusual as u
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft.range_alert import RangeAlert

T0 = pd.Timestamp("2026-02-01")
END = T0 + pd.Timedelta(days=10)
STEP = pd.Timedelta("5min")


def _file(folder, name, times, **cols):
    pd.DataFrame(cols, index=pd.DatetimeIndex(times)).to_csv(folder / name, index_label="time")


def _live(tmp_path, on: bool, more: str = ""):
    inbox = tmp_path / "in"
    inbox.mkdir()
    rng = np.random.default_rng(5)
    idx = pd.date_range(T0, END, freq=STEP, inclusive="left")
    _file(inbox, "0000.csv", idx, a=rng.normal(size=len(idx)).round(3))
    (tmp_path / "sat.yaml").write_text("name: Live\nsource: {type: csv, path: in, time_column: time}\n"
                                       + (f"channels: {{unusual: true{more}}}\n" if on else ""))
    st, log = Store(tmp_path / "s", create=True), []

    def round_(name, times, **cols):
        _file(inbox, name, times, **cols)
        log.clear()
        w.cycle(load_config(tmp_path / "sat.yaml"), st, tmp_path / "out", log=log.append)
        return [x for x in log if x.startswith(w.PREFIX)]

    log.clear()
    w.cycle(load_config(tmp_path / "sat.yaml"), st, tmp_path / "out", log=log.append)
    return round_, st


def _times(n, after=0):
    return pd.date_range(END + STEP * after, periods=n, freq=STEP)


def test_a_huge_jump_is_told_once(tmp_path):
    round_, st = _live(tmp_path, on=True)
    assert not round_("0001.csv", _times(3), a=[0.1, -0.2, 0.3])
    found = round_("0002.csv", _times(2, 3), a=[0.0, 5000.0])
    assert len(found) == 1 and "beyond everything seen before (" in found[0] and "% of that range" in found[0]
    assert found[0].startswith(f"{w.PREFIX} {_times(2, 3)[1]:%Y-%m-%d %H:%M:%S} UTC a: unusual change, 1000 ")
    assert (st.root / u.FOLDER).is_dir()
    assert not round_("0003.csv", _times(2, 5), a=[5000.0, 5000.0])  # the same incident


def test_it_takes_the_place_of_the_past_range_check_but_not_of_limits(tmp_path):
    (tmp_path / "x").mkdir()
    glitch = {"times": _times(1), "a": [5.0]}  # over 10% outside the past range, but the mean of 5 is not
    assert not _live(tmp_path, on=True)[0]("0001.csv", **glitch)
    round_, _ = _live(tmp_path / "x", on=True, more=", limits: {a: [-4.5, 4.5]}")
    found = round_("0001.csv", **glitch)
    assert len(found) == 1 and "your limits" in found[0]


def test_off_by_default(tmp_path):
    round_, _ = _live(tmp_path, on=False)
    lines = round_("0001.csv", _times(2), a=[0.0, 5000.0])
    assert lines and not [x for x in lines if "unusual change" in x]  # the range check still speaks


def test_too_little_history_says_nothing(tmp_path):
    st = Store(tmp_path / "s", create=True)
    t = pd.date_range(T0, periods=50, freq=STEP)
    st.append({"a": pd.Series(np.zeros(50), index=t)})
    new = pd.Series([1e6], index=[t[-1] + STEP])
    st.append({"a": new})
    assert u.check(st, "a", new, 365, w.PREFIX) == (False, None)


def test_config_must_be_true_or_false(tmp_path):
    p = tmp_path / "sat.yaml"
    p.write_text("name: X\nsource: {type: csv, path: in, time_column: time}\nchannels: {unusual: yes please}\n")
    with pytest.raises(PilotError, match="unusual must be true or false"):
        load_config(p)


def _day(st, day, spike=(), n=1440):
    """One day of one-minute samples; the value at each spike is 1e5 for ten minutes."""
    v = np.random.default_rng(day).normal(size=n)
    for i in spike:
        v[i:i + 10] += 1e5
    new = pd.Series(v, index=pd.date_range(T0 + pd.Timedelta(days=day), periods=n, freq="1min"))
    st.append({"a": new})
    return new


def _told(st, new):
    return bool(u.check(st, "a", new, 365, w.PREFIX)[1])


def test_a_second_equal_fault_days_later_still_alerts(tmp_path):
    st = Store(tmp_path / "s", create=True)
    got = [_told(st, _day(st, d, spike=[700] if d in (3, 6) else [])) for d in range(8)]
    assert got == [False, False, False, True, False, False, True, False]


def test_round_by_round_is_the_same_as_the_rule_in_one_go(tmp_path):
    st = Store(tmp_path / "s", create=True)
    days = [_day(st, d, spike=[700] if d == 2 else []) for d in range(4)]
    for part in [days[1].iloc[i:i + 100] for i in range(0, 1440, 100)] + days[2:]:
        u.check(st, "a", part, 365, w.PREFIX)
    ch = u.Channel.load(st.root / u.FOLDER / f"{st.meta['channels']['a']}.npz")
    rule = RangeAlert(days[0].to_numpy())
    hits = [rule.step(v) for v in pd.concat(days[1:]).tolist()]
    assert sum(hits) and all((a == b).all() for a, b in zip(rule.state().values(), ch.rule.state().values()))
    assert len(ch.alerts) == 1


def test_samples_stored_without_a_watch_are_caught_up(tmp_path):
    st = Store(tmp_path / "s", create=True)
    _day(st, 0)
    assert not _told(st, _day(st, 1))
    _day(st, 2, spike=[700])  # imported by hand: learned from, not told
    assert not _told(st, _day(st, 3))
    ch = u.Channel.load(st.root / u.FOLDER / f"{st.meta['channels']['a']}.npz")
    assert len(ch.alerts) == 1 and ch.rule.hi < 1e4


def test_known_events_and_own_alerts_are_left_out_when_the_past_is_read_again(tmp_path):
    st = Store(tmp_path / "s", create=True)
    _day(st, 0)
    _day(st, 1, spike=[700])  # before the first round and not listed: counts as normal
    assert not _told(st, _day(st, 2, spike=[700]))
    at = T0 + pd.Timedelta(days=1, minutes=700)
    st.meta["known_events"] = [[str(at), str(at + pd.Timedelta("15min"))],
                               [str(at + pd.Timedelta(days=1)), str(at + pd.Timedelta(days=1, minutes=15))]]
    assert _told(st, _day(st, 3, spike=[700]))
    st.meta["known_events"] = [*st.meta["known_events"], ["2020-01-01", "2020-01-02"]]  # day 3 is known by its alert
    assert _told(st, _day(st, 4, spike=[700]))


def test_late_samples_are_left_to_the_range_check(tmp_path):
    st = Store(tmp_path / "s", create=True)
    _day(st, 0)
    _told(st, _day(st, 2))
    assert u.check(st, "a", _day(st, 1, spike=[700]), 365, w.PREFIX) == (False, None)


def test_a_change_that_lasts_becomes_normal():
    idx = pd.date_range(T0, periods=9_000, freq="1min")
    v = np.random.default_rng(3).normal(size=9_000)
    v[2_000:] += 100
    s = pd.Series(v, index=idx)
    ch = u.Channel.build(s.iloc[:1_500], u._spans([]), u._spans([]))
    assert ch.feed(s.iloc[1_500:])[0] == idx[2_000]
    assert len(ch.alerts) == 0 and ch.rule.hi > 99


def test_an_unreadable_state_is_built_again(tmp_path):
    st = Store(tmp_path / "s", create=True)
    _day(st, 0)
    _told(st, _day(st, 1))
    (st.root / u.FOLDER / f"{st.meta['channels']['a']}.npz").write_bytes(b"cut off")
    assert _told(st, _day(st, 2, spike=[700]))


def test_a_short_history_is_said(tmp_path, monkeypatch):
    for enough, said in ((10**9, True), (1, False)):
        monkeypatch.setattr(u, "ENOUGH", enough)
        (tmp_path / str(enough)).mkdir()
        found = _live(tmp_path / str(enough), on=True)[0]("0001.csv", _times(5), a=[5000.0] * 5)
        assert len(found) == 1 and ("samples of history, so this may be a false alert" in found[0]) is said
