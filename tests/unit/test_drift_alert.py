"""EXP-037: the slow-fault alert and the scoring of its test, on made-up data."""

import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import turbines as t
from src.chronoscope.spacecraft.drift_alert import DriftAlert, drift_alerts


def _system(n, seed=0):
    """Three channels driven by one load, and one that never moves."""
    rng = np.random.default_rng(seed)
    load = rng.uniform(-1, 1, n)
    return np.column_stack([load * k + rng.normal(0, 0.1, n) for k in (1, -2, 3)] + [np.full(n, 7.0)])


PAST = _system(6000)


def test_a_slow_small_shift_alerts_and_healthy_data_rarely_does():
    new = _system(1500, 1)
    assert drift_alerts(PAST, new).mean() < 0.12
    new[500:, 1] += np.linspace(0, 0.4, 1000)  # never leaves the channel's usual range of about -2 to 2
    alert = drift_alerts(PAST, new)
    assert alert[1200:].all()


def test_step_gives_the_same_answers_and_names_the_channel():
    new = _system(400, 2)
    new[100:, 2] += 0.4
    rule = DriftAlert(PAST)
    assert [rule.step(row) for row in new] == drift_alerts(PAST, new).tolist()
    assert rule.explain(1) == [2]


def test_needs_enough_past():
    with pytest.raises(ValueError, match="past samples"):
        DriftAlert(PAST[:500])
    with pytest.raises(ValueError, match="moves"):
        DriftAlert(np.ones((5000, 2)))


def test_held_keeps_the_last_state_outside_normal_operation():
    normal = np.array([0, 1, 1, 0, 0, 1, 0], bool)
    assert t.held(np.array([False, True, False]), normal).tolist() == [False, False, True, True, True, False, False]


def test_score_of_a_perfect_and_a_silent_rule():
    normal = np.ones(1000, bool)
    alert = np.zeros(1000, bool)
    alert[200:801] = True
    s = t.score(alert, normal, 200, 800, True)
    assert s == {"coverage": 1.0, "early": pytest.approx(1.0), "accuracy": 1.0, "alarm": True}
    assert t.score(~normal, normal, 200, 800, True) == {"coverage": 0.0, "early": 0.0, "accuracy": pytest.approx(0.399), "alarm": False}
    assert t.score(alert, normal, 200, 800, False)["accuracy"] == pytest.approx(0.399)


def test_alarm_needs_72_more_alerts_than_quiet_samples():
    normal = np.ones(300, bool)
    for n, alarm in ((71, False), (72, True)):
        alert = np.arange(300) < n
        assert t.score(alert, normal, 0, 299, False)["alarm"] is alarm


def test_care_score():
    failure = np.array([True, True, False, False])
    rows = np.array([[1, 1, 1, 1], [0, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0.8, 0]], float)
    reliable = 1.25 / (1.25 + 0.25)
    assert t.care(failure, rows) == pytest.approx((0.5 + 0.5 + reliable + 2 * 0.9) / 5)
    assert t.care(failure, rows * [1, 1, 1, 0]) == 0
    assert t.care(failure, rows * [1, 1, 0.4, 1]) == pytest.approx(0.36)


def test_whole_run_on_a_small_archive(tmp_path):
    """Two turbines, one with a drifting channel; an angle, a counter and a maximum column are in the file."""
    info, path = [], tmp_path / "care.zip"
    with zipfile.ZipFile(path, "w") as z:
        for e in range(4):
            x = _system(5000, e)[:, :3]
            if e < 2:
                x[4300:, 1] += 1.0
            d = pd.DataFrame(x, columns=["a_avg", "b_avg", "c_avg"])
            d["dir_avg"], d["n_avg"], d["a_max"] = 90.0 + x[:, 0], np.arange(5000.0), 1e9
            d.loc[10, "a_avg"] = np.nan
            d["id"], d["train_test"], d["status_type_id"] = np.arange(5000), np.where(np.arange(5000) < 4000, "train", "prediction"), 0
            d.loc[4500:4520, "status_type_id"] = 4
            z.writestr(f"CARE_To_Compare/Wind Farm B/datasets/{e}.csv", d.to_csv(sep=";", index=False))
            info.append((e % 2, e, "anomaly" if e < 2 else "normal", 4300, 4900))
        z.writestr("CARE_To_Compare/Wind Farm B/event_info.csv", pd.DataFrame(
            info, columns=["asset", "event_id", "event_label", "event_start_id", "event_end_id"]).to_csv(sep=";", index=False))
        z.writestr("CARE_To_Compare/Wind Farm B/feature_description.csv",
                   "sensor_name;is_angle;is_counter\na;False;False\nb;False;False\nc;False;False\ndir;True;False\nn;False;True\n")
    for i in range(1, 11):
        (tmp_path / f"run_{i}").mkdir()
        pd.DataFrame({"event_id": range(4), "f_beta_score": [1, 0, np.nan, np.nan], "weighted_score": [1, 0, np.nan, np.nan],
                      "accuracy": 1.0, "max_criticality": [100, 0, 0, 0]}).to_csv(tmp_path / f"run_{i}" / "results_all.csv", index=False)
    r = t.recording(str(path), "B", 0)
    assert r["past"].shape == (4000, 5) and np.isfinite(r["past"]).all() and int((~r["normal"]).sum()) == 21
    out = t.run(str(path), str(tmp_path), ["B"], processes=1)
    assert (out["recordings"], out["failures"], out["rules"]["D"]["found"]) == (4, 2, 2)
    assert out["rules"]["AE"]["found"] == 1 and out["rules"]["AE"]["care"] == pytest.approx((0.5 + 0.5 + 1.25 / 1.5 + 2) / 5)
    assert out["difference"]["AE"][0] == pytest.approx(out["rules"]["D"]["care"] - out["rules"]["AE"]["care"])


def test_a_constant_that_rounding_makes_look_alive_is_left_out():
    """The mean of many equal numbers is not always that number, so their SD can be tiny instead of 0."""
    past = np.column_stack([PAST[:, :3], np.full(len(PAST), 0.1), np.full(len(PAST), 1234.56789)])
    new = np.column_stack([_system(400, 2)[:, :3], np.full(400, 0.1), np.full(400, 1234.56789)])
    new[100:, 2] += 0.4
    assert DriftAlert(past).channels.tolist() == [0, 1, 2]
    assert drift_alerts(past, new)[-100:].all()
