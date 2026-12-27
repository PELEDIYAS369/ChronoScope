"""Telling the cause of a trouble from the parts that react to it (EXP-059)."""

import numpy as np
import pytest

from src.chronoscope.spacecraft import drone_troubles as dt
from src.chronoscope.spacecraft import unexplained


def _chain(n: int = 6000, seed: int = 0) -> np.ndarray:
    """Channel 0 drives 1, and 1 drives 2, which swings widest; 3 is on its own."""
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, (n, 4))
    x[:, 0] = np.convolve(x[:, 0], np.ones(20) / 20, "same") * 4
    x[1:, 1] = 2 * x[:-1, 0] + 0.05 * x[1:, 1]
    x[1:, 2] = 3 * x[:-1, 1] + 0.05 * x[1:, 2]
    return x


@pytest.mark.parametrize("others_now", [True, False])
def test_a_reaction_is_explained_and_its_cause_is_not(others_now):
    x = _chain()
    a, b = 5000, 5100
    x[a:b, 1] += 4.0  # channel 1 breaks and 2 follows it
    x[a + 1:b + 1, 2] += 12.0
    s = unexplained.scores(x, a, b, np.zeros(len(x), dtype=bool), others_now=others_now)
    assert np.argmax(s) == 1
    assert s[1] > 1.5 * s[2]


def test_the_prediction_never_learns_from_the_trouble_or_from_what_comes_after():
    x = _chain()
    y = x.copy()
    y[5100:] = 1e3
    avoid = np.zeros(len(x), dtype=bool)
    assert np.array_equal(unexplained.scores(x, 5000, 5100, avoid), unexplained.scores(y, 5000, 5100, avoid))


def test_every_channel_is_left_out_of_its_own_prediction():
    x = np.random.default_rng(1).normal(0, 1, (4000, 3))
    rest = unexplained.left_over(x, np.ones(len(x), dtype=bool))
    assert 0.9 < rest[100:].std() < 1.1  # noise stays noise


def test_a_channel_that_never_moved_and_no_normal_time_at_all():
    x = _chain(500)
    x[:, 3] = 7.0
    assert np.isfinite(unexplained.left_over(x, np.ones(500, dtype=bool))).all()
    assert not unexplained.left_over(x, np.zeros(500, dtype=bool)).any()


def test_marks_that_overlap_are_one_stretch_and_the_first_one_counts():
    a = {"ranges": [["p", [[50, 90], [300, 400]]], ["q", [[80, 120]]]]}
    assert dt.first_range(a) == (50, 120)
    assert dt.first_range({"ranges": []}) is None


def test_the_day_of_a_flight_ignores_a_clock_that_was_never_set():
    assert dt.day("2021-05/2021-05-04/2016-01-01/00_00_01") == "2021-05-04"
    assert dt.day("log/other") == ""


def test_troubles_leave_out_mixed_and_unsorted_flights():
    def flight(*kinds):
        return {"annotations": [{"class": k, "ranges": [["p", [[1, 2]]]]} for k in kinds]}
    labels = {"2020-01-01/a": flight("Altitude"), "2020-01-02/b": flight("Altitude", "Mechanical"), "2020-01-03/c": flight("Uncategorized"),
              "2020-01-04/d": flight("Mechanical"), "x/e": flight("Altitude")}
    got = dt.troubles(labels)
    assert [x["flight"] for x in got] == ["2020-01-01/a", "2020-01-04/d"]
    assert [x["practice"] for x in got] == [True, False]


def _save(folder, flight, v, names, uuid="u"):
    np.savez_compressed(dt.file_of(folder, flight), t=np.arange(len(v)) * dt.STEP, v=v, names=np.array(names), uuid=uuid)


