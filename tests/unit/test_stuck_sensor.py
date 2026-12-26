"""EXP-063: a sensor that stands still, and the harness around the river data."""

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import stuck_sensor as s
from src.chronoscope.spacecraft.unexplained import stillness

N, EVENT = 6000, 24


def signals() -> np.ndarray:
    rng = np.random.default_rng(0)
    moving, switch = rng.normal(size=(N, 2)), np.repeat(rng.integers(0, 2, N // 100), 100)[:, None].astype(float)
    return np.hstack([moving, switch])


def test_a_channel_that_stands_still_stands_out_and_a_switch_does_not():
    v = signals()
    v[-EVENT:, 0] = v[-EVENT - 1, 0]
    x = stillness(v, N - EVENT, N, np.zeros(N, dtype=bool))
    assert x[0] >= 1.3 and x[1] == 0 and x[2] == 0


def test_a_short_pause_does_not_count():
    v = signals()
    v[-5:, 0] = v[-6, 0]
    assert not stillness(v, N - EVENT, N, np.zeros(N, dtype=bool)).any()


def test_a_run_from_before_the_event_counts_from_its_start_only():
    v = signals()
    v[-EVENT - 200:-EVENT + 3, 0] = 1.0  # ends right after the start of the event
    assert stillness(v, N - EVENT, N, np.zeros(N, dtype=bool))[0] == 0


def test_no_earlier_stretch_no_score():
    assert not stillness(np.ones((30, 2)), 10, 30, np.zeros(30, dtype=bool)).any()


def test_only_marks_on_one_sensor_of_the_station_are_troubles():
    index = pd.date_range("2020-01-01", periods=s.PAST + 1000, freq=s.STEP)
    v = pd.DataFrame(1.0, index, ["Mendon/temp", "Mendon/ph", "WaterLab/ph"])
    m = pd.DataFrame(False, index, v.columns)
    a = s.PAST + 100
    m.iloc[a:a + 20, 0] = True  # one sensor: counts, its first two hours
    m.iloc[a + 50:a + 60, 0] = True  # less than a day later: the same trouble
    m.iloc[a + 300:a + 310, :2] = True  # two sensors of one station
    m.iloc[a + 500:a + 503, 2] = True  # too short
    m.iloc[a + 700:a + 706, 2] = True
    v.iloc[a + 701, 2] = np.nan  # the sensor was silent
    assert s.troubles(v, m) == [(a, a + s.LONGEST, 0)]
