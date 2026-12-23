"""The live alert without false alerts from coarse sensors and counters, and the alarm for channels that change together (EXP-049)."""

from __future__ import annotations

import numpy as np

from src.chronoscope.spacecraft.change_alert import AGAIN, ChangeAlert, Together
from src.chronoscope.spacecraft.range_alert import RangeAlert


def heard(rule, new):
    return [i for i, v in enumerate(np.asarray(new, float).tolist()) if rule.step(v)]


def test_a_coarse_sensor_alerts_only_beyond_a_whole_step():
    rng = np.random.default_rng(1)
    x = (rng.random(30_000) < 0.03).astype(float)  # nearly always 0, sometimes 1
    past, new = x[:1_000], x[1_000:]
    assert heard(RangeAlert(past), new) and not heard(ChangeAlert(past), new)
    assert heard(ChangeAlert(past), [0, 0, 3, 3, 3, 3, 3])  # three steps up is a change


def test_a_counter_is_watched_by_how_fast_it_rises():
    rng = np.random.default_rng(2)
    x = np.cumsum(rng.integers(0, 4, 6_000)).astype(float)
    rule = ChangeAlert(x[:1_000])
    assert rule.counter
    assert heard(RangeAlert(x[:1_000]), x[1_000:]) and not heard(rule, x[1_000:])
    last = x[-1]
    assert heard(rule, last + 40 * np.arange(1, 6))  # it rises ten times as fast


def test_a_restart_of_a_counter_is_a_change_and_a_full_counter_is_not():
    up = np.arange(64_000, 67_000, dtype=float)
    full = up % 65_536
    assert not heard(ChangeAlert(full[:1_000]), full[1_000:])
    restart = np.r_[up[:2_000], np.arange(500.0)]
    assert heard(ChangeAlert(restart[:1_000]), restart[1_000:])[0] == 1_000


def test_the_rule_goes_on_after_a_save(tmp_path):
    rng = np.random.default_rng(3)
    for x in (np.cumsum(rng.integers(0, 3, 4_000)).astype(float), rng.normal(0, 1, 4_000).round(1)):
        x[3_500:] += 500
        whole, first = ChangeAlert(x[:1_000]), ChangeAlert(x[:1_000])
        a = heard(whole, x[1_000:])
        b = heard(first, x[1_000:2_500])
        np.savez(tmp_path / "s.npz", **first.state())
        with np.load(tmp_path / "s.npz") as z:
            again = ChangeAlert.restore(z)
        assert a and a == b + [1_500 + i for i in heard(again, x[2_500:])]


def test_three_channels_within_ten_minutes_are_one_alarm():
    t = Together()
    assert t.add(0, "a") is None and t.add(100, "a") is None and t.add(300, "b") is None
    assert t.add(590, "c") == ["a", "b", "c"]
    assert t.add(800, "d") is None  # the same moment
    t = Together(t.recent, t.last)
    assert t.add(5_000, "a") is None and t.add(5_700, "b") is None  # too far apart
    late = 800 + AGAIN + 5_000
    assert [t.add(late + i, c) for i, c in enumerate("abc")][-1] == ["a", "b", "c"]
