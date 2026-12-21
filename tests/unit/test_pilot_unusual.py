"""Unusual-change alerts in live mode (pilot/unusual.py, channels.unusual)."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import unusual as u
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2026-02-01")
END = T0 + pd.Timedelta(days=10)
STEP = pd.Timedelta("5min")


def _file(folder, name, times, **cols):
    pd.DataFrame(cols, index=pd.DatetimeIndex(times)).to_csv(folder / name, index_label="time")


def _live(tmp_path, on: bool):
    inbox = tmp_path / "in"
    inbox.mkdir()
    rng = np.random.default_rng(5)
    idx = pd.date_range(T0, END, freq=STEP, inclusive="left")
    _file(inbox, "0000.csv", idx, a=rng.normal(size=len(idx)).round(3))
    (tmp_path / "sat.yaml").write_text("name: Live\nsource: {type: csv, path: in, time_column: time}\n"
                                       + ("channels: {unusual: true}\n" if on else ""))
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


def test_rarity():
    top = np.array([1.0, 2.0, 3.0])
    r = u.rarity(np.array([2.0, 30.0, -1.0]), top, 999)
    assert r[0] == pytest.approx(-np.log10(3 / 1000))
    assert r[1] == pytest.approx(3 + 1)  # beyond all 999: log10(1000) plus log10(30 / 3)
    assert r[2] == 0


def test_a_huge_jump_raises_an_unusual_change_alert(tmp_path):
    round_, st = _live(tmp_path, on=True)
    assert not [x for x in round_("0001.csv", _times(3), a=[0.1, -0.2, 0.3]) if "unusual change" in x]
    found = [x for x in round_("0002.csv", _times(2, 3), a=[0.0, 5000.0]) if "unusual change" in x]
    assert len(found) == 1 and "past samples" in found[0] and ("jumped by" in found[0] or "beyond its range" in found[0])
    assert found[0].startswith(f"{w.PREFIX} {_times(2, 3)[1]:%Y-%m-%d %H:%M:%S} UTC a: ")
    assert (st.root / u.FOLDER).is_dir()


def test_off_by_default(tmp_path):
    round_, _ = _live(tmp_path, on=False)
    lines = round_("0001.csv", _times(2), a=[0.0, 5000.0])
    assert lines and not [x for x in lines if "unusual change" in x]  # the range check still speaks


def test_the_reference_is_cached_then_rebuilt_after_a_day(tmp_path, monkeypatch):
    round_, st = _live(tmp_path, on=True)
    built = []
    real = u.Reference.build
    monkeypatch.setattr(u.Reference, "build", classmethod(lambda cls, v, t, *a: built.append(t) or real.__func__(cls, v, t, *a)))
    round_("0001.csv", _times(2), a=[0.1, 0.2])
    round_("0002.csv", _times(2, 2), a=[0.1, 0.2])
    assert len(built) == 1
    round_("0003.csv", _times(2, 2 + 300), a=[0.1, 0.2])  # 300 steps of 5 min: past a day
    assert len(built) == 2


def test_too_little_history_says_nothing(tmp_path):
    st = Store(tmp_path / "s", create=True)
    t = pd.date_range(T0, periods=50, freq=STEP)
    st.append({"a": pd.Series(np.zeros(50), index=t)})
    new = pd.Series([1e6], index=[t[-1] + STEP])
    st.append({"a": new})
    assert u.check(st, "a", new, 365, w.PREFIX) is None


def test_config_must_be_true_or_false(tmp_path):
    p = tmp_path / "sat.yaml"
    p.write_text("name: X\nsource: {type: csv, path: in, time_column: time}\nchannels: {unusual: yes please}\n")
    with pytest.raises(PilotError, match="unusual must be true or false"):
        load_config(p)


def _spiky(spike_at=()):
    """20,000 one-second samples of small noise; each spike is 10,000 high and 20 long."""
    v = np.random.default_rng(7).normal(size=20_000)
    for i in spike_at:
        v[i:i + 20] += 1e4
    return pd.Series(v, index=pd.date_range(T0, periods=len(v), freq="s"))


def _build(s, alerts=(), known=()):
    ns = [np.array([[s.index[a].value, s.index[b].value] for a, b in x], np.int64).reshape(-1, 2) for x in (alerts, known)]
    return u.Reference.build(s, s.index[-1], *ns)


def test_earlier_alerts_and_known_events_are_left_out_of_the_past():
    s = _spiky([9_000])
    assert _build(s).top[0][-1] > 5_000  # the fault would make the next one look normal
    assert _build(s, alerts=[(9_000, 9_019)]).top[0][-1] < 100
    assert _build(s, known=[(8_990, 9_300)]).top[0][-1] < 100


def test_a_channel_that_changed_for_good_is_learned():
    s = _spiky(range(5_000, 20_000, 500))
    runs = [(i, i + 19) for i in range(5_000, 20_000, 500)]
    assert _build(s, alerts=runs).top[0][-1] > 5_000


def test_a_second_equal_fault_days_later_still_alerts(tmp_path):
    """Its first occurrence must not have become normal."""
    st = Store(tmp_path / "s", create=True)
    rng, found, step = np.random.default_rng(2), [], pd.Timedelta("1min")
    for day in range(8):
        t = pd.date_range(T0 + pd.Timedelta(days=day), periods=1440, freq=step)
        v = rng.normal(size=1440)
        if day in (3, 6):
            v[700:710] += 1e5
        new = pd.Series(v, index=t)
        st.append({"a": new})
        found.append(bool(u.check(st, "a", new, 365, w.PREFIX)))
    assert found == [False, False, False, True, False, False, True, False]
