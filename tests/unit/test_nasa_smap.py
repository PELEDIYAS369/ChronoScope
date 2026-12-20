"""EXP-031 helpers: labels, past-only errors, scoring, and the run-once test."""

import json

import numpy as np
import pytest

from src.chronoscope.spacecraft import nasa_smap as ns

LABELS = """chan_id,spacecraft,anomaly_sequences,class,num_values
P-2,SMAP,"[[5350, 6575]]",[point],8209
A-1,SMAP,"[[10, 20], [40, 50]]","[point, contextual]",100
P-2,SMAP,"[[5300, 6420]]",[point],8209
M-1,MSL,"[[5, 6]]",[contextual],50
"""


def test_duplicate_channel_labels_are_joined():
    lab = ns.read_labels(LABELS)
    assert lab["P-2"]["ranges"] == [(5300, 6575)]
    assert lab["A-1"]["ranges"] == [(10, 20), (40, 50)]
    assert lab["A-1"]["classes"] == ["point", "contextual"]
    assert lab["M-1"]["spacecraft"] == "MSL"


def test_errors_use_past_values_only():
    rng = np.random.default_rng(0)
    x = rng.normal(size=600)
    y = x.copy()
    y[400:] += 50  # change the future
    for f in (ns.jump_error, ns.envelope_error):
        assert np.array_equal(f(x)[:400], f(y)[:400])
    tr = rng.normal(size=1000)
    assert np.array_equal(ns.shape_rarity(tr, x, 25)[:400], ns.shape_rarity(tr, y, 25)[:400])


def test_envelope_error_values():
    x = np.r_[np.zeros(5), 3.0, -2.0, 0.5]
    e = ns.envelope_error(x, w=5)
    assert list(e[:5]) == [-1] * 5
    assert e[5] == 3.0 and e[6] == 2.0 and e[7] == 0.0  # 0.5 lies inside -2..3


def test_jump_error_values():
    x = np.r_[np.ones(10), 4.0]
    assert ns.jump_error(x, w=10)[-1] == 3.0


def test_a_level_change_on_a_constant_channel_is_rare():
    ch = ns.Channel("X", "SMAP", np.zeros(1000), np.r_[np.zeros(500), np.ones(100), np.zeros(400)], [(500, 599)], ["point"])
    r = ns.channel_rarity(ch, 25)
    assert r[:500].max() == 0
    assert r[500] > 5


def test_score_channel_counts():
    ch = ns.Channel("X", "SMAP", np.zeros(10), np.zeros(1000), [(400, 450), (700, 720)], ["point", "point"])
    trig = np.zeros(1000, bool)
    trig[[100, 105, 410, 900]] = True  # one merged false alert at 100-105, one hit, one false alert
    s = ns.score_channel(ch, trig, merge=10, warm=0)
    assert (s["tp"], s["n"], s["fp"]) == (1, 2, 2)
    assert s["found"] == [True, False]
    assert s["lead"] == [10]
    assert s["free"] == 1000 - 51 - 21
    assert s["quiet"] == s["free"] - 6 - 1


def test_warm_up_gives_no_alerts_and_pooled_f():
    t = ns.trigger(np.full(300, 10.0), 1.0, warm=250)
    assert not t[:250].any() and t[250:].all()
    p = ns.pooled([{"tp": 1, "n": 2, "fp": 1, "free": 10, "quiet": 10}])
    assert p["precision"] == 0.5 and p["recall"] == 0.5 and p["f"] == pytest.approx(0.5)


def test_boot_diff_sign():
    good = [{"tp": 1, "n": 1, "fp": 0, "free": 10, "quiet": 10, "found": [True], "lead": [0]}] * 20
    bad = [{"tp": 0, "n": 1, "fp": 3, "free": 10, "quiet": 5, "found": [False], "lead": []}] * 20
    lo, hi = ns.boot_diff(good, bad, n=200)
    assert lo > 0.5


def test_test_runs_once(tmp_path):
    out = tmp_path / "test.json"
    out.write_text("{}")
    fr = tmp_path / "tune.json"
    fr.write_text(json.dumps({"spacecraft": "MSL", "M": {"S": 25, "T": 3}, "B": {"k": 5}}))
    with pytest.raises(SystemExit, match="run once"):
        ns.main(["test", "--data", str(tmp_path), "--frozen", str(fr), "--json", str(out)])