def test_only_earlier_flights_of_the_same_drone_are_the_past(tmp_path):
    names = ["distance_sensor.current_distance", "vehicle_local_position.z", "battery_status.voltage_v", "manual_control_setpoint.x"]
    for k, uuid in (("2020-01-01/a", "u"), ("2020-01-02/b", "other"), ("2020-01-03/c", "u")):
        _save(tmp_path, k, _chain(400), names, uuid)
    x = {"flight": "2020-01-03/c", "kind": "Altitude", "span": (200 * dt.STEP, 219 * dt.STEP)}
    d = dt.together(tmp_path, x, ["2020-01-01/a", "2020-01-02/b"], {"2020-01-01/a": "u", "2020-01-02/b": "other"})
    assert (d["flights"], d["a"], d["b"]) == (1, 600, 620)
    assert list(d["good"]) == [True, False, False, False]
    got = dt.judge(d)
    assert set(got) == {*dt.METHODS, "chance"} and got["chance"]["in3"] == pytest.approx(0.75)


def test_values_before_the_first_message_are_its_first_one():
    v = np.array([[np.nan, 1.0], [2.0, np.nan], [np.nan, 3.0]])
    assert np.array_equal(dt.filled(v), [[2.0, 1.0], [2.0, 1.0], [2.0, 3.0]])


def test_every_kind_of_trouble_counts_the_same():
    def row(kind, day, hit):
        return {"kind": kind, "day": day, **{m: {"in3": hit, "first": hit} for m in (*dt.METHODS, "chance")}}
    rows = [row("Altitude", f"d{i}", 1.0) for i in range(9)] + [row("Mechanical", "d1", 0.0)]
    assert dt.summary(rows, rounds=200)["in3"]["new"] == pytest.approx(0.5)


def _twins(n: int = 6000) -> np.ndarray:
    """Three sensors for the same slow signal, and one that has nothing to do with them."""
    rng = np.random.default_rng(4)
    same = np.convolve(rng.normal(0, 1, n + 199), np.ones(200) / 14, "valid")
    return np.column_stack([same + rng.normal(0, 0.05, n) for _ in range(3)] + [rng.normal(0, 1, n)])


@pytest.mark.parametrize("fault", [np.full(40, 0.4), np.linspace(0, 0.6, 40)])
def test_a_steady_wrong_value_is_found_by_the_level(fault):
    v = _twins()
    a, b, avoid = 5960, 6000, np.zeros(6000, dtype=bool)
    assert not unexplained.levels(v, a, b, avoid).any()  # nothing wrong, nothing said
    v[a:, 1] += fault
    s = unexplained.levels(v, a, b, avoid)
    assert s.argmax() == 1 and s[1] >= unexplained.STANDS_OUT


def test_the_level_says_nothing_about_a_channel_nobody_else_measures():
    v = _twins()
    v[5960:, 3] += 5
    assert unexplained.levels(v, 5960, 6000, np.zeros(6000, dtype=bool))[3] == 0


def _five_channels(n=8000):
    rng = np.random.default_rng(11)
    same = np.convolve(rng.normal(size=n + 29), np.ones(30) / 5, "valid")
    v = np.stack([same + rng.normal(0, 0.05, n) for _ in range(4)] + [rng.normal(size=n)], axis=1)
    return v, n - 6, n, np.zeros(n, dtype=bool)


def test_a_small_jump_against_the_closest_channels_is_seen():
    v, a, b, avoid = _five_channels()
    v[a:b, 2] += 0.5  # half of its usual size: nothing by itself
    begin = unexplained.stretches(a, b, avoid)
    got = unexplained.off_closest(v, a, b, avoid, begin)
    assert len(begin) > 1000 and got.argmax() == 2 and got[2] > 3 and unexplained.repeats(v, a, b, begin).max() == 0


def test_values_that_repeat_are_rare_only_where_the_channel_never_did_it():
    v, a, b, avoid = _five_channels()
    v[:, 4] = np.round(v[:, 4] / 3)  # rests most of the time
    v[a:b, 1], v[a:b, 4] = v[a - 1, 1], 0
    got = unexplained.repeats(v, a, b, unexplained.stretches(a, b, avoid))
    assert got[1] > 3 and got[4] < 1.5 and got[0] == 0


def test_stretches_keep_away_from_samples_that_are_not_normal():
    avoid = np.zeros(200, dtype=bool)
    avoid[100:103] = True
    assert unexplained.stretches(190, 200, avoid).tolist() == [180, 170, 160, 150, 140, 130, 120, 110, 90, 80, 70, 60, 50, 40, 30]
