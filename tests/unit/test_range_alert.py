"""EXP-034: the range alert and the scoring of its test, on made-up data."""

import os
import pickle
import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import new_sets as ns
from src.chronoscope.spacecraft.range_alert import GUARD, HOLD, RangeAlert, alerts, smoothed

PAST = np.random.default_rng(0).uniform(-1, 1, 5000)


def _new(n=4000, seed=1):
    return np.random.default_rng(seed).uniform(-1, 1, n)


def test_smoothed():
    assert smoothed(np.arange(1.0, 8.0)) == pytest.approx([1, 1.5, 2, 2.5, 3, 4, 5])
    assert smoothed(np.array([1.0, 3.0])) == pytest.approx([1, 2])


def test_alerts_only_beyond_the_past_range():
    new = _new()
    assert not alerts(PAST, new).any()
    new[2000:2050] += 5
    t = np.flatnonzero(alerts(PAST, new))
    assert 2000 <= t[0] <= 2002 and t[-1] < 2055


def test_a_repeated_fault_alerts_again():
    new = _new(9000)
    for a in (2000, 6000):
        new[a:a + 50] += 5
    hit = alerts(PAST, new)
    assert hit[2000:2050].any() and hit[6000:6050].any()


def test_a_slow_start_is_not_learned_but_a_harmless_change_is():
    new = _new(4000)
    new[1000:1500] += np.linspace(0, 5, 500)
    assert alerts(PAST, new)[1000:1500].any()
    new = _new(8000)
    new[1000:] += 0.3  # inside the margin: learned after GUARD samples
    new[4000:] += 0.3
    assert not alerts(PAST, new).any()


def test_a_lasting_change_becomes_normal():
    new = _new(HOLD + 4000)
    new[1000:] += 5
    hit = alerts(PAST, new)
    assert hit[1010:1000 + HOLD].all() and not hit[1000 + HOLD + 10:].any()


def test_a_channel_that_never_moved():
    assert not alerts(np.full(2000, 5.0), np.full(3000, 5.0)).any()
    assert alerts(np.full(2000, 5.0), np.r_[np.full(1500, 5.0), np.full(50, 6.0)])[1500:].any()
    assert alerts(np.zeros(2000), np.r_[np.zeros(1500), np.ones(50)])[1500:].any()


def test_same_answer_in_pieces():
    new = _new(3 * GUARD)
    new[1200:1230] -= 4
    rule = RangeAlert(PAST)
    assert [rule.step(v) for v in new] == alerts(PAST, new).tolist()


def test_counts_go_to_the_unit_where_they_start():
    n = 3000
    label, trig = np.zeros(n, bool), np.zeros(n, bool)
    label[990:1010] = label[2500:2510] = True
    trig[1005] = trig[1700] = trig[1800] = trig[100] = True  # found, one false incident of two alerts, warm-up
    s = ns.System(np.zeros((1, 1)), np.zeros((n, 1)), label, np.arange(n) // 1000)
    got = ns.counts(s, trig)
    assert got[:, :3].tolist() == [[1, 1, 0], [0, 0, 1], [0, 1, 0]]
    assert got[:, 3].sum() == n - ns.WARM - 30 and got[1, 3] - got[1, 4] == 101


def test_summary_and_pass_rule():
    good, bad = np.tile([9, 10, 1, 1000, 990], (5, 1)), np.tile([2, 10, 9, 1000, 900], (5, 1))
    s = ns.summary({n: {"M": good, "B": bad, "O": bad} for n in ns.SETS})
    assert s["pass"] and s["M_minus_B_ci95"][0] > 0 and s["mean"]["M"]["precision"] == pytest.approx(0.9)
    s = ns.summary({n: {"M": bad, "B": good, "O": bad} for n in ns.SETS})
    assert s["rules"] == [False, False, False] and s["M_minus_O_ci95"] == [0, 0]


def test_pickles_may_hold_arrays_only():
    x = np.arange(6.0).reshape(3, 2)
    assert (ns.read_pickle(pickle.dumps(x)) == x).all()
    assert (ns.read_pickle(pickle.dumps(pd.DataFrame(x))) == x).all()

    class Bad:
        def __reduce__(self):
            return os.getcwd, ()

    with pytest.raises(pickle.UnpicklingError, match="not allowed"):
        ns.read_pickle(pickle.dumps(Bad()))


def test_the_three_loaders_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(ns, "DAY", 2000)
    rng = np.random.default_rng(2)
    n = 6000
    lab = np.zeros(n)
    lab[4500:4550] = 1
    x = rng.uniform(-1, 1, (n, 5)) + 9 * lab[:, None]
    x[10, 0] = np.nan
    for i in range(1, 11):
        for name, v in (("train", x[:4000]), ("test", x), ("test_label", lab)):
            (tmp_path / f"{name}_{i}.pkl").write_bytes(pickle.dumps(v))
    with zipfile.ZipFile(tmp_path / "rcf.zip", "w") as z:
        for s in ns.STATIONS:
            z.writestr(f"v1/{s}_features.csv", pd.DataFrame(x, columns=list(ns.POWER)).assign(anomaly=lab, energy_kWh=1).to_csv())
    for name, v in (("train", x[:4000]), ("test", x), ("test_label", lab[:, None])):
        pd.DataFrame(v).to_csv(tmp_path / f"{name}.csv")
    res = ns.test(str(tmp_path), processes=1)
    assert {k: v["M"]["units"] for k, v in res["sets"].items()} == {"QAPPD": 10, "RCF": 6, "PSM": 10}
    assert all(v["M"]["recall"] == 1 and v["M"]["false"] == 0 for v in res["sets"].values())
    with pytest.raises(SystemExit, match="run once"):
        (tmp_path / "r.json").write_text("{}")
        ns.main(["test", "--root", str(tmp_path), "--json", str(tmp_path / "r.json")])
