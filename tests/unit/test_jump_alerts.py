"""The live alert of EXP-075 on made-up readings: far jumps of several channels, a level it sets itself, and the troubles written down."""

import io
from itertools import pairwise

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import jump_alerts as jump

DAY, START = jump.DAY, jump.START


def test_several_far_jumps_count_more_than_one_and_a_state_that_stays_only_once():
    far = np.ones((2000, 8), np.float32)
    far[500, 0] = 100  # one channel
    far[1000:1400, :6] = 100  # six channels, and they stay there
    x = jump.furthest(far)
    assert x[1000] > 1.9 and x[500] < 0.5
    assert x[1003] > 1.9 and x[1004:1400].max() == 0  # the last hour, then nothing new


def test_a_jump_within_three_days_must_go_further_to_count():
    far = np.ones((2000, 1), np.float32)
    far[500], far[600], far[700] = 10, 12, 20
    x = jump.furthest(far)
    assert x[500] == pytest.approx(1) and x[600] == 0 and x[700] > 1.3


def test_the_level_is_set_by_the_past_alone_and_holds_the_number_of_messages():
    rng = np.random.default_rng(1)
    n = 700 * DAY
    high, t, there = rng.exponential(0.25, n), 900.0 * np.arange(n), np.ones(n, bool)
    on, levels = jump.tuned(high, t, there)
    late = on[START + 200 * DAY:].sum() / (500 / jump.MONTH)
    assert 0.3 < late < 1.5
    other = high.copy()
    other[600 * DAY:] = 9
    assert np.array_equal(jump.tuned(other, t, there)[0][: 600 * DAY], on[: 600 * DAY])
    assert levels.min() >= 0.3


def test_a_rarity_uses_only_days_before():
    x, there = np.random.default_rng(2).random(120 * DAY), np.ones(120 * DAY, bool)
    x[100 * DAY] = 50
    r = jump.rarity(x, there)
    assert r[: START].max() == 0 and r[100 * DAY] > 1.5
    y = x.copy()
    y[110 * DAY:] = 99
    assert np.array_equal(jump.rarity(y, there)[: 110 * DAY], r[: 110 * DAY])


def test_the_lists_of_suzaku_are_in_order_and_do_not_overlap():
    rows = jump.noted(jump.TROUBLES)
    assert len(rows) == 77 and all(b > a for _, a, b in rows)
    assert all(q[1] >= p[1] for p, q in pairwise(rows))
    assert all(b >= a for _, a, b in jump.noted(jump.NEITHER))
    assert all(b > a for _, a, b in jump.misread())


def test_measured_values_are_kept_and_clocks_and_set_points_are_not():
    assert jump.wanted("428_DHU_HK_D", "DIST_BATA_V_CAL", "V") and jump.wanted("448_AOCU_3_HK", "AOCU_STT_A_TRK_NUM", None)
    assert not jump.wanted("428_DHU_HK_D", "AOCU_HK_2000TIME_CAL", "day") and not jump.wanted("430_DHU_HK_A", "HCE_CH1_LO_SET_TMP_CAL", "degC")


def test_an_observation_becomes_values_every_five_minutes(tmp_path, monkeypatch):
    fits = pytest.importorskip("astropy.io.fits")
    t = np.arange(0, 3600, 4.0)
    table = fits.BinTableHDU.from_columns([fits.Column("TIME", "D", array=t), fits.Column("HXD_HV_W0_CAL", "E", array=t / 300 // 1)], name="HXD_HK")
    raw = io.BytesIO()
    fits.HDUList([fits.PrimaryHDU(), table]).writeto(raw)
    monkeypatch.setattr(jump, "_listing", lambda prefix, deep=False: [prefix + "ae1hxd_0.hk"] if "hxd" in prefix else [])
    monkeypatch.setattr(jump, "_web", lambda url: raw.getvalue())
    assert jump._observation(("suzaku/data/obs/1/1/", tmp_path)) == "1"
    got = jump._bins(tmp_path / "1.npz")["HXD_HV_W0_CAL"]
    assert got[0].tolist() == [0, 1, 2, 3] and got[1][:, 1].tolist() == [4, 3, 5]


def test_messages_are_counted_against_the_troubles():
    n = 200 * DAY
    t, there = 900.0 * np.arange(n), np.ones(n, bool)
    s = {"far": np.random.default_rng(3).random((n, 7)).astype(np.float32), "top": np.random.default_rng(4).random(n), "together": np.zeros(n), "today": np.zeros((n, 7), bool)}
    k = 160 * DAY
    s["far"][k:k + 8] = 300
    s["top"][k:k + 8] = 20
    out = jump.judge(s, t, there, [("jump", t[k], t[k + 8]), ("nothing", t[180 * DAY], t[180 * DAY + 8])], [])
    assert out["rules"]["new"]["found"] >= 1 and out["each"][f"{pd.Timestamp(t[k], unit='s'):%Y-%m-%d} jump"]["new"] == 0
