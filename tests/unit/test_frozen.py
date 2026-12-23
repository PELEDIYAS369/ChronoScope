import numpy as np
import pytest

from src.chronoscope.spacecraft import frozen
from src.chronoscope.spacecraft.frozen import DAY, Frozen, runs
from src.chronoscope.spacecraft.frozen_test import incidents, score


@pytest.fixture(autouse=True)
def small(monkeypatch):
    monkeypatch.setattr(frozen, "MIN_SAMPLES", 300)
    monkeypatch.setattr(frozen, "MIN_CHANGES", 50)
    monkeypatch.setattr(frozen, "MIN_DAYS", 1)


def stream(t, v):
    f = Frozen()
    return [i for i, (a, b) in enumerate(zip(t.tolist(), v.tolist())) if f.step(a, b)]


def whole(t, v):
    start, limit, _, alerted = runs(t, v)
    return (start[alerted] + limit[alerted]).tolist()


def noisy(n=2_000, seed=0, levels=3):
    return np.arange(n) * 600, np.random.default_rng(seed).integers(0, levels, n).astype(float)


def test_a_freeze_alerts_once_and_a_second_one_again():
    t, v = noisy()
    v[1000:1100] = 7.0
    v[1500:1600] = 7.0
    got = stream(t, v)
    assert len(got) == 2 and 1010 <= got[0] < 1100 and 1510 <= got[1] < 1600


def test_a_long_run_seen_before_the_rule_was_ready_is_normal():
    t, v = noisy()
    v[100:200] = 7.0
    v[1000:1100] = 7.0
    assert stream(t, v) == []


def test_a_channel_that_hardly_changes_never_alerts():
    t = np.arange(5_000) * 600
    v = np.repeat(np.arange(10.0), 500)
    v[4_000:] = 3.0
    assert stream(t, v) == whole(t, v) == []


def test_not_ready_before_the_days_have_passed():
    t, v = noisy()
    v[1000:1100] = 7.0
    assert stream(t // 600, v) == []  # one sample a second: 1,000 samples are not a day


@pytest.mark.parametrize("seed", range(30))
def test_whole_recording_agrees_with_sample_by_sample(seed):
    rng = np.random.default_rng(seed)
    t, v = noisy(3_000, seed, int(rng.integers(2, 6)))
    for _ in range(int(rng.integers(0, 6))):
        a, n = int(rng.integers(0, 2_900)), int(rng.integers(5, 150))
        v[a:a + n] = v[a]
    assert stream(t, v) == whole(t, v)


def test_invented_freezes_are_counted_as_the_rule_would_see_them():
    t, v = noisy()
    got = score(t, v, DAY, 5)
    start, _, ready, _ = runs(t, v)
    a, b = start[int(np.argmax(ready))], int(np.searchsorted(t, t[-1] - DAY))
    announced = 0
    for i in np.random.default_rng([43, 5]).integers(a, b, 20):
        w = v.copy()
        end = int(np.searchsorted(t, t[i] + DAY, "right"))
        w[i:end] = v[i]
        announced += any(i < x < end for x in stream(t[:end], w[:end]))
    assert got["freezes"] == 20 and got["announced"] == announced > 0


def test_incidents_join_alerts_within_an_hour():
    assert [len(g) for g in incidents([(0, "a"), (3_600, "b"), (7_201, "a")])] == [2, 1]
