import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import detect as d
from src.chronoscope.spacecraft.esa_adb import ESAMission


def test_rarities_counts_and_extends_beyond_the_reference():
    ref = np.arange(1.0, 100.0)  # 99 values
    r = d.rarities(np.array([99.0, 990.0, 0.5, -1.0]), ref)
    assert r == pytest.approx([-np.log10(2 / 100), 2 + 1, 0.0, 0.0])


def test_channel_rarity_ignores_bins_outside_the_reference():
    err = np.full((2, 50), 1.0)
    err[0, 10], err[0, 45] = 9.0, 5.0
    ref = np.ones(40, dtype=bool)
    with_spike = d.channel_rarity(err, ref)[45]
    ref[10] = False
    assert d.channel_rarity(err, ref)[45] > with_spike


def test_push_top_keeps_the_largest_in_order():
    top = np.zeros((3, 1))
    for v in (2.0, 5.0, 1.0, 4.0):
        d.push_top(top, np.array([v]))
    assert top[:, 0].tolist() == [5, 4, 2]


def test_intervals_merge():
    t = np.zeros(20, dtype=bool)
    t[[2, 3, 6, 12]] = True
    assert d.intervals(t, 0).tolist() == [[2, 3], [6, 6], [12, 12]]
    assert d.intervals(t, 2).tolist() == [[2, 6], [12, 12]]
    assert d.intervals(np.zeros(5, dtype=bool), 2).shape == (0, 2)


def test_corrected_f():
    assert d.corrected_f(10, 10, 0, 1.0) == pytest.approx(1)
    assert d.corrected_f(10, 10, 0, 0.0) == 0
    assert d.corrected_f(0, 10, 0, 1.0) == 0
    assert d.corrected_f(5, 10, 5, 1.0) == pytest.approx(0.5)


def test_alarm_rule():
    top = np.array([[9, 5.5, 5, 4.5, 6.9], [0, 5, 4.5, 4.2, 4], [0, 0, 4, 3.9, 3]])
    assert d.alarm_bins(top).tolist() == [True, True, True, False, False]


def test_the_test_half_is_run_once(tmp_path, monkeypatch):
    out = tmp_path / "r.json"
    out.write_text("{}")
    monkeypatch.setattr("sys.argv", ["detect", "--root", "x", "--half", "test", "--json", str(out)])
    with pytest.raises(SystemExit):
        d.main()


T0 = pd.Timestamp("2000-01-01")


def _mission(tmp_path, labels, cats, series):
    (tmp_path / "channels").mkdir()
    for k, s in series.items():
        s.to_frame(k).to_pickle(tmp_path / "channels" / f"{k}.zip")
    pd.DataFrame(labels, columns=["ID", "Channel", "StartTime", "EndTime"]).to_csv(tmp_path / "labels.csv", index=False)
    pd.DataFrame(cats, columns=["ID", "Category"]).to_csv(tmp_path / "anomaly_types.csv", index=False)
    return ESAMission(tmp_path)


def test_score_events_false_alarms_and_gaps(tmp_path):
    iv = lambda a, b: (f"2000-01-01T{a}Z", f"2000-01-01T{b}Z")
    labels = [("x", "c1", *iv("01:00:00", "01:10:00")), ("x", "c1", *iv("05:00:00", "05:01:00")),
              ("y", "c1", *iv("08:00:00", "08:10:00")), ("g", "c1", *iv("12:00:00", "12:30:00"))]
    m = _mission(tmp_path, labels, [("x", "Anomaly"), ("y", "Rare Event"), ("g", "Communication Gap")],
                 {"c1": pd.Series([1.0], index=[T0])})
    tr = np.zeros(288, dtype=bool)
    tr[60] = True       # second fragment of x
    tr[146] = True      # in the gap: ignored
    tr[200:202] = True  # false
    s = d.Truth(m, T0, 0, 288).score(tr, 0)
    assert (s["anomalies"], s["rare"], s["false_alarms"]) == ([1, 1], [0, 1], 1)
    labelled = 3 + 1 + 3 + 7
    assert s["tnr"] == pytest.approx(1 - 2 / (288 - labelled))
    assert s["f_anomalies"] > s["f"]


def test_month_bootstrap_of_identical_detectors_is_zero():
    m = {k: np.arange(1, 13) for k in ("fp", "free", "quiet", "n_a", "tp_a", "n_r", "tp_r")}
    assert d.month_bootstrap(m, m, n=50) == [0, 0]


def test_run_finds_a_three_channel_step_and_only_uses_the_past(tmp_path):
    idx = pd.date_range(T0, periods=288 * 40, freq="5min")
    rng = np.random.default_rng(0)
    series = {f"c{k}": pd.Series(rng.normal(size=len(idx)), index=idx) for k in range(4)}
    at = pd.Timestamp("2000-02-03T12:00")
    for k in range(3):
        series[f"c{k}"].loc[at:at + pd.Timedelta(minutes=20)] += 5000.0
    labels = [("x", "c1", f"{at}Z", f"{at + pd.Timedelta(minutes=20)}Z"),
              ("old", "c1", "2000-01-10T00:00:00Z", "2000-01-10T01:00:00Z")]
    m = _mission(tmp_path, labels, [("x", "Anomaly"), ("old", "Anomaly")], series)
    r = d.run(m, "test", split=pd.Timestamp("2000-02-01"), warmup=288)
    assert r["scores"]["method"]["anomalies"] == [1, 1]
    assert [e["id"] for e in r["events"]] == ["x"]
    assert r["scores"]["method"]["false_alarms"] == 0
