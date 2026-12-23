"""The live alarm for several channels that jump together (EXP-049, EXP-050)."""

from __future__ import annotations

import numpy as np

from src.chronoscope.spacecraft.together import (
    AGAIN,
    K,
    Together,
    alarms,
    beyond,
    jumps,
)


def noise(n: int = 3_000) -> np.ndarray:
    return np.random.default_rng(0).normal(5, 1, n)


def test_a_sample_is_compared_with_the_past_only():
    v = noise()
    v[2_000] = 30
    on = beyond(v)
    assert np.flatnonzero(on[1_000:]).tolist() == [1_000]
    v[2_500:] = 1e6  # what comes later changes nothing before
    assert (beyond(v)[:2_500] == on[:2_500]).all()
    assert abs(v[2_000] - v[:2_000].mean()) > K * v[:2_000].std()


def test_one_lost_reading_is_not_a_jump_and_a_jump_is_told_once():
    v = noise()
    v[2_000] = 0 - 60
    assert jumps(v).tolist() == [] and jumps(v, in_a_row=1).tolist() == [2_000]
    v[2_300:2_340] = 90
    assert jumps(v).tolist() == [2_301]
    v[500:510] = 90  # too early: the channel has too little past
    assert (jumps(v) >= 1_000).all()


def test_three_channels_within_ten_minutes_are_one_alarm():
    t = Together()
    assert t.add(0, "a") is None and t.add(100, "a") is None and t.add(300, "b") is None
    assert t.add(590, "c") == ["a", "b", "c"]
    assert t.add(800, "d") is None  # the same moment
    t = Together(t.recent, t.last)
    assert t.add(5_000, "a") is None and t.add(5_700, "b") is None  # too far apart
    late = 800 + AGAIN + 5_000
    assert [t.add(late + i, c) for i, c in enumerate("abc")][-1] == ["a", "b", "c"]


def test_alarms_take_the_channels_in_any_order():
    assert alarms([(300, "b"), (0, "a"), (200, "c"), (250, "c")]) == [(300, ["a", "c", "b"])]
    assert alarms([(0, "a")], channels=1) == [(0, ["a"])]
