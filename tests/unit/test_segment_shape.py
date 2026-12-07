import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import segment_shape as ss


def _data(shift=6.0):
    rng, rows = np.random.default_rng(0), []
    for seg in range(200):
        bad = seg % 5 == 0
        v = rng.normal(size=40) + (shift * (np.arange(40) > 20) if bad else 0)
        t = pd.date_range("2022-01-01", periods=40, freq="s") + pd.Timedelta(hours=seg)
        rows.append(pd.DataFrame({"timestamp": t.astype(str), "channel": "ab"[seg % 2], "value": v, "segment": seg,
                                  "label": "anomaly" if bad else "normal", "train": int(seg < 120)}))
    return pd.concat(rows)


def test_finds_odd_shapes():
    r = ss.run(ss.flags(_data()), n_boot=200)
    assert (r["test_segments"], r["anomalous"], r["train_normal"]) == (80, 16, 96)
    assert r["auc_pr"] > 0.95 and r["auc_roc"] > 0.95 and r["alarms"]["recall"] > 0.9
    assert ss.run(ss.flags(_data(0.0)), n_boot=200)["verdict"] == "FAIL"


def test_training_anomalies_are_not_used():
    d = _data()
    e = d.copy()
    e.loc[(e["label"] == "anomaly") & (e["train"] == 1), "value"] = 1e6
    assert ss.run(ss.flags(d), n_boot=50) == ss.run(ss.flags(e), n_boot=50)


def test_average_precision():
    y = np.array([True, False, True, False])
    assert ss.average_precision(y, np.array([4, 3, 2, 1])) == pytest.approx((1 + 2 / 3) / 2)
    assert ss.average_precision(y, np.zeros(4)) == 0.5
    assert ss.roc_auc(y, np.array([4.0, 3, 2, 1])) == 0.75


def test_odd_segments_do_not_break():
    for v in ([1.0], [1.0, 1.0], np.zeros(50)):
        assert np.isfinite(ss.features(v)).all()
    with pytest.raises(ValueError, match="labels"):
        ss.flags(_data().assign(label="?"))
