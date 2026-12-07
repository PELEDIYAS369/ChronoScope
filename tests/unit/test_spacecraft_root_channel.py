"""Unit tests for the EXP-012 affected-channel ranking."""

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")

from src.chronoscope.spacecraft import root_channel as rc  # noqa: E402
from src.chronoscope.spacecraft.esa_adb import AnomalyEvent, ESAMission  # noqa: E402

T0 = pd.Timestamp("2000-01-01")


def test_event_window_is_capped():
    ev = AnomalyEvent("x", "Anomaly", ("a",), T0, T0 + pd.Timedelta(days=9))
    assert rc.event_window(ev) == (T0 - pd.Timedelta(hours=2), T0 + pd.Timedelta(hours=24))


def test_bin_series():
    s = pd.Series([1.0, 3.0, 5.0], index=T0 + pd.to_timedelta([0, 60, 900], unit="s"))
    b = rc.bin_series(s, T0, 4)
    assert b[:, 0].tolist() == [2, 1, 3] and b[:, 3].tolist() == [5, 5, 5] and np.isnan(b[:, 1:3]).all()


def test_errors_use_only_earlier_bins():
    rng = np.random.default_rng(0)
    x = rng.normal(size=2000)
    y = x.copy()
    y[1500:] += 50  # the future changes...
    a, b = (rc.ChannelErrors(np.array([v, v, v])).series for v in (x, y))
    assert np.array_equal(a[:, :1500], b[:, :1500])  # ...the past does not
    assert b[0, 1500] > 40 and b[1, 1500] > 1


def test_window_error_ignores_samples_after_the_window():
    x = np.zeros(1000)
    x[900] = 100.0  # the last bin holds a spike after the window end
    err = rc.ChannelErrors(np.array([x, x, x]))
    quiet = pd.Series([0.0], index=[T0])
    assert rc.window_error(err, 890, 900, quiet)[0] == 0
    assert rc.window_error(err, 890, 900, pd.Series([100.0], index=[T0]))[0] == 100


def test_rarity_is_monotone_and_extends_past_the_sample():
    null = np.arange(1.0, 100.0)
    v = [rc.rarity(x, null) for x in (0.0, 50.0, 99.0, 100.0, 1000.0)]
    assert v == sorted(v) and v[0] == 0 and v[-1] > v[-2]


def test_rolling_max_covers_the_window_starting_at_each_bin():
    x = np.random.default_rng(1).random(400)
    for w in (25, 40):
        roll = rc.maximum_filter1d(x[None], w, axis=1, origin=-(w // 2))[0]
        assert roll[:300] == pytest.approx([x[i:i + w].max() for i in range(300)])


def test_null_starts_avoid_labels():
    nominal = np.ones(1000, dtype=bool)
    nominal[500:520] = False
    s = rc.null_starts(nominal, 30, 100, n=5000)
    assert s.min() >= 100 and not ((s > 470) & (s < 520)).any()


def test_chance_bootstrap_and_f():
    assert rc.chance_hit(1, 58, 3) == pytest.approx(3 / 58)
    assert rc.poisson_binomial_tail([0.5, 0.5], 2) == pytest.approx(0.25)
    assert rc.poisson_binomial_tail([0.5, 0.5], 0) == pytest.approx(1.0)
    lo, hi = rc.paired_bootstrap(np.ones(30), np.zeros(30))
    assert lo == hi == 1
    assert rc.f_half(1, 0, 0) == 1 and rc.f_half(0, 3, 3) == 0


def test_ranking_puts_unavailable_last():
    o = rc.ranking(np.array([5.0, 9.0, 7.0]), np.array([True, False, True]), np.random.default_rng(0))
    assert o == [2, 0, 1]


@pytest.fixture
def mission(tmp_path):
    """12 channels, 5-min samples, 60 days; split at day 40; one spike event per half."""
    (tmp_path / "channels").mkdir()
    idx = pd.date_range(T0, periods=288 * 60, freq="5min")
    rng = np.random.default_rng(3)
    ev = {"e1": (T0 + pd.Timedelta(days=20), "ch_3"), "e2": (T0 + pd.Timedelta(days=50), "ch_7")}
    for i in range(1, 13):
        v = rng.normal(size=len(idx)) * i
        for t, c in ev.values():
            if c == f"ch_{i}":
                v[idx.get_loc(t)] += 30 * i
        pd.DataFrame({f"ch_{i}": v}, index=idx).to_pickle(tmp_path / "channels" / f"ch_{i}.zip")
    pd.DataFrame([{"ID": k, "Channel": c, "StartTime": t, "EndTime": t + pd.Timedelta(minutes=30)}
                  for k, (t, c) in ev.items()]).to_csv(tmp_path / "labels.csv", index=False)
    pd.DataFrame({"ID": list(ev), "Category": "Anomaly"}).to_csv(tmp_path / "anomaly_types.csv", index=False)
    return ESAMission(tmp_path)


@pytest.mark.parametrize("half,event", [("dev", "e1"), ("test", "e2")])
def test_run_finds_the_spiking_channel(mission, half, event):
    r = rc.run(mission, half, split=T0 + pd.Timedelta(days=40), threshold=None if half == "dev" else 3.0,
               warmup=288 * 5)
    assert [e["id"] for e in r["events"]] == [event]
    a = r["results"]["Anomaly"]
    assert a["rarity"]["top1"] == 1 and a["chance"]["top3"] == pytest.approx(3 / 12)
    # usual suspects comes from development labels only, so it misses the test event's new channel
    assert r["events"][0]["top5"]["B3_usual_suspects"][0] == "ch_3"
    assert r["false_alarms"]["rarity"]["windows"] == 60


def test_test_half_runs_once(tmp_path):
    out = tmp_path / "r.json"
    with pytest.raises(SystemExit):
        rc.main(["--root", "x", "--half", "test", "--json", str(out)])
    out.write_text("{}")
    with pytest.raises(SystemExit):
        rc.main(["--root", "x", "--half", "test", "--threshold", "3", "--json", str(out)])
