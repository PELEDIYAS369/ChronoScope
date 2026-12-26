"""EXP-065: the score for a trouble of hours or days, and the harness around the river data."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import long_troubles as s

PAST, EVENT = 30 * s.DAY, 2 * s.DAY
TIMES = pd.date_range("2020-05-01", periods=PAST + EVENT, freq=s.STEP)


def river(seed: int = 0) -> np.ndarray:
    """Six channels that follow the same slow movement, each with a little noise of its own."""
    rng = np.random.default_rng(seed)
    common = np.cumsum(rng.normal(0, 0.05, PAST + EVENT)) + np.sin(np.arange(PAST + EVENT) * 2 * np.pi / s.DAY)
    return common[:, None] + rng.normal(0, 0.1, (PAST + EVENT, 6))


def test_a_sensor_that_becomes_noisy_for_days_is_first():
    v = river()
    v[PAST:, 2] += np.random.default_rng(9).normal(0, 1.0, EVENT)
    score = s.restless(s.standard(v, PAST), PAST)
    assert score.argmax() == 2 and score[2] > 2 * np.delete(score, 2).max()
    assert s.scored(v, PAST, TIMES)["new"].argmax() == 2


def test_a_slow_drift_that_the_others_do_not_show_is_a_shift_and_their_common_movement_is_not():
    v = river()
    v[PAST:] += np.linspace(0, 3, EVENT)[:, None]  # all of them
    v[PAST:, 4] += np.linspace(0, 1.5, EVENT)
    score = s.shifted(s.standard(v, PAST), PAST)
    assert score.argmax() == 4 and score[4] > np.delete(score, 4).max() + 0.5


def test_a_trouble_with_too_little_past_says_nothing():
    z = s.standard(river()[:200], 100)
    assert not s.shifted(z, 80).any()  # the trouble is longer than its past
    assert not s.restless(z, 100).any()


def test_no_past_stretch_touches_an_earlier_event():
    busy = np.zeros(1000, dtype=bool)
    busy[300:320] = True
    i = s.stretches(1000, 80, 0, busy)
    assert i[-1] == 1000 and all(b + 80 <= 300 or b >= 320 for b in i[:-1])
    assert all(b + 80 <= 300 or b - 80 >= 320 for b in s.stretches(1000, 80, 80, busy)[:-1])


def test_a_channel_that_never_moved_has_no_score_and_gaps_do_no_harm():
    v = river()
    v[:, 1] = 3.0
    v[100:140, 0] = np.nan
    out = s.scored(v, PAST, TIMES)
    assert out["new"][1] == 0
    assert all(np.isfinite(np.delete(score, 1)).all() for score in out.values())


def test_marks_close_together_are_one_trouble_and_the_next_needs_a_day_without_one():
    m = np.zeros((1000, 1), dtype=bool)
    for a, b in ((10, 15), (20, 40), (100, 130), (400, 404), (600, 620)):
        m[a:b] = True
    assert [(j["a"], j["b"]) for j in s.troubles(m)] == [(10, 40), (600, 620)]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "YEARS", (2020,))
    v, rows = np.hstack([river(k) for k in range(3)]), []
    v[PAST:, 7] += np.random.default_rng(9).normal(0, 3.0, EVENT)
    for c in range(v.shape[1]):
        d = pd.DataFrame({"DateTime_UTC": TIMES.tz_localize("UTC"), "site": f"s{c // 6}", "parameter": f"p{c % 6}", "value_raw": v[:, c], "user_qc_flag": None, "qc_status": "PASS"})
        if c == 7:
            d.loc[PAST:, ["user_qc_flag", "qc_status"]] = ["slope violation;\nsensor malfunction", "OMIT"]
        if c == 8:
            d.loc[PAST:, ["user_qc_flag", "qc_status"]] = ["drift;\nsonde burial", "OMIT"]  # the whole instrument
        if c == 9:
            d.loc[PAST:, "user_qc_flag"] = "drift"  # looked at and found good
        rows.append(d)
    pd.concat(rows).to_parquet(tmp_path / "CSU_ROSS_2020_raw.parquet")
    return tmp_path


def test_the_river_is_read_and_the_marked_sensor_found(root, capsys):
    counted = s.count(root)
    assert counted["sensors"] == 18 and counted["found"] == counted["usable"] == 1
    s.main(["--root", str(root), "--json", str(root / "out.json")])
    out = json.loads((root / "out.json").read_text())
    [case] = out["cases"]
    assert case["named"] == "s1/p1" and case["omitted"] == 1.0 and case["channels"] == 17  # without the buried one
    assert case["new"]["in3"] == 1.0
    with pytest.raises(SystemExit):
        s.main(["--root", str(root), "--json", str(root / "out.json")])
