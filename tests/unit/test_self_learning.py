"""The live alert of EXP-076, which learns from a team's marks, on made-up readings; and NICER's housekeeping and the troubles written down for it."""

import io
from itertools import pairwise

import numpy as np
import pytest

from src.chronoscope.spacecraft import jump_alerts as jumps
from src.chronoscope.spacecraft import nicer
from src.chronoscope.spacecraft import self_learning as learn
from src.chronoscope.spacecraft import space_alerts as whole

DAY, START, HOUR = learn.DAY, learn.START, learn.HOUR


def made_up(days: int = 700):
    """Channel 0 goes far in every trouble, channel 1 as far in everyday work; the unlearned strength is the same for both."""
    n = days * DAY
    t, there = 900.0 * np.arange(n), np.ones(n, bool)
    s = {k: np.zeros((n // HOUR, 5), np.float32) for k in ("up", "down", "weak")}
    s |= {"there": there, "strength": np.random.default_rng(5).exponential(0.2, n), "today": np.zeros(n, bool), "limits": np.zeros((n, len(whole.LEVELS)), bool)}
    found, work = [], []
    for k, d in enumerate(range(START // DAY + 5, days - 3, 5)):
        i = d * DAY
        s["strength"][i:i + HOUR] = 2.0
        s["up"][i // HOUR, k % 2] = 1.5
        if k % 2:
            work.append(i)
        else:
            found.append(("trouble", t[i], t[i + 8]))
    return s, t, found, work


def test_it_learns_which_channel_comes_with_troubles():
    s, t, found, work = made_up()
    better, versions = learn.learned(s, t, found, [])
    last = versions[-1]["weights"]
    assert last[0] > 0 > last[1] and len(versions) > 10
    late = [int(np.searchsorted(t, a)) for _, a, _ in found if a > t[-1] / 2]
    assert min(better[i] for i in late) > max(better[i] for i in work if t[i] > t[-1] / 2)
    out, _ = learn.judge(s, t, found, [])
    assert out["rules"]["learning"]["found"] > out["rules"]["unlearned"]["found"]
    assert out["rules"]["learning"]["wrong a month"] <= 1


def test_nothing_is_learned_from_what_comes_later():
    s, t, found, _ = made_up()
    cut = 500 * DAY
    before, _ = learn.learned(s, t, found, [])
    on, *_ = learn.alerts([s["strength"], before], t, s["there"], found, [])
    changed = {k: x.copy() for k, x in s.items()}
    changed["strength"][cut:] = 9
    for k in ("up", "down", "weak"):
        changed[k][cut // HOUR:] = 3
    fewer = [q for q in found if q[2] < t[cut]] + [("another", t[cut + 50], t[cut + 90])]
    after, _ = learn.learned(changed, t, fewer, [])
    again, *_ = learn.alerts([changed["strength"], after], t, s["there"], fewer, [])
    assert np.array_equal(before[:cut], after[:cut]) and np.array_equal(on[:cut], again[:cut])


def test_without_a_mark_it_stays_the_alert_it_was():
    s, t, _, _ = made_up(200)
    better, versions = learn.learned(s, t, [], [])
    assert np.array_equal(better, s["strength"]) and versions == []


def test_a_version_that_finds_less_is_not_used():
    s, t, found, _ = made_up()
    noise = np.random.default_rng(6).exponential(1.0, len(t))
    on, used, _ = learn.alerts([s["strength"], noise], t, s["there"], found, [])
    alone, *_ = learn.alerts([s["strength"]], t, s["there"], found, [])
    assert not used.any() and np.array_equal(on, alone)


def test_the_unlearned_strength_is_that_of_the_jump_alert(tmp_path):
    pd = pytest.importorskip("pandas")
    x = np.random.default_rng(7).normal(size=(90 * DAY, 9)).astype(np.float32)
    x[80 * DAY:80 * DAY + 9, :6] += 40
    v = pd.DataFrame(x, columns=[f"c{k}" for k in range(9)])
    s, old = learn.tables(v, 9, tmp_path, 1), whole.scores(v, 9)
    assert np.allclose(s["strength"], jumps.strength(old, s["there"]), atol=1e-4)
    assert s["up"][80 * 24, :6].min() > 1 and s["down"][80 * 24].max() == 0


def test_the_lists_of_nicer_are_in_order():
    rows = jumps.noted(nicer.TROUBLES)
    assert len(rows) == 70 and all(b > a for _, a, b in rows)
    assert all(q[1] > p[1] for p, q in pairwise(rows))
    assert all(b >= a for _, a, b in jumps.noted(nicer.NEITHER))


def test_values_become_mean_lowest_and_highest_of_every_five_minutes():
    t, x = np.array([600.0, 10, 20, 299]), np.array([[7.0, np.nan], [1, 2], [3, np.nan], [5, 4]])
    u, m = nicer.binned(t, x)
    assert u.tolist() == [0, 2] and m[:, 0].tolist() == [[3, 3], [1, 2], [5, 4]]
    assert m[0, 1, 0] == 7 and np.isnan(m[:, 1, 1]).all()


def test_an_observation_of_nicer_is_shortened(tmp_path, monkeypatch):
    fits = pytest.importorskip("astropy.io.fits")
    t = np.arange(0, 1200, 4.0)
    table = fits.BinTableHDU.from_columns([fits.Column("TIME", "D", array=t), fits.Column("MPU_D_TEMP", "E", array=t // 300),
                                           fits.Column("MPU_FPM_TEMP", "8E", array=np.tile(np.arange(8.0), (300, 1))), fits.Column("MPU_XRAY_COUNT", "8J", array=np.ones((300, 8)))])
    raw = io.BytesIO()
    fits.HDUList([fits.PrimaryHDU(), table]).writeto(raw)
    monkeypatch.setattr(jumps, "_listing", lambda prefix, deep=False: [prefix + "xti/hk/ni1_0mpu3.hk"])
    monkeypatch.setattr(jumps, "_web", lambda url: raw.getvalue())
    assert nicer._observation(("nicer/data/obs/2020_01/1/", tmp_path)) == "1"
    with np.load(tmp_path / "1.npz") as z:
        assert sorted(z.files) == sorted(["t:0", "0|3/D_TEMP"] + [f"0|3/FPM_TEMP_{k}" for k in range(8)])
        assert z["0|3/D_TEMP"][0].tolist() == [0, 1, 2, 3] and z["0|3/FPM_TEMP_5"][2].tolist() == [5] * 4
