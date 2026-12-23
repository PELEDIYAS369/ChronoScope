"""EXP-051's scores on invented wind turbine channels."""

from __future__ import annotations

import numpy as np

from src.chronoscope.spacecraft import turbine_parts as tp

N, A = 30_000, 28_000  # 10-minute samples; the event is the last two weeks


def machine(seed: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Eight temperatures that follow the wind and the season, and what they follow."""
    rng = np.random.default_rng(seed)
    wind = np.repeat(rng.gamma(4, 2, N // 100), 100) + rng.normal(0, 0.5, N)
    air = 10 + 8 * np.sin(np.arange(N) / N * 2 * np.pi)
    cond = np.c_[wind, wind**2 * 10, air]
    v = 30 + 2 * wind[:, None] * np.linspace(0.5, 1.5, 8) + air[:, None] + rng.normal(0, 1, (N, 8))
    return v, cond


def test_a_slow_rise_is_found_once_the_load_is_allowed_for():
    v, cond = machine()
    v[A:, 5] += np.linspace(0, 4, N - A)
    ok = np.ones(N, bool)
    s = tp.scores(v, cond, ok, A, N)
    assert s.shape == (len(tp.SCORES), 8)
    assert np.argmax(s[0]) == 5 and s[0, 5] > 3 * np.sort(s[0])[-2]
    assert s[1, 5] < s[0, 5]


def test_nothing_after_the_event_and_no_abnormal_past_is_used():
    v, cond = machine()
    ok = np.ones(N, bool)
    ok[5_000:5_600] = False
    end = A + 1_000
    before = tp.scores(v, cond, ok, A, end)
    v[end:] = 1e6
    v[5_000:5_600, 2] = -1e6  # stopped for repair
    after = tp.scores(v, cond, ok, A, end)
    assert np.allclose(before[[0, 1, 3]], after[[0, 1, 3]])  # the shipped score may carry a value across the gap


def test_a_channel_that_never_moves_scores_nothing():
    v, cond = machine()
    v[:, 3] = 7.0
    s = tp.scores(v, cond, np.ones(N, bool), A, N)
    assert np.isfinite(s).all() and (s[:, 3] == 0).all()


def test_the_summary_counts_the_failed_part_and_the_healthy_stretches():
    names = [f"sensor_{i}" for i in range(20)]
    order = lambda first: {m: [first, *(n for n in names if n != first)] for m in tp.SCORES}
    rows = [{"farm": "A", "event": e, "channels": 20, "order": order("sensor_11")} for e in (72, 10, 51)]
    out = tp.summary(rows, [{"farm": "A", "order": order("sensor_19")}])
    r = out["scores"]["load allowed for"]
    assert (r["right"], r["first"], r["on healthy stretches"]) == (3, 3, 0) and r["by random order"] < 0.03
    assert out["marks"]["half right"] and not out["marks"]["lead"] and out["verdict"] == "FAIL"
