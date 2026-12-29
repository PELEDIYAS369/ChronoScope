"""EXP-074: the parts of the spacecraft-wide alert, on small made-up data."""

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import space_alerts as s


def test_a_channel_stays_quiet_until_it_was_calm():
    high = np.zeros((2000, 2))
    high[100:1000, 0] = 6  # one long state
    high[1200, 0] = 6  # not calm for long enough
    high[1600, 0] = 6
    high[110, 1] = 6
    assert np.flatnonzero(s.quiet(high, 5)).tolist() == [100, 110, 1600]


def test_messages_close_together_are_one():
    t = np.arange(100) * 900.0
    on = np.zeros(100, bool)
    on[[10, 20, 40, 80]] = True  # 2.5, 5 and 10 hours apart
    assert s.messages(on, t).tolist() == [9000.0, 72000.0]


def test_what_counts_as_found_and_as_wrong():
    h = 3600.0
    found = [("a", 100 * h, 101 * h), ("b", 300 * h, 400 * h)]
    hours, bad = s.compare(np.array([50 * h, 106 * h, 350 * h, 601 * h, 700 * h]), found, [(600 * h, 602 * h)])
    assert hours[0] == 6.0 and np.isnan(hours[1])  # a message on the third day comes too late to count, but is not wrong
    assert bad.tolist() == [True, False, False, False, True]


def test_seldom_uses_earlier_days_only():
    x = np.tile(np.arange(s.DAY, dtype=float), 50)
    x[45 * s.DAY + 3] = 500.0
    q = s.seldom(x)
    assert (q[: s.FEWEST_DAYS * s.DAY] == 1).all()
    assert q[45 * s.DAY + 3] == 1 / 46
    x[46 * s.DAY:] = 900.0  # later days change nothing before them
    assert np.array_equal(s.seldom(x)[: 46 * s.DAY], q[: 46 * s.DAY])


def test_a_common_move_is_seen_that_no_channel_shows_alone():
    rng = np.random.default_rng(1)
    n = s.START + 90 * s.DAY
    x = rng.normal(0, 1, (n, 12)).astype(np.float32)
    a = n - 5 * s.DAY
    x[a:] += 1.5
    q = s.together(x)
    assert q[a: a + s.HOURS_8 * 2].max() >= s.TOGETHER
    assert q[a - 20 * s.DAY:a].max() < q[a:a + s.HOURS_8 * 2].max()


def test_counters_become_steps_and_spreads_are_channels():
    n = s.START + 500
    rng = np.random.default_rng(2)
    mean = np.stack([np.cumsum(np.ones(n)), rng.normal(size=n), np.full(n, 3.0)], 1)
    v = np.stack([mean, mean - [0, 1, 0], mean + [0, 1, 0]]).astype(np.float32)
    v[2, :, 1] += rng.random(n).astype(np.float32)
    v[0, -10:, 0] += 50  # the counter jumps once
    d, plain = s.prepare(v, ["count", "noise", "flat"], pd.date_range("2020-01-01", periods=n, freq="15min"))
    assert list(d) == ["count", "noise", "noise ~"] and plain == 2
    assert d["count"].iloc[1:-10].eq(1).all() and d["count"].max() == 51


def test_times_of_the_notes():
    assert str(pd.Timestamp(float(s._seconds(2863.28030, "tess")), unit="s"))[:16] == "2022-10-10 18:43"
    assert str(pd.Timestamp(float(s._seconds(57785.62917, "k2")), unit="s"))[:16] == "2017-02-01 15:06"
    for where, listed in (("tess", s.TESS), ("k2", s.K2), ("kepler", s.KEPLER)):
        assert all(a < b for _, a, b in listed) and [a for _, a, _ in listed] == sorted(a for _, a, _ in listed), where
