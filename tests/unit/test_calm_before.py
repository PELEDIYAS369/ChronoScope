"""EXP-066: the restlessness of a sensor against the day before."""

import json

import numpy as np
import pytest

from src.chronoscope.spacecraft import calm_before as s
from src.chronoscope.spacecraft import long_troubles as river
from src.chronoscope.spacecraft.short_faults import rarity
from tests.unit.test_long_troubles import EVENT, PAST, TIMES, root  # noqa: F401
from tests.unit.test_long_troubles import river as water


def stormy() -> np.ndarray:
    """The river, with storms in the past of two days in which every channel is restless."""
    v, rng = water(), np.random.default_rng(5)
    for day in range(2, 26, 6):
        v[day * river.DAY:(day + 2) * river.DAY] += rng.normal(0, 0.6, (2 * river.DAY, 6))
    return v


def test_a_sensor_that_becomes_restless_on_a_calm_day_is_seen_in_spite_of_storms_in_the_past():
    v = stormy()
    v[PAST:, 2] += np.random.default_rng(9).normal(0, 0.45, EVENT)
    z = river.standard(v, PAST)
    score = s.unrest(z, PAST, river.STEP)
    assert score.argmax() == 2 and score[2] > 2 * np.delete(score, 2).max()
    assert score[2] > river.restless(z, PAST)[2]
    assert s.scored(v, PAST, TIMES)["new"].argmax() == 2


def test_the_rarities_are_those_of_the_other_scores():
    rng = np.random.default_rng(1)
    past, now = rng.random((50, 3)), rng.random((4, 3)) * 2
    assert np.allclose(s._rarities(past, now), [[rarity(now[k, c], past[:, c]) for c in range(3)] for k in range(4)])


def test_a_channel_that_stands_still_and_a_short_past_say_nothing():
    v = water()
    v[:, 1] = 3.0
    assert s.unrest(river.standard(v, PAST), PAST, river.STEP)[1] == 0
    assert not s.unrest(river.standard(v[:40], 12), 12, river.STEP).any()
    assert not s.unrest(river.standard(v[:40], 1), 1, river.STEP).any()


def test_earlier_events_are_left_out():
    v, busy = water(), np.zeros(PAST + EVENT, dtype=bool)
    busy[1000:1200] = True
    v[1000:1200, 3] += np.random.default_rng(2).normal(0, 4, 200)
    v[PAST:, 3] += np.random.default_rng(9).normal(0, 1.0, EVENT)
    z = river.standard(v, PAST)
    assert s.unrest(z, PAST, river.STEP, busy)[3] > s.unrest(z, PAST, river.STEP)[3]
    assert not s.unrest(z, PAST, river.STEP, np.ones(len(z), dtype=bool)).any()


def test_the_test_is_run_once(root, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(s, "YEARS", (2020,))
    monkeypatch.setattr(s.run, "__defaults__", (1, (2020,)))
    s.main(["--root", str(root), "--count"])
    assert json.loads(capsys.readouterr().out)["usable"] == 1
    s.main(["--root", str(root), "--json", str(root / "out.json")])
    out = json.loads((root / "out.json").read_text())
    assert out["in3"]["new"] == 1.0 and set(out["in3"]) == {"troubles", "chance", *s.METHODS}
    assert out["question 3"]["verdict"] == "FAIL"  # no turbidity here
    with pytest.raises(SystemExit):
        s.main(["--root", str(root), "--json", str(root / "out.json")])
