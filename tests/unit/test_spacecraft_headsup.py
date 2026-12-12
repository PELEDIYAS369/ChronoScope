import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import headsup as h


def _grid(months: int = 10):
    t0 = pd.Timestamp("2000-01-01")
    n = int((pd.Timestamp("2000-01-01") + pd.DateOffset(months=months) - t0) // h.BIN)
    return t0, n, h.month_starts(t0, n)


def test_month_starts_are_calendar_months():
    t0, n, lo = _grid(3)
    assert lo.tolist() == [0, 31 * 288, (31 + 29) * 288, n]


def test_rolling_rarity_gives_no_alerts_in_warm_up_and_flags_a_spike():
    t0, n, lo = _grid(10)
    err = np.abs(np.random.default_rng(0).normal(size=n))
    spike = lo[8] + 100
    err[spike] = 50.0
    r = h.rolling_rarity(err, lo, 6)
    assert not r[:lo[h.WARMUP_MONTHS]].any()
    assert r[spike] > 5 and np.median(r[lo[7]:]) < 1


def test_rolling_rarity_keeps_a_rare_bin_out_of_later_references():
    t0, n, lo = _grid(10)
    err = np.abs(np.random.default_rng(1).normal(size=n))
    err[lo[7] + 50] = 40.0  # in month 7
    err[lo[8] + 50] = 40.0  # the same size a month later is still rare
    r = h.rolling_rarity(err, lo, 6)
    assert r[lo[8] + 50] > 4


def test_rolling_rarity_uses_only_the_past():
    t0, n, lo = _grid(10)
    err = np.abs(np.random.default_rng(2).normal(size=n))
    a = h.rolling_rarity(err, lo, 6)
    err2 = err.copy()
    err2[lo[9]:] = 100.0  # change the future
    b = h.rolling_rarity(err2, lo, 6)
    assert np.array_equal(a[:lo[9]], b[:lo[9]])


def test_window_features_are_causal():
    x = np.random.default_rng(3).normal(size=500)
    a = h.window_features(x, 24)
    x2 = x.copy()
    x2[300:] += 10
    b = h.window_features(x2, 24)
    assert np.allclose(a[:300], b[:300], equal_nan=True)
    assert not np.allclose(a[300:310], b[300:310], equal_nan=True)


def test_shape_rarity_flags_an_odd_shape_with_a_normal_level():
    t0, n, lo = _grid(8)
    rng = np.random.default_rng(4)
    mean = np.sin(np.arange(n) * 2 * np.pi / 288) + 0.05 * rng.normal(size=n)
    odd = slice(lo[7] + 1000, lo[7] + 1100)
    mean[odd] = rng.choice([-1.0, 1.0], size=100)  # same range, wrong shape
    r = h.rolling_shape_rarity(h.window_features(mean, 24), lo, 6, seed=0)
    assert r[odd].max() > 5
    assert np.percentile(r[lo[7]:lo[7] + 900], 99) < 3.5


def test_tail_rarity_matches_the_empirical_value_below_the_cut_and_grows_beyond():
    null = np.sort(np.random.default_rng(5).exponential(size=10_000))
    r = h.tail_rarity(np.array([0.1, 20.0, 40.0]), null)
    assert r[0] < 0.1 and 7 < r[1] < r[2]


def test_rolling_z_floors_the_sd_of_a_constant_channel():
    t0, n, lo = _grid(8)
    bins = np.zeros((3, n))
    bins[:, lo[7] + 5] = 1.0
    z = h.rolling_z(bins, lo, 6)
    assert z[lo[7] + 5] > 1e6 and z[lo[7] + 4] == 0


def test_alerts_agreement_rule():
    top = np.array([[7.0, 5.0, 4.0, 3.0], [0, 5.0, 4.0, 3.0], [0, 0, 4.0, 3.0]])
    assert h.alerts(top, (7.0, 5.0, 4.0)).tolist() == [True, True, True, False]


def test_rolling_z_all_uses_everything_since_the_start():
    t0, n, lo = _grid(10)
    rng = np.random.default_rng(6)
    m = rng.normal(size=n)
    m[:lo[2]] *= 10  # wide early months widen only the expanding reference
    bins = np.array([m, m, m])
    a, b = h.rolling_z(bins, lo, 6), h.rolling_z(bins, lo, None)
    assert np.median(b[lo[9]:]) < np.median(a[lo[9]:])
